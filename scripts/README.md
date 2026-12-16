# 🇰🇭 Cambodia Nationwide Food & Restaurant Scrapers Suite

Comprehensive scraping, parsing, pricing calibration, and conversational normalization pipeline to build a dataset scoped to **all of Cambodia** (Phnom Penh, Siem Reap, Battambang, Sihanoukville, Kampot, Kandal, and all provinces).

Engineered for conversational food search chatbots that answer questions about:
1. **Dish & Cuisine Discovery**: English and Khmer dish names (`គុយទាវ`, `បាយសាច់ជ្រូក`, `ឡុកឡាក់`, `អាម៉ុក`, `កាហ្វេ`, etc.).
2. **Pricing (`price_usd`)**: Meal benchmarks, exact promotion prices in USD and KHR (`$1.90`, `$2.50`, `$5.00`, `20,500៛`).
3. **Ordering & Contact Instructions ("How to order / how to contact")**: Public phone numbers (`phone_public`), online ordering links (`page_url`), delivery platform routes, and operating hours (`open_hour`–`close_hour`).
4. **Nationwide Geographic Coverage**: All 25 provinces/municipalities across Cambodia.

---

## 📊 Standardized Dataset Schema (18 + 1 Columns)

Every scraper and pipeline component outputs this exact column specification:

| Column | Type | Example | Description |
|---|---|---|---|
| `id` | String | `fp-ghpk`, `canby-0001` | Unique venue identifier |
| `name` | String | `Castella Le Gato (ខាសស្តេឡា)` | Restaurant or brand name in English / Khmer |
| `dish_en` | String | `noodles`, `kuy teav`, `pizza` | English culinary category |
| `dish_kh` | String | `គុយទាវ`, `បាយសាច់ជ្រូក`, `ភីហ្សា` | Khmer culinary category (`dish_kh`) |
| `description` | String | *Serving pizza in Siem Reap...* | Conversational notes (dish, price, ordering, hours) |
| `tags` | String | `restaurant;pizza;delivery` | Semicolon-delimited searchable tags |
| `price_usd` | Float | `2.50`, `5.00`, `1.90` | Meal price or deal benchmark in USD |
| `area` | String | `Siem Reap`, `Kampot`, `Daun Penh` | Province, Municipality, or Khan |
| `lat` | Float | `11.5564`, `13.3612` | Latitude coordinate |
| `lng` | Float | `104.9282`, `103.8596` | Longitude coordinate |
| `rating` | Float | `4.5` | Venue star rating |
| `open_hour` | Float | `7.0`, `10.5` | Opening hour in 24h format |
| `close_hour` | Float | `22.0`, `23.0` | Closing hour in 24h format |
| `source` | String | `foodpanda`, `yellowpages-cambodia` | Primary data origin |
| `source_url` | String | `https://...` | Web listing or catalog URL |
| `date` | Date | `2026-11-05` | Scraping / verification date |
| `phone_public`| String | `+855 88 580 0010` | Public contact for takeout / reservations |
| `page_url` | String | `https://facebook.com/...` | Social page, website, or direct order link |

---

## 📂 Architecture & Data Sources

