"""Settings and secrets. Values come from environment variables (or .env when run locally)."""
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]    # project root: backend/food_search/config.py -> food-search/
load_dotenv(ROOT / ".env", override=False)    # does nothing if there is no .env (e.g. in Docker)


def get_secret(name, default=""):
    return (os.getenv(name) or default).strip()


DATA_DIR = ROOT / "data"
EVAL_DIR = DATA_DIR / "eval"
RESULTS_DIR = ROOT / "results"
CHROMA_DIR = ROOT / "chroma_db"
BACKEND_DIR = ROOT / "backend"


# --- secrets & provider settings (values are never printed) ---
TELEGRAM_TOKEN = get_secret("TELEGRAM_TOKEN")
GEMINI_API_KEY = get_secret("GEMINI_API_KEY")
GOOGLE_MAPS_API_KEY = get_secret("GOOGLE_MAPS_API_KEY")   # optional: map links open the exact Google Maps listing (Places API)
GEMINI_MODEL = get_secret("GEMINI_MODEL")          # no hardcoded model: set it in .env
OLLAMA_MODEL = get_secret("OLLAMA_MODEL")          # e.g. any model you pulled with `ollama pull`
OLLAMA_HOST = get_secret("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_API_KEY = get_secret("OLLAMA_API_KEY")      # only for Ollama cloud: OLLAMA_HOST=https://ollama.com
LLM_PROVIDER = get_secret("LLM_PROVIDER", "gemini").lower()   # gemini | ollama | none
# Models users can choose from (web app, demo, Telegram /model). Comma-separated provider:model, first = default,
# optional "=Label". Empty = just GEMINI_MODEL / OLLAMA_MODEL. e.g. gemini:gemini-3.5-flash-lite,gemini:gemini-3.5-flash
LLM_MODELS = get_secret("LLM_MODELS")
EMBED_MODEL = get_secret("EMBED_MODEL", "paraphrase-multilingual-MiniLM-L12-v2")
SHEET_CSV_URL = get_secret("SHEET_CSV_URL")          # optional: Google Sheet with the places
SHEET_QUERIES_URL = get_secret("SHEET_QUERIES_URL")  # optional: Google Sheet tab with eval queries
TG_API_ID = get_secret("TG_API_ID")                  # optional: Telegram API (my.telegram.org) for seller channels
TG_API_HASH = get_secret("TG_API_HASH")
ADMIN_IDS = {int(x) for x in re.split(r"[,\s]+", get_secret("ADMIN_IDS")) if x.isdigit()}

# --- website / Telegram Mini App / demo (python web.py) ---
FRONTEND_DIR = ROOT / "frontend"                    # the React app (website + Telegram Mini App + demo)
FRONTEND_DIST = FRONTEND_DIR / "dist"               # its production build (npm run build), served by web.py
WEBAPP_URL = get_secret("WEBAPP_URL").rstrip("/")    # public https:// address of web.py: enables the bot's "Open app" button
HOST = get_secret("HOST", "127.0.0.1")               # 0.0.0.0 inside Docker / on a server
PORT = int(get_secret("PORT", "8080"))
RUN_BOT = get_secret("RUN_BOT", "1") != "0"          # web.py also runs the bot (polling) when TELEGRAM_TOKEN is set
MAX_PHOTO_MB = 8
ENABLE_DEMO = get_secret("ENABLE_DEMO", "1") != "0"     # the "How it works" page (/demo) and its API (/api/demo/...)

# --- search settings ---
TOP_K = 5                 # results shown per query
HYBRID_WEIGHT = 0.5       # 0 = only BM25, 1 = only embeddings
RATING_BOOST = 0.05       # small bonus for well-rated places
HOME_CITY_BONUS = 0.05    # bonus for Phnom Penh places when the question names no city or khan
DISTANCE_WEIGHT = 0.15    # bonus for nearby places (only when a location is given)
NEAR_POOL = 40            # "near me": the closest of the (up to) 40 most relevant places are shown first
EMBED_CANDIDATES = 5000   # places scored by embeddings per query: all of them for datasets up to this size
MIN_EMBED_SIM = 0.45      # no keyword hit and cosine below this = "not a match" (chosen for MiniLM)
RERANK_MODEL = get_secret("RERANK_MODEL")   # cross-encoder that re-orders the best places, e.g. BAAI/bge-reranker-v2-m3 (2.2 GB); empty = off
RERANK_TOP = 10           # how many of the best places the reranker puts in order (the rest keep their order)
# Multi-query + HyDE (RAG-Fusion): the AI writes 2 other wordings of a search and a short made-up "ideal place" text;
# each is searched and the lists are merged with reciprocal rank fusion. OFF by default: measured on 17 Nov
# (docs/reports/embedding-experiments.md) they did not beat hybrid + reranker (nDCG@5 0.920 vs 0.922 on the word-rule labels) and
# lost on the second-opinion labels (0.873 vs 0.915, paired -0.042 [-0.063, -0.023]); each also costs an AI call.
RAG_FUSION = get_secret("RAG_FUSION", "0") == "1"   # the other wordings; 1 = on
RAG_HYDE = get_secret("RAG_HYDE", "0") == "1"       # the made-up place text; 1 = on
RRF_K = 60                # reciprocal rank fusion: score = sum of 1 / (RRF_K + rank) over the lists (the usual 60)
FUSION_MAIN_WEIGHT = 5.0  # the user's own wording counts this many times in the merge (the AI's wordings once each);
                          # 2 -> nDCG@5 0.913, 3 -> 0.918, 5 -> 0.919 (plain hybrid + reranker 0.922), 17 Nov
FUSION_AS_CANDIDATES = get_secret("FUSION_AS_CANDIDATES", "1") == "1"   # with the reranker the wordings only add candidates
                          # (second-opinion labels: both -0.051 merged first, -0.042 as candidates)
EXPAND_TIMEOUT_S = 10     # one quick attempt for the wordings (Gemini's minimum); slow or busy = the plain search
TYPO_CUTOFF = 75          # rapidfuzz score needed to auto-correct a query word
FUZZY_MIN = 0.70          # minimum fuzzy score for the typo fallback
CHEAP_MAX_USD = 3.0       # what "cheap" means
LATE_HOUR = 23            # "open late" = closes at 23:00 or later (or after midnight)
KHR_PER_USD = 4100        # riel per dollar (approximate, change if needed)
TZ = ZoneInfo("Asia/Phnom_Penh")

# --- LLM & bot settings ---
LLM_TIMEOUT_S = 20
OLLAMA_TIMEOUT_S = 60     # local models can be slow on the first call
RATE_LIMIT_PER_MIN = int(get_secret("RATE_LIMIT_PER_MIN", "30"))   # per user; a lively conversation reaches 10 a minute
TG_POST_LIMIT = 100       # recent posts read per seller channel

# --- voice: speak a question (Khmer or English), hear the answer ---
VOICE_ENABLED = get_secret("VOICE_ENABLED", "1") != "0"
STT_MODEL = get_secret("STT_MODEL")                 # Gemini model that transcribes; empty = the first Gemini model of LLM_MODELS
MAX_VOICE_SECONDS = 60
MAX_VOICE_MB = 2
VOICES = {                                           # edge-tts voices: two Khmer voices that read Khmer and English
    "female": get_secret("EDGE_VOICE_FEMALE") or get_secret("EDGE_VOICE_KH_FEMALE", "km-KH-SreymomNeural"),
    "male": get_secret("EDGE_VOICE_MALE") or get_secret("EDGE_VOICE_KH_MALE", "km-KH-PisethNeural"),
}
