"""Telegram voice prompts and conversation state, without a live bot or speech services."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from food_search import bot_handlers as bot


@pytest.fixture
def chat(monkeypatch):
    ctx = NS(user_data={"lang": "kh", "voice_gender": "male", "model": "none", "location": (11.5, 104.9)},
             bot=NS(send_chat_action=AsyncMock()))
    monkeypatch.setattr(bot, "allow_request", lambda uid: True)
    monkeypatch.setattr(bot.voice, "available", lambda: True)
    monkeypatch.setattr(bot.voice, "transcribe", lambda audio, mime: audio.decode())
    monkeypatch.setattr(bot.voice, "speak", lambda text, lang, gender: f"{gender} {text}".encode())
    monkeypatch.setattr(bot.dishes, "about_intent", lambda query: None)
    monkeypatch.setattr(bot, "plan_turn", lambda *args: {"action": "chat"})
    monkeypatch.setattr(bot, "chat_reply", lambda query, *_: {"text": f"Answer for {query}"})

    def update(message):
        return NS(message=message, effective_message=message, effective_user=NS(id=77),
                  effective_chat=NS(id=message.chat_id))

    async def record(text, mid, chat_id=42, duration=2, size=1000):
        file = NS(download_as_bytearray=AsyncMock(return_value=text.encode()))
        clip = NS(duration=duration, file_size=size, mime_type="audio/ogg", get_file=AsyncMock(return_value=file))
        prompt = NS(chat_id=chat_id, message_id=mid, reply_text=AsyncMock(), reply_chat_action=AsyncMock(),
                    reply_voice=AsyncMock())
        msg = NS(chat_id=chat_id, voice=clip, reply_text=AsyncMock(return_value=prompt))
        await bot.voice_handler(update(msg), ctx)
        prompt.text = msg.reply_text.await_args.args[0]
        prompt.reply_markup = msg.reply_text.await_args.kwargs.get("reply_markup")
        return prompt

    async def tap(prompt, action):
        u = update(prompt)
        q = u.callback_query = NS(message=prompt, data=f"vreply:{action}", answer=AsyncMock(),
                                  edit_message_text=AsyncMock(), edit_message_reply_markup=AsyncMock())
        await bot.voice_callback(u, ctx)
        return q

    return NS(ctx=ctx, record=record, tap=tap)


def test_each_prompt_keeps_its_transcript_and_reply(chat):
    async def run():
        pizza = await chat.record("pizza", 1)
        coffee = await chat.record("coffee", 2)
        prepared = await asyncio.gather(*(p.task for p in chat.ctx.user_data["voice_pending"].values()))
        assert all(prepared)
        assert not chat.ctx.user_data.get("history")
        for prompt, text in [(pizza, "pizza"), (coffee, "coffee")]:
            q = await chat.tap(prompt, "heard")
            assert bot.VOICE_TEXT["kh"]["heard"].format(text=text) in q.edit_message_text.await_args.args[0]
            buttons = q.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0]
            assert [b.callback_data for b in buttons] == ["vreply:text", "vreply:voice"]
        await chat.tap(pizza, "voice")
        assert pizza.reply_voice.await_args.args[0].getvalue() == b"male Answer for pizza"
        reused = await chat.tap(pizza, "text")
        reused.answer.assert_awaited_once_with(bot.VOICE_TEXT["kh"]["gone"], show_alert=True)
        await chat.tap(coffee, "text")
        assert coffee.reply_text.await_args.args[0] == "Answer for coffee"
        assert [m["text"] for m in chat.ctx.user_data["history"] if m["role"] == "user"] == ["pizza", "coffee"]
    asyncio.run(run())


def test_same_message_id_in_two_chats(chat):
    async def run():
        first = await chat.record("pizza", 1, chat_id=42)
        second = await chat.record("coffee", 1, chat_id=43)
        await chat.tap(second, "text")
        await chat.tap(first, "text")
        assert first.reply_text.await_args.args[0] == "Answer for pizza"
        assert second.reply_text.await_args.args[0] == "Answer for coffee"
    asyncio.run(run())


def test_expired_button_cannot_consume_a_newer_recording(chat, monkeypatch):
    async def run():
        monkeypatch.setattr(bot, "HISTORY_TURNS", 2)
        old = await chat.record("pizza", 1)
        await chat.record("coffee", 2)
        newest = await chat.record("tea", 3)
        for action in ("heard", "text", "voice"):
            q = await chat.tap(old, action)
            q.answer.assert_awaited_once_with(bot.VOICE_TEXT["kh"]["gone"], show_alert=True)
            q.edit_message_text.assert_not_awaited()
        await chat.tap(newest, "text")
        assert newest.reply_text.await_args.args[0] == "Answer for tea"
        await bot.clear_pending_voice(chat.ctx)
    asyncio.run(run())


@pytest.mark.parametrize("reset", [bot.new_cmd, bot.deleteme_cmd])
def test_reset_cancels_pending_answers(chat, monkeypatch, reset):
    async def run():
        started = asyncio.Event()

        async def slow_answer(message, context, text):
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(bot, "handle_text", slow_answer)
        data = chat.ctx.user_data
        settings = data.copy()
        data["history"] = [{"role": "user", "text": "old"}]
        first = await chat.record("pizza", 1)
        await asyncio.wait_for(started.wait(), timeout=2)
        second = await chat.record("coffee", 2)
        tasks = [p.task for p in data["voice_pending"].values()]
        await reset(NS(message=first), chat.ctx)
        assert all(task.cancelled() for task in tasks)
        assert data == (settings if reset is bot.new_cmd else {})
        for prompt, action in [(first, "heard"), (second, "voice")]:
            q = await chat.tap(prompt, action)
            lang = "kh" if reset is bot.new_cmd else "en"
            q.answer.assert_awaited_once_with(bot.VOICE_TEXT[lang]["gone"], show_alert=True)
            q.edit_message_text.assert_not_awaited()
            prompt.reply_voice.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize("lang", ["en", "kh"])
def test_voice_errors_follow_selected_language(chat, monkeypatch, lang):
    async def run():
        chat.ctx.user_data["lang"] = lang
        errors = bot.VOICE_TEXT[lang]
        assert (await chat.record("", 1, duration=61)).text == errors["long"]
        assert (await chat.record("", 2, size=3 * 1024 * 1024)).text == errors["big"]
        assert (await chat.record("", 3)).text == errors["unclear"]
        monkeypatch.setattr(bot, "allow_request", lambda uid: False)
        assert (await chat.record("", 4)).text == bot.RATE_LIMIT_TEXT[lang]
        monkeypatch.setattr(bot.voice, "available", lambda: False)
        assert (await chat.record("", 5)).text == errors["off"]
    asyncio.run(run())