| Source | Geographic Scope | Technique & Extraction Details | Records |
|---|---|---|---|
| **Foodpanda Cambodia** | **Nationwide** (All 25 provinces) | XML Sitemap crawler parsing 12,000+ restaurant partner slugs across Siem Reap, Sihanoukville, Battambang, Kampot, Phnom Penh, etc. Populates bilingual `dish_en` and `dish_kh`, dual-currency prices, and ordering links. | **3,500+ venues** |
| **Cambodia Yellow Pages** | **Nationwide Major Cities** | Crawls `city:Phnom_Penh`, `city:Siem_Reap`, `city:Sihanoukville`, `city:Battambang`, `city:Kampot`, `city:Kampong_Cham`. Extracts Google Maps GPS coords, phone numbers, addresses, and hours. | **120+ venues** |
| **WOWNOW Telegram Deals** | **Nationwide Delivery** | Deep multi-page web preview parser (`t.me/s/wownow_fooddelivery`). Extracts promotional menus, exact USD & KHR prices, dish images (`cdn5.telesco.pe`), and ordering instructions. | **200 deals** |
| **Canby Publications** | **Phnom Penh & Central Hubs** | Leaf-table parser extracting cuisines, opening hours, phones, addresses, and website links. | **127 venues** |
| **OpenStreetMap Overpass** | **Phnom Penh & Provincial Hubs** | Extracts food & beverage amenities (`restaurant`, `cafe`, `fast_food`, `bakery`), opening hours, GPS coords, and Khmer/English bilingual names. | **1,830 venues** |
| **Wikidata & Lexicon** | **Nationwide Khmer Cuisine** | SPARQL graph query extracting authentic Cambodian dishes (`Q424`), descriptions, translations, and regional specialties. | **31 dishes** |
| **FoodChow & GrabFood** | **Key Urban Centers** | Open ordering directory scraping + Next.js hydration category harvester. | **21 listings** |

---

## 🤖 Polite crawling (robots.txt)

Every scraper that downloads web pages goes through `scripts/collect/robots.py` (`robots.get(url, ...)` instead of
`requests.get`). Before the first page of a site it reads that site's `robots.txt`, then:

- a page that `robots.txt` disallows is **not downloaded** (it is skipped like a failed download);
- the site's `Crawl-delay` / `Request-rate` is kept between two requests (GrabFood asks for 2 s), on top of each
  scraper's own pause;
- a missing `robots.txt` (404, 403) means no rules; one that cannot be read (5xx, no answer) blocks the site and is
  asked again after 10 minutes (the rules of RFC 9309, the robots.txt standard).

Checked on 2026-11-10, every page the scrapers use is allowed: Foodpanda (sitemap and `/restaurant/` pages), GrabFood
(2 s crawl delay), Grab's sitemap host, Cambodia Yellow Pages, FoodChow, Canby (no robots.txt) and Telegram's public
channel pages (no robots.txt). Check any address with `python scripts/collect/robots.py <url>`.

Wikipedia, Wikidata and OpenStreetMap Overpass are used through their official APIs, not crawled. Their
`robots.txt` is meant for crawlers (it disallows the API paths), so those scripts follow the APIs' usage policies
instead: a named User-Agent and few requests (one query each for Wikidata and Overpass; Wikipedia summaries one
per second, waiting and retrying when the service says it is busy).

The website itself has a `robots.txt` too (`frontend/public/robots.txt`): search engines may list `/` and `/demo`,
and stay out of `/api/` and the API docs.

## 🗂 Layout

Run every script from the project root (`./venv/bin/python scripts/<group>/<script>.py`).

| Folder | What is in it |
|---|---|
| `collect/` | one scraper per source (Foodpanda, GrabFood, Yellow Pages, Canby, FoodChow, WOWNOW, OSM, Overture, Wikidata), `robots.py` (crawl rules), `run_all.py` |
| `clean/` | `normalize_and_merge`, `preprocess_and_dedup`, `apply_*` (add platform / Overture details), `remove_*` (bad rows), disabled menu enrichers |
| `dishes/` | `recipes_foodcom`, `recipes_khmer`, `dish_knowledge`, `add_harvested_dishes` |
| `photos/` | Khmer photo collection and checking, `khfood_build`, `train_khmer_finetune` |
| `eval/` | `eval_build`, `eval_run`, `eval_generation`, `eval_sheet`, `eval_agree` |
| `sync_notebooks.py` | copies the working backend code into the notebooks |

## 🧠 Training the dish photo model (train / validation / test)

