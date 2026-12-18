"""Website + Telegram Mini App + "How it works" demo for the food search (RAG) chatbot.

Run (from the project folder):
    cd frontend && npm install && npm run build && cd ..     # once, and after changing the frontend
    python backend/web.py
then open
    http://127.0.0.1:8080        the chat app (also the Telegram Mini App)
    http://127.0.0.1:8080/demo   how it works: the 3 steps, retrieved rows, prompt, BM25 vs embeddings vs hybrid
    http://127.0.0.1:8080/docs   API documentation

While working on the frontend, run `npm run dev` in frontend/ instead (live reload on http://localhost:5173,
API calls are forwarded to this server).

It also runs the Telegram bot in the same process when TELEGRAM_TOKEN is set (RUN_BOT=0 turns that off,
e.g. while backend/bot.py is already running somewhere else: two pollers on one token conflict).
For the Mini App, Telegram needs the page on a public https:// address: put it behind HTTPS
(a server with a certificate, Cloud Run, or a tunnel such as `ngrok http 8080`),
set WEBAPP_URL to that address and restart. The bot then shows an "Open app" button.
"""
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure backend/ is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn

from food_search import search
from food_search.api import create_app
from food_search.bot_handlers import build_bot_app, setup_bot
from food_search.config import HOST, PORT, RUN_BOT, TELEGRAM_TOKEN

log = logging.getLogger("food_search.web")


@asynccontextmanager
async def bot_lifespan(app):
    """Starts the bot's polling next to the web server and stops it on shutdown."""
    bot_app = build_bot_app(TELEGRAM_TOKEN)
    await bot_app.initialize()
    await setup_bot(bot_app)                  # post_init only runs with run_polling(), so call it here
    await bot_app.start()
    await bot_app.updater.start_polling(drop_pending_updates=True)
    log.info("telegram bot is polling")
    try:
        yield
    finally:
        await bot_app.updater.stop()
        await bot_app.stop()
        await bot_app.shutdown()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)       # httpx logs URLs that contain the token
    search.init()
    with_bot = bool(TELEGRAM_TOKEN and RUN_BOT)
    if not with_bot:
        log.info("web only (no TELEGRAM_TOKEN, or RUN_BOT=0)")
    uvicorn.run(create_app(lifespan=bot_lifespan if with_bot else None), host=HOST, port=PORT, access_log=False)


if __name__ == "__main__":
    main()
