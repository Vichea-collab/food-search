# What level of RAG is Klean Nham? (17 Nov 2026, scores updated 18 Dec 2026)

**Short answer: a complete Modular RAG** (level 3 of the Naive → Advanced → Modular scale of Gao et al., *Retrieval-
Augmented Generation for Large Language Models: A Survey*, 2023/2024), with every retrieval step and the answers
measured. It is not Agentic RAG: the bot does not plan several searches, check its own answer and try again.

Every technique below is in the code, with the file and function. "Measured" means it was compared with and without it
on our evaluation questions (`scripts/eval/eval_run.py`, `scripts/eval/eval_generation.py`).

## Level 1: Naive RAG (index → retrieve → generate)

| Part | In Klean Nham | Where |
|---|---|---|
| Indexing | 14,441 places, each one document (name, dish, tags, area, menu, description), cleaned and de-duplicated | `data_preprocessing.ipynb`, `search.clean_df` |
| Vector store | Multilingual MiniLM embeddings in ChromaDB (cosine) | `search.build_text_index` |
| Retrieve | Top places for the question | `search.hybrid_search` |
| Generate | The AI answers from the retrieved rows only, never another place: in the chat, Telegram and the demo's Ask tab. With no model (the user chooses "No AI", or none answers) the chat and Telegram show a one-line lead and the place cards | `llm.build_prompt`, `llm.generate_answer`, `llm.search_answer` |

## Level 2: Advanced RAG (better questions in, better context out)

| Stage | Technique | In Klean Nham | Measured |
|---|---|---|---|
| Before retrieval | Query rewriting | The chat's planning call rewrites a message into a standalone search that keeps the earlier wishes ("any open now?" after "coffee near me" → "coffee open now near me") | conversation tests |
| | Query expansion | English ↔ Khmer dish synonyms (`expand_query`), typo correction (`fix_typos`), filler words removed | per kind: typo, dish_kh |
| | Metadata filters | Price, area, city, rating, open now / late, from the question's words (`parse_query_filters`, `apply_filters`); a condition the data cannot check is reported, not applied | "Hybrid (no filters)" 0.754 vs "Hybrid" 0.876 nDCG@5 |
| | Geocoding | "near CADT" → OpenStreetMap → distance ranking | "near" questions |
| | Multi-query, HyDE | Built and measured, **off by default** (see below) | yes: no clear gain |
| Retrieval | Hybrid search | BM25 + fuzzy + embeddings, min-max fused, + rating / distance / home-city bonus, dish-must-match rule | BM25 0.817, embeddings 0.493, hybrid 0.876 |
| After retrieval | Reranking | Cross-encoder `BAAI/bge-reranker-v2-m3` on the top 10 | 0.876 → 0.924 nDCG@5, paired +0.05 |
| | Relevance cut-off | Places that do not really match are dropped: an honest "nothing matches" instead of filler | tests |
| | Context compression | The answer prompt gets only the menu items that matter (dish first, cheapest for a price question, 8 at most) instead of whole menus: the prompt for "cheap coffee near CADT" went from 55,249 to 5,326 characters | `llm.prompt_menu`, test |

## Level 3: Modular RAG (separate modules, chosen per message)