```bash
./venv/bin/python scripts/photos/split_khfood.py          # Khmer photos -> train, val, test (near-copies kept together)
./venv/bin/python scripts/photos/train_classifier.py --out models/food101_efficientnet_b0.v3.pt     # ~70 min on an M-series Mac
./venv/bin/python scripts/photos/evaluate_classifier.py models/food101_efficientnet_b0.v3.pt \
    --compare models/food101_efficientnet_b0.pt --write   # F1 per dish, confusion matrix, calibration, thresholds
./venv/bin/python scripts/photos/gradcam.py models/food101_efficientnet_b0.v3.pt                    # where the model looked
```

Only the validation photos pick the epoch, the temperature and the confidence thresholds; the test photos are used once,
to report. Results are in `results/food_classification/phase2/`, the split lists in `results/food_classification/khmer_split/`.
The live model is never overwritten: copy the new checkpoint over `models/food101_efficientnet_b0.pt` to use it.

**Label audit and retrain of 13 December (the new model was not made live).** All 407 Khmer test photos were checked by eye:
26 are wrong (drawings, or another dish), listed in `khmer_split/test_label_errors.txt` and scored separately. 192 bad
train / validation photos are in `khmer_split/excluded.txt`, and the split now drops near-copies of test photos from 0.90
similarity (it was 0.95). The retrained model was no better: 79.6% top-1 against 80.8% for the live one (83.5% against
84.3% on correct labels), and no better on kuy teav, bok lhong or borbor. The live model had trained on near-copies of 35
test photos; on the other 372 it scores 79.6% and the new one 78.2%. Weak dishes have only 5 to 7 usable test photos
each, so more real photos are needed before a change can be measured. Results are in `phase3/`.
The unused checkpoint is `models/archive/food101_efficientnet_b0.retrain_2026-12-13.pt`.

**More photos of the three weak dishes (14 December).** 856 new web photos of kuy teav, bok lhong and borbor were
collected; 189 survived the automatic check and a check by eye (`khmer_split/harvest_2026-12-14.csv`; the eye check
removed 215 the automatic one had passed, including drawings). 20 per dish are held out in `khmer_split/fresh_test.txt`,
the rest train. Pass the report to the split, or the new photos drop out of training:

```bash
./venv/bin/python scripts/photos/split_khfood.py --extra results/food_classification/khmer_split/harvest_2026-12-14.csv
```

**This retrained model is now the live one** (`models/food101_efficientnet_b0.pt`; the one before it is
`models/archive/food101_efficientnet_b0.live_2026-12-13.pt`). On the 60 held-out photos it got 52 right and the one before 43 (kuy
teav 17 vs 12, bok lhong 17 vs 13, borbor 18 vs 18). On the old test set the two are level (80.3% vs 80.8% Khmer
top-1; 84.8% vs 84.3% on correct labels). It calls other dishes by these three names a little more often
(22 wrong guesses vs 11 in 25,657 photos, several of them pho as kuy teav). The held-out photos come from the same web
searches as the new training photos, which favours the new model. Results are in `phase4/`.

**K-fold cross-validation and K-Means label check (16 December).** Two checks that need no retrain, on CLIP vectors
(CLIP never trained on these photos; the live model did, so its own features cannot be cross-validated):

```bash
./venv/bin/python scripts/photos/clip_features.py   # once, ~10 min: 3,629 Khmer + 12,625 Food-101 photos
./venv/bin/python scripts/photos/kfold_khmer.py     # ~30 s -> results/food_classification/kfold/
./venv/bin/python scripts/photos/cluster_khmer.py   # ~5 s  -> results/food_classification/clusters/
```

