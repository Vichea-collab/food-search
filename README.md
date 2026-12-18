# ឃ្លានញ៉ាំ (Klean Nham) – Cambodian food RAG chatbot and dish photo recognition

One project for two courses, **Information Retrieval** and **Machine Learning**. Ask for a dish, a place or a time in
English or Khmer, or send a photo of a dish, and get places to eat in Phnom Penh.

| | Information Retrieval | Machine Learning |
|---|---|---|
| **Question** | Which places answer this question? | What dish is in this photo? |
| **Methods** | BM25, TF-IDF, Boolean, embeddings, hybrid ranking, reranking, RAG | small CNN, EfficientNet-B0 (transfer learning), CLIP zero-shot, K-fold, K-Means |
| **Data** | 14,441 places (names, menus, areas, hours) | Food-101 + photos of 33 Khmer dishes (134 dishes) |
| **Main notebook** | `notebook/rag_chatbot.ipynb` | `notebook/food_classification.ipynb` |
| **Details** | [Part 1](#part-1-information-retrieval) | [Part 2](#part-2-machine-learning) |

The two parts meet in the chatbot: the ML model names the dish in a photo, then the IR search finds places that serve it.

```
text or voice ─────────────────────────────┐
                                           ▼
photo ──▶ [ ML: which dish? ] ──▶ [ IR: hybrid search + rerank ] ──▶ [ AI writes the answer from the places found ]
```

Available as a website, a Telegram Mini App and a Telegram bot, plus a "How it works" demo page.

## Try it

| | Link |
|---|---|
| 🌐 Website (chat app) | **https://kleannham.luchtithvichea.com** |
| 🔎 "How it works" demo | https://kleannham.luchtithvichea.com/demo |
| 🤖 Telegram bot | **[@Klean_Nham_Bot](https://t.me/Klean_Nham_Bot)**: tap **Open app** in the bot for the Mini App |
| 📄 API documentation | https://kleannham.luchtithvichea.com/docs |

## Part 1: Information Retrieval

1. **Collect and clean** (`notebook/data_preprocessing.ipynb`): places from several sources -> `data/restaurants.csv`.
2. **Retrieve**: typo correction and English ↔ Khmer dish words, then BM25 + multilingual embeddings (ChromaDB) mixed
   into one score, with filters (price, area, open now, near me). TF-IDF and Boolean search are there to compare.
3. **Rerank** (optional): a cross-encoder re-orders the best places.
4. **Generate (RAG)**: an AI model (Gemini, or Ollama) writes a short answer using only the places found. If no model
   answers, or the user chooses none, the chat shows one line and the place cards.

A dish's name alone ("kuy teav", "គុយទាវ") or "what is amok?" says what the dish is; places come once the user asks
where to eat it ("where can I eat kuy teav?", "kuy teav near me").

**Retrieval results**, nDCG@5 (`results/eval_results.csv`, 160 questions labelled by word rules;
`results/eval_results_llm.csv`, 79 questions labelled by an AI model as a second opinion):

| Method | Word-rule labels | AI labels |
|---|---:|---:|
| TF-IDF | 0.639 | |
| BM25 + fuzzy | 0.812 | 0.762 |
| Embeddings only | 0.491 | 0.500 |
| Hybrid | 0.859 | 0.883 |
| **Hybrid + reranker** | **0.895** | **0.915** |

**Answer results** (`results/eval_generation_summary.csv`, 200 answers graded by an AI judge, mostly Gemini 3.1 Flash
Lite): faithfulness 0.94 (share of claims the place data supports), relevance 0.72 (scaled 0 to 1).

**AI models:** `LLM_MODELS` in `.env` lists the models users can choose from (first = default), e.g.
`gemini:gemini-3.5-flash-lite,gemini:gemini-3.6-flash`. If the chosen one is busy, the next one answers.

**Local model (Ollama + Qwen, free and unlimited, runs on this Mac):**

```bash
brew install ollama && brew services start ollama   # Ollama runs in the background, also after a restart
ollama pull qwen3.5:4b                              # 4 GB; qwen3.5:9b (7.6 GB) answers better but slower
```

then add it to `.env`, e.g. as the second model so it answers whenever Gemini is busy or out of free quota:
`LLM_MODELS=gemini:gemini-3.5-flash-lite,ollama:qwen3.5:4b=Qwen 3.5 4B (local),...` and `OLLAMA_MODEL=qwen3.5:4b`.
Users can also pick it in the model menu (web) or with `/model` (Telegram). Deciding what a message needs (follow-up
or new search) always uses the default model when it is available; the chosen model writes the answer.

**Better ranking (optional):** a cross-encoder re-orders the 10 best places for each question
(nDCG@5 0.859 → 0.895 on the word-rule labels, see `docs/reports/embedding-experiments.md`). It is off by default; set
`RERANK_MODEL=BAAI/bge-reranker-v2-m3` in `.env` (2.2 GB download once, about 0.2 s more per search, not used for "near me").

**Search again when nothing is found (always on):** if the conditions leave no place ("amok open now" at 3 am, "sushi
under $1"), the search drops them one at a time (open now, then price, then rating) and says so ("Nothing matched open
now, so I left that out."). If the words themselves match nothing, it tries the AI's other wording when that names a
dish we know. The area the user named is never dropped.

**Multi-query + HyDE (RAG-Fusion, measured, off by default):** the AI writes 2 other wordings of a search and a made-up
"ideal place" sentence; each is searched and the lists are merged with reciprocal rank fusion (the chat's planning call
writes them, so no extra call there). On our questions they did not beat hybrid + reranker and lost on the
second-opinion labels (see `docs/reports/embedding-experiments.md`), so they are off. To try them: `RAG_FUSION=1` and/or
`RAG_HYDE=1` in `.env`; the demo page then shows the wordings.

**RAG level:** `docs/reports/rag-level.md` says which RAG techniques the app uses, how each is measured, and what is left.

### Run the retrieval evaluation

```bash
venv/bin/python scripts/eval/eval_run.py --rerank BAAI/bge-reranker-v2-m3 --fusion   # retrieval: P@5, Recall@5, MRR, nDCG@5
venv/bin/python scripts/eval/eval_run.py --queries data/eval/queries_llm.csv --tag llm --rerank BAAI/bge-reranker-v2-m3 --fusion
venv/bin/python scripts/eval/eval_generation.py                                      # answers: faithfulness + relevance
```

`eval_run.py` scores 160 questions (`data/eval/queries.csv`, word-rule labels) or 79 (`queries_llm.csv`, labels by an AI
model) for each method, with 95% bootstrap intervals, into `results/eval_results*.csv`. `--fusion` adds multi-query,
HyDE and the full live search; the AI's wordings are saved in `data/eval/expansions.json`, so re-runs need no AI.
`eval_generation.py` grades the AI's answers with an AI judge, a stronger model when one is available (the RAGAS idea): each factual claim is
checked against the place data the bot was given (faithfulness) and the answer is rated for how well it answers the
question (relevance), for the 160 search answers and 40 follow-up answers, into `results/eval_generation*.csv`.

## Part 2: Machine Learning

The task is to name the dish in a photo. Three approaches are compared in `notebook/food_classification.ipynb`, on the
25,250 Food-101 test photos and 407 Khmer test photos (`results/food_classification/metrics.csv`):

| Model | Food-101 top-1 | Khmer top-1 |
|---|---:|---:|
| Small CNN, trained from scratch | 61.5% | 63.9% |
| **EfficientNet-B0, transfer learning** | **85.8%** | **80.6%** |
| CLIP, zero-shot | 80.9% | 33.7% |

### The model the app uses

The current EfficientNet-B0 recognizes 134 dishes, including 33 Khmer dishes. It was trained with separate training,
validation and test photos: validation picked the epoch, the temperature and the "sure" threshold, and the test photos
were used once, to report.

| Test set | Top-1 | Top-5 |
|---|---:|---:|
| 407 Khmer photos | 80.3% | 94.1% |
| Food-101 official test (25,250 photos) | 85.5% | 97.1% |
| 60 newer kuy teav, bok lhong and borbor photos | 86.7% | 100% |

Per-dish F1, the confusion matrix, calibration and Grad-CAM images are in `results/food_classification/phase4/`; the
commands are in `scripts/README.md`. The model in the comparison above is a different checkpoint, so its scores differ
slightly.

### How far to trust the scores

* **5-fold cross-validation** (on CLIP features with logistic regression): Khmer macro F1 0.80 ± 0.02. One test split
  is off by more than 0.15 F1 for 6 dishes, so do not judge a single dish from it (`results/food_classification/kfold/`).
* **K-Means label check**: looks for photos that sit far from the rest of their dish, to find wrong labels
  (`results/food_classification/clusters/`).

### Use it and retrain it

Upload a photo to identify a dish, then ask for its recipe, cooking time, ingredients or nearby places.

1. **Train** `notebook/food_classification.ipynb` on Kaggle or Colab (free GPU, ~2 h; instructions at the top of the notebook).
   It writes the figures and tables for the report to `results/food_classification/`. Copy `models/food101_efficientnet_b0.pt` into
   `models/`. Until then the app uses CLIP zero-shot, so photos already work.
2. **Recipes**: `data/recipes.csv` is built by `python scripts/dishes/recipes_foodcom.py` (needs `pip install pyarrow`;
   downloads ~450 MB of Food.com recipes into `data/raw/foodcom/`). 99 of the 101 dishes have a recipe; Food.com has
   no proper sashimi or takoyaki recipe, and the app says so.
2b. **What a dish is**: `data/dish_knowledge.csv` (built by `python scripts/dishes/dish_knowledge.py`): for each of the
   155 dishes, the first sentences of its Wikipedia article (104 dishes; CC BY-SA, so the app shows the source link) or
   our own one-line text, in English and Khmer. The Khmer is a machine translation (Gemini), checked by the script for
   Thai letters, English words and left-out sentences, and marked as translated in the app; a person should read it
   through. Questions like "is it spicy?" or "where does amok come from?" are answered by the AI from this text and
   the recipe only.

## How the code fits together

```
[ notebook/data_preprocessing.ipynb ]  collect and clean the places  ->  data/restaurants.csv
[ notebook/food_classification.ipynb ] train and test the photo models ->  models/
            │
            ▼
[ notebook/rag_chatbot.ipynb ]         indexing, search, evaluation, RAG, bot
            │  section 8 "Export" writes the backend
            ▼
[ backend/  (FastAPI + bot) ] ──JSON API──▶ [ frontend/  (React) ]   chat app, Telegram Mini App, demo
```

## Project structure

```
food-search/
├── notebook/
│   ├── rag_chatbot.ipynb          the ONLY place to change the backend code (section 8 generates backend/)
│   ├── data_preprocessing.ipynb   step 1: collect and clean the data into data/restaurants.csv
│   └── food_classification.ipynb  ML: Food-101 photo classifier (CNN vs EfficientNet-B0 vs CLIP zero-shot) -> models/
│
├── backend/                   GENERATED by notebook/rag_chatbot.ipynb – do not edit these files by hand
│   ├── food_search/
│   │   ├── config.py          settings + secrets (from .env)
│   │   ├── search.py          retrieval: cleaning, BM25 + typo fix, embeddings + ChromaDB, hybrid ranking
│   │   ├── dishes.py          photo -> dish (EfficientNet, or CLIP zero-shot until it is trained) + recipe answers
│   │   ├── llm.py             generation: prompt, AI models with fallback, plain result cards
│   │   ├── bot_handlers.py    the Telegram bot
│   │   └── api.py             FastAPI: /api/chat, /api/demo/…, serves the React frontend
│   ├── bot.py                 runs the Telegram bot only
│   └── web.py                 runs the website + API (and the bot, unless RUN_BOT=0)
│
├── frontend/                  React + Vite + TypeScript (edited directly)
│   ├── index.html
│   ├── public/                bot-avatar.svg / .png (also the Telegram bot's profile picture)
│   └── src/
│       ├── main.tsx, App.tsx  entry + routes: /  = chat app,  /demo = "How it works"
│       ├── lib/               API client + types, Telegram helpers, location, formatting
│       ├── i18n/              English and Khmer text
│       ├── theme/             light / dark / auto (and the Telegram theme)
│       ├── components/        shared: Avatar, Icon, Markdown, Segmented, ExternalLink
│       ├── features/chat/     chat page: messages, place cards, composer, profile, location sheet
│       ├── features/demo/     demo page: Ask, Compare retrieval, Data tabs
│       └── styles/            tokens.css (colours, themes), base.css
│
├── data/                      restaurants.csv, recipes.csv (101 dishes), eval/queries.csv, scraped/ (one file per source),
│                              raw/ (source dumps; raw/backups/ = safety copies of earlier versions), photos/
├── models/                    food101_classes.json + the live food101_efficientnet_b0.pt; archive/ = earlier checkpoints
├── scripts/                   command-line tools, grouped by job (see scripts/README.md); run from the project root
│   ├── collect/               scrapers (Foodpanda, GrabFood, OSM, Overture, ...) + run_all.py
│   ├── clean/                 merge, deduplicate, normalise, remove bad rows
│   ├── dishes/                recipes and dish knowledge
│   ├── photos/                collect Khmer food photos, build the training set, fine-tune the model
│   ├── eval/                  evaluation: retrieval metrics, generation grading, labelling sheets
│   └── sync_notebooks.py
├── docs/                      proposal/ (project proposal), reports/ (testing, RAG level, experiments, slides),
│                              guides/ (labelling guide, Khmer text and photo credits)
├── tests/                     pytest suite (310 tests): venv/bin/python -m pytest
├── requirements.txt, Dockerfile, .dockerignore    (also generated by the notebook)
├── .env.example               copy to .env and fill in your keys
├── chroma_db/                 vector index (generated)
├── results/                   evaluation results (generated)
└── .backups/                  local only (git-ignored): earlier versions of the generated backend, saved by the export
```

## Changing the backend

1. Edit the code in **`notebook/rag_chatbot.ipynb`, section 8 (Export)**: one cell per backend file.
2. Run the whole section. It writes `backend/`, `requirements.txt` and the `Dockerfile`; every generated file starts with
   a line saying so. A file it replaces is first saved in `.backups/export/<date_time>/`, so nothing is lost.
3. Restart `python backend/web.py` (or `python backend/bot.py`).

The frontend is a separate app: edit `frontend/src/` directly.

## Run

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill in TELEGRAM_TOKEN, GEMINI_API_KEY, LLM_MODELS, ...

cd frontend && npm install && npm run build && cd ..     # build the website once (and after frontend changes)
python backend/web.py                                     # http://127.0.0.1:8080
```

| What | Command | Open |
|---|---|---|
| Website + API + demo + bot | `python backend/web.py` | http://127.0.0.1:8080 |
| Website only (bot runs elsewhere) | `RUN_BOT=0 python backend/web.py` | http://127.0.0.1:8080 |
| Telegram bot only | `python backend/bot.py` | your bot in Telegram |
| Frontend with live reload | `cd frontend && npm run dev` (with `web.py` running) | http://localhost:5173 |
| Docker (builds the frontend too) | `docker build -t food-bot . && docker run --env-file .env -p 8080:8080 food-bot` | http://localhost:8080 |

Pages: `/` the chat app, `/demo` how answers are made (the 3 steps, retrieved rows, prompt, BM25 vs embeddings, data),
`/docs` API documentation. Only one process may poll a bot token at a time, so do not run `backend/bot.py` and
`backend/web.py` (with the bot) together.

## Tests

```bash
venv/bin/pip install pytest
venv/bin/python -m pytest tests -q                  # 310 tests (~5 min; Gemini and OpenStreetMap need internet)
venv/bin/python -m pytest tests -q -m "not network" # offline ones only
```

Results and what they cover: `docs/reports/testing-report.md`.

## Telegram Mini App

Telegram opens Mini Apps over HTTPS only. Put `backend/web.py` behind HTTPS (a server, Cloud Run, or a tunnel such as
`ngrok http 8080`), set `WEBAPP_URL=https://…` in `.env` and restart: the bot then shows an **Open app** button.

Bot profile picture: send `frontend/public/bot-avatar.png` to @BotFather with `/setuserpic`.

Place data © OpenStreetMap contributors (ODbL) and Overture Maps Foundation (Meta, CDLA Permissive 2.0).