| Module (survey name) | In Klean Nham | Where |
|---|---|---|
| Routing | Each message goes to one path: search, follow-up about the places shown, small talk, recipe, what a dish is, "more", photo, voice | `llm.plan_turn`, `api.answer_chat`, `dishes.recipe_intent` |
| Adaptive retrieval (retrieve only when needed) | Follow-ups ("which one is cheapest?") and small talk are answered without a new search | `llm.answer_followup`, `llm.chat_reply` |
| Memory | The last turns and the places on screen ("number 2", "another one?", "what about amok instead?", "more") | `HISTORY_TURNS`, `context_ids`, `same_search` |
| Search module / tools | OpenStreetMap geocoding; Google Maps place links | `search.geocode_place`, `place_ids.py` |
| Iterative retrieval (search again) | Nothing found → the conditions are dropped one at a time (open now, price, rating; never the area) and the answer says so; words that match nothing → an AI wording that names a known dish | `search.search_with_retry`, `llm.retry_note` |
| Fusion (RAG-Fusion) | Multi-query + reciprocal rank fusion, with guards; measured, off by default | `search.hybrid_search(variants=, hyde=)`, `llm.expand_search` |
| Predict (HyDE) | A made-up "ideal place" sentence searched by embeddings; measured, off by default | same |
| Multimodal input | Photo → dish (EfficientNet, 134 dishes) → search; voice → text → search | `dishes.py`, `voice.py` |
| Facts built from data | Lists, tables, menus and "all share one value" answers are built from the rows, not written by the AI, so they cannot be made up | `llm.facts_answer`, `llm.which_answer` |
| Model fallback | The chosen model, then the next ones in `LLM_MODELS`, then plain cards | `llm.complete` |

## Evaluation

**Retrieval** (`results/eval_results.csv`, 160 questions, word-rule labels; `results/eval_results_llm.csv`, 79 questions,
labels by an AI model as a second opinion), nDCG@5 with 95% bootstrap intervals:

| | word-rule labels | second-opinion labels |
|---|---|---|
| BM25 + fuzzy | 0.817 (0.77-0.86) | 0.587 (0.51-0.66) |
| Embeddings only | 0.493 (0.43-0.56) | 0.498 (0.41-0.59) |
| Hybrid | 0.876 (0.84-0.91) | 0.738 (0.67-0.81) |
| **Hybrid + reranker (live)** | **0.924** (0.89-0.95), P@5 0.90, MRR 0.962 | **0.809** (0.75-0.87) |
| + multi-query + HyDE | 0.928, paired +0.003 [−0.001, +0.008] | 0.794, paired −0.015 [−0.037, +0.006] |

The word-rule labels were judged again on the data of 18 December 2026. The second-opinion labels were not: 61 of the
386 places in the reranker's top 5 were never judged by the AI and count as wrong, so that column reads low.

Multi-query and HyDE were built, measured and switched off: they make no clear difference on either label set (both
intervals include zero), and each search costs one more AI call. Details of the first measurement, on older data:
`docs/reports/embedding-experiments.md`. This is a result, not a gap: the survey's techniques are options to measure, and
here the reranker and the hand-made English/Khmer synonyms already do their job.

**Answers** (`results/eval_generation_summary.csv`, graded 30 November 2026, before the latest data change): another AI
model grades each answer against exactly the place data the bot was given. Faithfulness = the share of the answer's
factual claims that the data supports; relevance = how well it answers the question (1-5, scaled to 0-1). This is the
RAGAS idea with an LLM judge.

| Answers | Faithfulness | Relevance |
|---|---|---|
| All 200 | 0.94 (0.91-0.96) | 0.72 (0.69-0.76) |
| 160 searches | 0.95 (0.92-0.98) | 0.70 (0.67-0.73) |
| 40 follow-ups | 0.89 (0.80-0.97) | 0.81 (0.70-0.91) |

The judge was Gemini 3.1 Flash Lite for 171 answers, Gemini 3.6 / 3.5 Flash for 18 and the local Qwen 3.5 4B for 11,
because the stronger models have small free quotas.

## What would make it Agentic RAG (level 4)

1. **Self-check before replying**: grade the answer against the rows (as `eval_generation.py` does offline) and rewrite
   or drop an unsupported claim before the user sees it (Self-RAG / CRAG style).
2. **Multi-step questions**: split "a cheap kuy teav place near CADT that is open late and delivers" into steps, search
   for each, and combine.
3. **The model decides when and what to search** (tool calls), instead of the fixed routing rules and one planning call.

Each of these costs extra AI calls per message; on the free Gemini tier (20 calls a day for the stronger models, ~15 a
minute for the light one) that is the real limit.