*5-fold cross-validation* (logistic regression; Food-101 photos are in every fold's training and scoring; near-copies
stay in one fold; C picked inside each fold's training photos). Khmer macro F1 is 0.80 ± 0.02 over the folds, against
0.84 on the single test split. The single split is more than 0.15 off for 6 dishes: it makes kuy teav, bok lhong and
borbor look much worse (they have 5 or 6 correctly labelled test photos each) and samlor machu, samlor proher and bai
sach chrouk look better. 7 of bai sach chrouk's 12 test photos are drawings (`test_label_errors.txt`), so its drop in
the 14 December model rests on 5 photos. Over all folds the weakest dishes are nhoam svay, samlor proher, chha kdao and
the three samlor (often taken for each other), and the commonest mistake is lok lak taken for bai sach chrouk.

*K-Means per dish* (k by silhouette; a photo is suspicious when it is far from its own cluster's centre or closer to
another dish's centre). It was tested on the 218 photos already known to be wrong: ROC AUC 0.69, and 22 of the 50
most suspicious photos are known-wrong ones (3 would be expected by chance). The 77 drawings among them are missed
(AUC 0.82 without them): a dish's drawings form a cluster of their own, so none looks unusual inside it. Such
clusters are listed instead (`cluster_review.csv`, `cluster_sheet.jpg`): in bai sach chrouk almost all 14 unchecked
photos of the drawing cluster are drawings too. `suspects.csv` and `suspects_sheet.jpg` list the 80 most suspicious
single photos not yet checked. Both are for an eye check; add the wrong ones to `khmer_split/excluded.txt`.
Silhouettes are low (0.14 to 0.42): a dish's photos do not form clearly separate groups.

## 🚀 CLI Commands

### 1. Run all scrapers nationwide & update the dataset
```bash
./venv/bin/python scripts/collect/run_all.py --all --update-main-dataset
```

### 2. Run specific scrapers
```bash
# Scrape Foodpanda nationwide (3500+ venues across Cambodia)
./venv/bin/python scripts/collect/foodpanda_sitemap_scraper.py --limit 3500

# Scrape WOWNOW Telegram Deals (multi-page with prices & photos)
./venv/bin/python scripts/collect/telegram_wownow_scraper.py --pages 10 --limit 200

# Scrape Yellow Pages across major cities
./venv/bin/python scripts/collect/yellowpages_scraper.py --pages 2
```

### 3. Re-run Normalization, Price Calibration & Conversational Enrichment
```bash
./venv/bin/python scripts/clean/normalize_and_merge.py
```

## 🧹 Facts-only menus (13 Nov 2026)

`menu` and `price_usd` hold only what a source says. `scripts/clean/remove_template_menus.py` removed 3,129 menus that
`enrich_all_menus.py` / `enrich_street_food_menus.py` had given to places by pattern (the same Num Pang menu on 664
unrelated cafes); those two scripts are now disabled. The column `menu_source` says where a menu comes from:
`foodpanda` (the place's own page), `chain:<brand>` (the chain's own menu on its branches) or empty (no menu).
What was removed is kept in `data/raw/removed_template_menus.csv`; the file before the cleanup is
`data/raw/backups/restaurants_backup_before_template_removal.csv`. Overture phones and street addresses are fetched into
`data/scraped/overture_contacts.csv` (`overture_contacts.py`) but not added to the dataset until the team decides
(`apply_overture_contacts.py --with-phones`): the proposal says no personal phone numbers or home addresses of
private sellers.

## 📍 Phnom Penh only (15 Nov 2026)

Foodpanda's sitemap lists every city, and the sitemap scraper labelled a place "Phnom Penh" unless a khan was in its slug.
Of 565 places whose Foodpanda page gives the city, 89 (16%) were in Sihanoukville, Poipet, Kampong Speu and other cities.
`scripts/clean/remove_non_phnom_penh.py` moved 281 places out (89 by the page's city, 192 by a city at the end of the name:
17 hits, 0 wrong on the known places); they are in `data/raw/non_phnom_penh_places.csv`. About a fifth of the wrong
places can be told apart this way, so an estimated 140 are still in the data until the Foodpanda detail run (blocked by
Foodpanda's rate limit at 675 of 2,705 pages) can finish. Places that have only a Foodpanda slug have no address and no
coordinates (1,994 places), and are not geocoded from their name: a guessed position would give wrong "near me" distances.


## 📷 Khmer dish photos for the photo model (16 Nov 2026)

The photo classifier is weakest where it has the fewest photos (kuy teav 22 training photos, borbor 25, amok 38, against 750
per Food-101 dish). Scripts add photos and record where each one came from (source, page URL, and the licence when the source states one):

| Script | What it does |
|---|---|
| `harvest_khmer_open_images.py` | Wikimedia Commons (files in the Cambodian-food categories, labelled by the category name, plus a text search) and Openverse (Creative-Commons photos, anonymous limit 200 requests/day, remembered in `data/khfood/openverse_budget.json`). A photo is kept only when its own title/tags name the dish, it is a real photo (>= 256 px) and it is not a near-duplicate of any photo we have. Every file is listed in `data/khfood/harvest_sources.csv` (dish, source, title, creator, licence, page URL). `--new` does the other Khmer dishes of `data/recipes_khmer.csv`. `--sources bing` adds Bing image search for much more volume: **its photos have no known licence** (marked "unknown (web image search)" with the page URL), and Bing's terms do not allow automated scraping, so this is for training our own course model only. |
| `verify_harvested_images.py` | Looks at the picture, because text alone is not enough ("amok" also names a film and a dance show; a New York restaurant called Num Pang tags its selfies). CLIP zero-shot: a photo is rejected when it looks like a person / building / sign (distractors), when its dish is not among the 20 closest of 68 dishes, or when its CLIP vector is >= 0.93 cosine like a photo we already have (crops of the same bowl; a copy of a test photo in the training set would flatter the test score). `--calibrate` shows what the thresholds cost on the trusted photos (92% kept). `--apply` moves rejects to `data/khfood/rejected/`. |

Order: `harvest_khmer_open_images.py` -> `verify_harvested_images.py` (look at the dry-run, then `--apply`; Bing files get a stricter test) -> `merge_harvested_into_khfood.py` (copies the kept photos of the 26 model classes into `combined/` and writes `meta/train_plus.txt`; the test split is untouched so scores stay comparable) -> `train_khmer_finetune.py --khmer-train train_plus.txt` (keep the Food-101 replay about 4:1 against the Khmer photos, see the results in the notes). Result: a weight average of three retrains (`soup3`) is the live model: Khmer 82.2%, Food-101 85.8%, amok 7 -> 10 of 12 test photos. The photos stay out of git
(`data/khfood/` is ignored); the credits are in `docs/guides/khmer-photo-credits.csv`. Many are CC BY-NC / ND and the Bing ones have no licence: fine for training a
course model, never for publishing the photos. About a quarter of the Bing photos are still wrong (video thumbnails, another dish). Wikimedia throttles generic clients hard: the script paces itself and skips a
file when the host asks for a long pause, so run it again later to pick those up. Measured limits: for a dish with a rare name
(cha kney, chha kdao, sach ko ang) open archives hold almost nothing; only a handful of Khmer dishes have 20+ open photos.

**Adding more dishes as classes (17 Nov 2026).** `add_harvested_dishes.py` turns harvested dishes with 45+ photos into classes (7 of the 34: Kampot pepper crab, fried spider, green mango salad, num ansorm chek, num kom, pumpkin custard, teuk kroeung; cha houy teuk and num plae ai were left out because about half of their photos were another dessert). Test photos of the new dishes were checked by eye (a third of the candidates were wrong and were dropped); training photos must also pass a stricter CLIP rank (top 3), and the two noisiest dishes were also checked by eye. It writes `train_plus2.txt`, `test_plus.txt` (the old 337 test photos + the new ones) and `models/food101_classes_plus.json`; train with `train_khmer_finetune.py --classes models/food101_classes_plus.json --khmer-train train_plus2 --khmer-test test_plus --per-class 100 --epochs 8`. Result vs the live model on the same photos: the 7 new dishes 78% (live: 0%), old Khmer 82.2 -> 81.3%, Food-101 85.8 -> 85.6%. Weight-averaging with the live model gave back 0.3 points on the old dishes but lost 12 points on the new ones, so it was not used. Weak: green mango salad 3/12, num kom 5/9.
