"""A place search in the chat and Telegram is RAG: the AI writes the answer from the retrieved places only. The model is
faked, so these tests use no AI quota."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from food_search import bot_handlers as bot
from food_search import llm

ANSWER = "1. is the best pick & it is close."


@pytest.fixture
def model(monkeypatch):
    """A fake AI model; returns the prompts it was given."""
    prompts = []

    def complete(prompt, model_id=None, **kwargs):
        if llm.valid_model_id(model_id) == llm.NO_LLM:      # the real one has no model to call then
            raise llm.NoModelAnswered()
        prompts.append(prompt)
        return ANSWER, {"id": "gemini:test", "provider": "gemini", "label": "Test model"}

    monkeypatch.setattr(llm, "complete", complete)
    return prompts


def test_chat_search_answer_is_written_from_the_retrieved_places(chat, model):
    d = chat("cheap pizza", direct=True)
    assert d["kind"] == "search" and d["answer"] == ANSWER
    assert d["provider"] == "gemini" and d["model_label"] == "Test model"
    assert d["results"][0]["name"] in model[-1] and "QUESTION: cheap pizza" in model[-1]


def test_no_model_answering_gives_the_lead_line(chat, monkeypatch):
    def down(*args, **kwargs):
        raise llm.NoModelAnswered()
    monkeypatch.setattr(llm, "complete", down)
    d = chat("cheap pizza", direct=True)
    assert d["provider"] == "facts" and d["answer"].startswith("Here's what I found") and d["results"]


def test_results_only_and_more_call_no_model(chat, model):
    d = chat("cheap pizza", direct=True, model="none")
    assert d["provider"] == "facts" and d["answer"].startswith("Here's what I found")
    more = chat("more", last_query="cheap pizza", context_ids=[p["id"] for p in d["results"][:5]])
    assert not model, more


def test_nothing_found_calls_no_model(chat, model):
    d = chat("qqzzxv", direct=True)
    assert not d["results"] and d["no_match"] and not model


def test_telegram_search_sends_the_ai_answer(client, model, monkeypatch):
    monkeypatch.setattr(bot, "expand_search", lambda *args: {})
    message = NS(reply_text=AsyncMock(), reply_chat_action=AsyncMock())
    ctx = NS(user_data={}, bot=NS(send_chat_action=AsyncMock()))
    asyncio.run(bot.run_query(message, ctx, "cheap pizza"))
    sent = message.reply_text.await_args.args[0]
    assert sent.startswith("1. is the best pick &amp; it is close.")
    assert ctx.user_data["history"][-1]["text"].startswith(ANSWER)


def test_photo_question_reply_says_which_ai_wrote_it(client, model):
    from food_search import api, dishes
    d = api.dish_reply(dishes.dish_json("pizza"), "en", "where can I eat this?")
    assert d["results"] and ANSWER in d["answer"]
    assert d["provider"] == "gemini" and d["model_label"] == "Test model"      # the web app badges these as AI
