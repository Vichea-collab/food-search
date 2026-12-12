# ឃ្លានញ៉ាំ (Klean Nham) — Khmer–English Food Search
*Information Retrieval Course Project Presentation*

**Team:** Chhoeun Venghourt · Luch Tithvichea · Heng Hakley  
**App & Demo:** Web Chat (`/`) · "How it Works" Demo (`/demo`) · Telegram Bot (`@Klean_Nham_Bot`) · API Docs (`/docs`)

---

## Slide 1 — Problem & Information Need
- **User:** Phnom Penh residents, students, and visitors looking for where to eat or order food.
- **Bilingual & noisy queries:**
  - English, Khmer, and romanized Khmer (`kuy teav`, `គុយទាវ`, `នំបញ្ចុក`, `amok`)
  - Spelling variants & typos (`carry nodle`, `kuytiew`)
  - Structured constraints (`cheap`, `under $5`, `open now`, `open late`, `in Toul Kork`, `near CADT`, `near me`)
- **Gap in standard map apps:** Weak dish-level search across Khmer/English menus and online-only food sellers.

---

## Slide 2 — Data Collection & Responsible Crawling
- **Multi-source corpus (`data/restaurants.csv`: 14,441 places in Phnom Penh):**
  - OpenStreetMap Overpass (`1,830` venues, ODbL), Overture Maps, Foodpanda Cambodia (`3,500+` venues/menus), Cambodia Yellow Pages, Canby Publications, WOWNOW Telegram Deals, FoodChow, GrabFood.
  - Dish knowledge & recipes: Wikidata (`31` dishes), Wikipedia summaries (`104` dishes, CC BY-SA), Food.com (`99/101` Food-101 recipes).
- **Responsible crawling (`scripts/collect/robots.py`):**
  - Reads `robots.txt` before crawling, skips disallowed paths, enforces `Crawl-delay` (RFC 9309), and uses official APIs with rate limits & named User-Agent.
- **Deduplication & provenance (`scripts/clean/preprocess_and_dedup.py`, `notebook/data_preprocessing.ipynb`):**
  - Spatial near-duplicate removal, phone/brand matching, Phnom Penh scoping (`remove_non_phnom_penh.py`), and facts-only menu cleanup (`remove_template_menus.py`).
  - Every record preserves `source`, `source_url`, `page_url`, and `menu_source`.

---

## Slide 3 — Preprocessing, Inverted Index & Boolean Search
- **Text normalization & tokenization (`backend/food_search/search.py`):**
  - `normalize_text`: Unicode **NFC** normalization (critical for Khmer), zero-width character stripping, whitespace collapse, lowercasing.
  - `tokenize`: English alphanumeric extraction + light plural stemming, Khmer domain vocabulary matching + character **2/3-grams** (since Khmer has no word spaces).
  - **Stop-word removal (`STOP_WORDS`):** English + Khmer function words filtered for classical indexing.
- **Inverted Index (`build_inverted_index`):**
  - Maps **27,687** unique stop-word-filtered terms → `{doc_idx: term_frequency}` posting lists across **14,441** documents.
- **Boolean Retrieval (`eval_boolean_query`, `boolean_search`):**
  - Recursive-descent parser over inverted-index posting lists supporting **`AND`**, **`OR`**, **`NOT`**, parentheses `(...)`, quoted phrases `"..."`, and implicit `AND`.
  - Example: `pizza AND NOT coffee` → `(pizza AND (NOT coffee))` (281 exact matches, tie-broken by TF-IDF cosine).

---

## Slide 4 — Classical Search Methods: TF-IDF vs. Cosine vs. BM25
1. **TF-IDF (`tfidf_search`):**
   - Unnormalized dot product over `(1 + log(tf)) * idf` weights.
   - *Strength:* Strong on exact name/area matches when a restaurant has rich text.
   - *Weakness:* Biased toward longer documents with many menu items.
2. **TF-IDF + Cosine Similarity (`tfidf_cosine_search`):**
   - L2-normalized Vector Space Model (`0–1` score).
   - *Strength:* Removes long-document bias (`dish` nDCG@5: `0.77 → 0.80`; `dish_kh`: `0.52 → 0.70`).
   - *Weakness:* Strict L2 norm penalizes restaurants with large menus on exact `named` queries (`0.99 → 0.74`).
3. **BM25 + Typo Fix (`bm25_search`):**
   - Term-frequency saturation (`k1`) + soft length normalization (`b`) + RapidFuzz typo correction (`carry nodle` → `curry noodle`) + fuzzy fallback.
   - *Strength:* Outperforms TF-IDF and Cosine across overall metrics (`0.812` nDCG@5) and handles typos (`0.79` vs `0.30`/`0.20`).

---

## Slide 5 — Web Graph Analysis (Why Not Applicable)
- **Criterion:** *Build a directed graph from links between pages; apply PageRank and HITS (If applicable).*
- **Why N/A here:**
  - Our corpus consists of structured restaurant/seller entities aggregated from directories, maps, and delivery listings rather than a hyperlinked web graph where restaurants link to one another.
  - Recording `source_url` and `page_url` provides external provenance links to sources/ordering pages, not an internal citation/link graph.
  - Instead of link authority, quality/popularity signals come from venue ratings (`rating_boost`), geographic distance (`haversine_km`), and menu verification.

---

## Slide 6 — Evaluation Setup & Metrics
- **Test sets:**
  - `data/eval/queries.csv`: **160** queries across 7 categories (`area`, `dish`, `dish_kh`, `meaning`, `named`, `near`, `typo`).
  - `data/eval/queries_llm.csv`: **79** queries with independent LLM-assisted relevance labels (`eval_agree.py`).
- **Metrics (`scripts/eval/eval_run.py`):**
  - **P@5**, **Recall@5**, **F1@5**, **MAP@5**, **MRR**, **nDCG@5** with 95% bootstrap confidence intervals (`results/eval_results*.csv`).
- **Generation evaluation (`scripts/eval/eval_generation.py`):**
  - Faithfulness (claims grounded in retrieved rows) and Relevance graded via LLM-as-judge (`results/eval_generation*.csv`).

---

## Slide 7 — Retrieval Results & Error Analysis
*(Measured on 160 queries × 14,441 places via `scripts/eval/eval_run.py --rerank BAAI/bge-reranker-v2-m3 --fusion`; offline run, so `near` geocoding fell back without Nominatim.)*

| Method | P@5 | Recall@5 | F1@5 | MAP@5 | MRR | nDCG@5 |
|---|---|---|---|---|---|---|
| TF-IDF | 0.617 | 0.166 | 0.211 | 0.584 | 0.715 | 0.639 |
| TF-IDF + Cosine | 0.581 | 0.150 | 0.188 | 0.563 | 0.708 | 0.613 |
| BM25 + fuzzy | 0.790 | 0.189 | 0.242 | 0.779 | 0.857 | 0.812 |
| Embeddings (MiniLM) | 0.481 | 0.081 | 0.122 | 0.446 | 0.576 | 0.491 |
| Hybrid (no filters) | 0.740 | 0.180 | 0.229 | 0.721 | 0.819 | 0.762 |
| Hybrid | 0.834 | 0.207 | 0.263 | 0.828 | 0.900 | 0.859 |
| Hybrid + multi-query + HyDE | 0.840 | 0.203 | 0.262 | 0.838 | 0.901 | 0.864 |
| **Hybrid + reranker (`bge-reranker-v2-m3`)** | **0.864** | **0.214** | **0.274** | **0.877** | **0.930** | **0.895** |

*(Full 14-method comparison + 95% CIs saved in [results/eval_results.csv](file:///Users/luchtithvichea/Desktop/project/food-search/results/eval_results.csv) and [results/eval_results_ci.csv](file:///Users/luchtithvichea/Desktop/project/food-search/results/eval_results_ci.csv).)*

- **Weak / incorrect results observed:**
  - **Embeddings alone on Khmer (`dish_kh` nDCG@5 = `0.09`):** `paraphrase-multilingual-MiniLM-L12-v2` was not trained on Khmer; `expand_query` + BM25 Khmer n-grams rescue it (`0.91`).
  - **Typos without fuzzy/correction (`typo` nDCG@5):** TF-IDF (`0.30`) and TF-IDF Cosine (`0.20`) fail completely on misspelled tokens; BM25 + RapidFuzz reaches `0.79`.
  - **Spatial / attribute filters:** Without parsing `"open late"` or `"in Toul Kork"`, lexical/dense matching misses constraints (`Hybrid no filters` `0.762` vs `Hybrid` `0.859`).

---

## Slide 8 — Modern Retrieval & RAG (Bonus)
- **Dense search:** Multilingual SentenceTransformer (`paraphrase-multilingual-MiniLM-L12-v2`) in ChromaDB (`hnsw:space: cosine`).
- **Hybrid search:** Min-max normalized BM25 + Cosine Embeddings (`HYBRID_WEIGHT`), query filter parsing, and `haversine_km` distance scoring.
- **Cross-encoder reranking:** `BAAI/bge-reranker-v2-m3` re-scores top candidates (measured in `docs/reports/embedding-experiments.md`).
- **RAG-Fusion (Multi-query + HyDE):** Evaluated via `eval_run.py --fusion`; **off by default** because it did not outperform Hybrid + reranker on our test sets while adding latency.
- **Grounded RAG (`backend/food_search/llm.py`):** Gemini / Ollama writes concise answers strictly from retrieved place rows, citing source links and displaying result cards alongside.

---

## Slide 9 — Working Application & Live Demonstration
- **Web Chat (`/`):** Bilingual English/Khmer chat, voice input/output, location sharing, photo-to-dish recognition (`EfficientNet-B0`), and place cards with source/map links.
- **Interactive IR Demo (`/demo`):**
  - **Ask (RAG):** Inspect query understanding, retrieved & scored rows, and exact LLM prompt.
  - **Compare retrieval:** Side-by-side ranking for **TF-IDF**, **TF-IDF Cosine**, **BM25**, **Embeddings**, and **Hybrid** (with adjustable hybrid weight slider) + live **Boolean search (`AND`, `OR`, `NOT`)** over the inverted index.
  - **Photo (ML) & Data:** Classifier pipeline and corpus coverage charts.

---

## Slide 10 — Architecture, Reproducibility & Key Takeaways
- **Single source of truth:** [notebook/food_search.ipynb](file:///Users/luchtithvichea/Desktop/project/food-search/notebook/food_search.ipynb) exports `backend/` ([search.py](file:///Users/luchtithvichea/Desktop/project/food-search/backend/food_search/search.py), [api.py](file:///Users/luchtithvichea/Desktop/project/food-search/backend/food_search/api.py), [llm.py](file:///Users/luchtithvichea/Desktop/project/food-search/backend/food_search/llm.py)).
- **Automated verification:** End-to-end `pytest` suite (`tests/test_chatbot.py`) + reproducible eval scripts (`scripts/eval/eval_run.py`, `scripts/eval/eval_generation.py`).
- **Key lesson:** Dense embeddings alone fail on low-resource Khmer and exact restaurant names; combining classical IR (BM25 + inverted index + filters) with embeddings and optional reranking gives the strongest, most reliable system.
