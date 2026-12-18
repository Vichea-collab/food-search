"""Search engine: cleaning, BM25 + fuzzy, embeddings + ChromaDB, hybrid ranking, filters."""
import contextvars
import json
import logging
import math
import os
import re
import time
import unicodedata
from datetime import datetime
from functools import lru_cache

import chromadb
import numpy as np
import pandas as pd
import requests
import torch
from chromadb.config import Settings
from rank_bm25 import BM25Okapi
from rapidfuzz import fuzz, process

from .config import (
    CHEAP_MAX_USD, CHROMA_DIR, DATA_DIR, DISTANCE_WEIGHT, EMBED_CANDIDATES, EMBED_MODEL,
    FUSION_AS_CANDIDATES, FUSION_MAIN_WEIGHT, FUZZY_MIN, HOME_CITY_BONUS, HYBRID_WEIGHT,
    KHR_PER_USD, LATE_HOUR, MIN_EMBED_SIM, NEAR_POOL, RATING_BOOST, RERANK_MODEL,
    RERANK_TOP, RRF_K, TOP_K, TYPO_CUTOFF, TZ,
)

log = logging.getLogger("food_search")

# Filled by init(): the cleaned table, indexes and models
df = bm25 = BM25_VOCAB = FOOD_VOCAB = embedder = text_col = None
inv_index = tfidf_idf = tfidf_doc_norms = None


def pick_device() -> str:
    """Prefer an NVIDIA GPU, then Apple Silicon (MPS), then CPU."""
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


DEVICE = pick_device()


KHMER_RE = re.compile(r"[ក-៿᧠-᧿]+")   # Khmer Unicode blocks
WORD_RE = re.compile(r"[a-z0-9]+")
ZERO_WIDTH_RE = re.compile("[\u200b\u2060\ufeff]")      # invisible characters common in Khmer text


def normalize_text(s) -> str:
    """NFC-normalize (important for Khmer), collapse spaces, strip, lowercase."""
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return ""
    s = ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFC", str(s)))
    return re.sub(r"\s+", " ", s).strip().lower()


KHMER_SYLLABLE_RE = re.compile(r"[\u17a3-\u17b3\u17b6-\u17c5]")   # vowels: ~ one per syllable (បាយ សាច់ ជ្រូក = 3)
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’]*")


# The language a user chose for answers (Telegram /language), set by the bot for the time of one message; None = the
# language of the message itself. A context variable, so each user's messages (and the threads they start) see their own.
ANSWER_LANG: contextvars.ContextVar = contextvars.ContextVar("answer_lang", default=None)


def detect_lang(text) -> str:
    """The language to answer in: the language the user chose (ANSWER_LANG), else the main language of the text. 'kh' when it has at least as many Khmer vowels
    (about one per syllable) as English words, so "កាហ្វេ near CADT" and "pizza នៅទួលគោក" are Khmer, "where can I eat នំបញ្ចុក in Siem Reap"
    is English. Names (Siem Reap, CADT, Aeon Mall: capitalised words other than the first word and "I") are not
    counted as English: they are the same in a Khmer sentence."""
    chosen = ANSWER_LANG.get()
    if chosen:
        return chosen
    text = str(text)
    if not KHMER_RE.search(text):
        return "en"
    words = LATIN_WORD_RE.findall(text)
    english = [w for i, w in enumerate(words)
               if w == "I" or not w[0].isupper() or (i == 0 and text.lstrip().startswith(w) and not w.isupper())]
    return "kh" if len(KHMER_SYLLABLE_RE.findall(text)) >= len(english) else "en"


def khr_to_usd(amount_khr, rate=None) -> float:
    """Convert Cambodian riel to US dollars."""
    return round(float(amount_khr) / (rate or KHR_PER_USD), 2)


def parse_price(value) -> float:
    """'$2', '2.5', '8000 KHR', '8000៛' -> price in USD. Unknown -> NaN."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return float("nan")
    s = normalize_text(value).replace(",", "")
    num = re.search(r"\d+(?:\.\d+)?", s)
    if not num:
        return float("nan")
    amount = float(num.group())
    if any(unit in s for unit in ("khr", "riel", "៛", "រៀល")):
        return khr_to_usd(amount)
    return amount


ALL_COLUMNS = ["id", "name", "dish_en", "dish_kh", "description", "tags", "price_usd",
               "area", "lat", "lng", "rating", "open_hour", "close_hour", "source",
               "source_url", "date", "phone_public"]
TEXT_COLS = ["name", "dish_en", "dish_kh", "description", "tags", "area",
             "source", "source_url", "date", "phone_public"]

# 14 Phnom Penh khans, Khmer names, and popular aliases / communes
KHAN_DETAILS = {
    "Boeng Keng Kang": {"kh": "បឹងកេងកង", "aliases": ["bkk", "bkk1", "bkk2", "bkk3", "បកក", "បឹងកេងកង១", "បឹងកេងកង២", "បឹងកេងកង៣", "boeung keng kang", "boeng keng kang"]},
    "Chamkar Mon": {"kh": "ចំការមន", "aliases": ["chamkarmon", "chamkar morn", "ttp", "ttp1", "ttp2", "ទួលទំពូង", "toul tom poung", "tuol tom poung", "russian market", "ផ្សារទួលទំពូង", "បឹងត្របែក", "boeung trabek", "phsar doeum thkov", "ផ្សារដើមថ្កូវ"]},
    "Toul Kork": {"kh": "ទួលគោក", "aliases": ["tk", "tuol kouk", "toul kouk", "toul kork", "ទឹកល្អក់", "teuk laak", "បឹងកក់", "boeng kak"]},
    "Daun Penh": {"kh": "ដូនពេញ", "aliases": ["dp", "doun penh", "daun penh", "ផ្សារថ្មី", "phsar thmey", "central market", "riverside", "មាត់ទន្លេ", "វត្តភ្នំ", "wat phnom", "old market", "ផ្សារចាស់", "kandal market", "phsar kandal", "ផ្សារកណ្ដាល"]},
    "Sen Sok": {"kh": "សែនសុខ", "aliases": ["aeon 2", "aeon sen sok", "aeon2", "ភ្នំពេញថ្មី", "phnom penh thmey", "ទឹកថ្លា", "teuk thla", "sen sok"]},
    "Prampir Makara": {"kh": "ប្រាំពីរមករា", "aliases": ["7 makara", "7makara", "៧មករា", "៧ មករា", "7មករា", "អូរឫស្សី", "orussey", "mittapheap", "olympic", "ផ្សារអូឡាំពិក", "prampir makara"]},
    "Chroy Changvar": {"kh": "ជ្រោយចង្វារ", "aliases": ["chroy changva", "ជ្រោយចង្វា", "chroy changvar"]},
    "Chbar Ampov": {"kh": "ច្បារអំពៅ", "aliases": ["chbar ampov 1", "chbar ampov 2", "ច្បារអំពៅ១", "ច្បារអំពៅ២", "niroth", "prek pra", "ព្រែកប្រា", "chbar ampov"]},
    "Mean Chey": {"kh": "មានជ័យ", "aliases": ["meanchey", "stung meanchey", "ស្ទឹងមានជ័យ", "boeng tumpun", "បឹងទំពុន", "mean chey"]},
    "Russey Keo": {"kh": "ឫស្សីកែវ", "aliases": ["russei keo", "ឬស្សីកែវ", "toul sangke", "ទួលសង្កែ", "kilomet 6", "គីឡូម៉ែត្រ៦", "russey keo"]},
    "Pou Senchey": {"kh": "ពោធិ៍សែនជ័យ", "aliases": ["por senchey", "ពោធិសែនជ័យ", "choam chao", "ចោមចៅ", "kakab", "កាកាប", "pou senchey"]},
    "Dangkao": {"kh": "ដង្កោ", "aliases": ["dangkor", "dangkao"]},
    "Prek Pnov": {"kh": "ព្រែកព្នៅ", "aliases": ["prek pnou", "prek pnov"]},
    "Kamboul": {"kh": "កំបូល", "aliases": ["kombol", "kamboul"]},
}

AREA_MAP = {}
KHAN_KH = {}
for khan, info in KHAN_DETAILS.items():
    AREA_MAP[khan.lower()] = khan
    AREA_MAP[info["kh"]] = khan
    KHAN_KH[khan] = info["kh"]
    for a in info["aliases"]:
        AREA_MAP[a.lower()] = khan

# Phnom Penh and the 24 provinces: Khmer names and common spellings (towns people say instead of the province)
PROVINCE_DETAILS = {
    "Phnom Penh": {"kh": "ភ្នំពេញ", "aliases": ["phnompenh", "phnom phen", "pnh", "ក្រុងភ្នំពេញ"]},
    "Siem Reap": {"kh": "សៀមរាប", "aliases": ["siemreap", "siem reab"]},
    "Battambang": {"kh": "បាត់ដំបង", "aliases": ["battambong", "batdambang"]},
    "Preah Sihanouk": {"kh": "ព្រះសីហនុ", "aliases": ["sihanoukville", "sihanouk ville", "sihanouk", "kampong som", "kompong som",
                                                  "កំពង់សោម", "ក្រុងព្រះសីហនុ", "otres", "otres beach", "ochheuteal"]},
    "Kampot": {"kh": "កំពត", "aliases": ["kompot"]},
    "Kep": {"kh": "កែប", "aliases": ["kep city", "krong kep"]},
    "Kandal": {"kh": "កណ្ដាល", "aliases": ["កណ្តាល", "ta khmau", "takhmao", "takhmau", "តាខ្មៅ"]},
    "Kampong Cham": {"kh": "កំពង់ចាម", "aliases": ["kompong cham", "kampongcham"]},
    "Kampong Chhnang": {"kh": "កំពង់ឆ្នាំង", "aliases": ["kompong chhnang"]},
    "Kampong Speu": {"kh": "កំពង់ស្ពឺ", "aliases": ["kompong speu", "chbar mon", "ច្បារមន"]},
    "Kampong Thom": {"kh": "កំពង់ធំ", "aliases": ["kompong thom", "stung sen"]},
    "Svay Rieng": {"kh": "ស្វាយរៀង", "aliases": ["bavet", "បាវិត"]},
    "Prey Veng": {"kh": "ព្រៃវែង", "aliases": []},
    "Takeo": {"kh": "តាកែវ", "aliases": ["takev", "doun kaev"]},
    "Koh Kong": {"kh": "កោះកុង", "aliases": ["kohkong"]},
    "Pursat": {"kh": "ពោធិ៍សាត់", "aliases": ["ពោធិសាត់", "posat", "pouthisat"]},
    "Kratie": {"kh": "ក្រចេះ", "aliases": ["kracheh"]},
    "Stung Treng": {"kh": "ស្ទឹងត្រែង", "aliases": ["steung treng"]},
    "Ratanakiri": {"kh": "រតនគិរី", "aliases": ["ratanakkiri", "rattanakiri", "banlung", "បានលុង"]},
    "Mondulkiri": {"kh": "មណ្ឌលគិរី", "aliases": ["mondolkiri", "sen monorom", "senmonorom", "សែនមនោរម្យ"]},
    "Preah Vihear": {"kh": "ព្រះវិហារ", "aliases": ["tbeng meanchey"]},
    "Oddar Meanchey": {"kh": "ឧត្ដរមានជ័យ", "aliases": ["ឧត្តរមានជ័យ", "oddar mean chey", "otdar meanchey", "samraong"]},
    "Banteay Meanchey": {"kh": "បន្ទាយមានជ័យ", "aliases": ["banteay mean chey", "poipet", "ប៉ោយប៉ែត", "sisophon", "serei saophoan"]},
    "Pailin": {"kh": "ប៉ៃលិន", "aliases": []},
    "Tbong Khmum": {"kh": "ត្បូងឃ្មុំ", "aliases": ["tboung khmum"]},
}
HOME_CITY = "Phnom Penh"                     # where the search looks first when the question names no place

CITY_MAP = {}
CITY_KH = {}
for city, info in PROVINCE_DETAILS.items():
    CITY_MAP[city.lower()] = city
    CITY_MAP[info["kh"]] = city
    CITY_KH[city] = info["kh"]
    for a in info["aliases"]:
        CITY_MAP[a.lower()] = city
PLACE_NAMES_KH = {**KHAN_KH, **CITY_KH}      # area or city -> Khmer name, for replies in Khmer

# every place name the parser knows, longest first, so "Banteay Meanchey" wins over the khan "Mean Chey"
PLACE_ALIASES = sorted([(a, "area", v) for a, v in AREA_MAP.items()] + [(a, "city", v) for a, v in CITY_MAP.items()],
                       key=lambda x: len(x[0]), reverse=True)


def canonical_place(value) -> tuple:
    """A place written in the data -> (area, city): 'Boeung Keng Kang' -> ('Boeng Keng Kang', 'Phnom Penh'),
    'Sihanoukville' -> ('Preah Sihanouk', 'Preah Sihanouk'). Unknown names are kept as written, with no city."""
    key = normalize_text(value)
    if key in AREA_MAP:
        return AREA_MAP[key], HOME_CITY
    if key in CITY_MAP:
        return CITY_MAP[key], CITY_MAP[key]
    return str(value or ""), ""

# Bilingual dish categories and synonyms (Khmer <-> English)
FOOD_CONCEPTS = [
    {"en_canonical": "noodles", "kh_canonical": "គុយទាវ / មី",
     "en": ["noodle", "noodles", "kuy teav", "kuyteav", "kuy tiew", "koy teav", "ramen", "udon", "pho", "wonton"],
     "kh": ["គុយទាវ", "មី", "មីគាវ", "រ៉ាមេន", "អ៊ូដុង", "គុយទាវទូក"]},
    {"en_canonical": "nom banh chok (khmer noodles)", "kh_canonical": "នំបញ្ចុក",
     "en": ["nom banh chok", "numbanchok", "khmer noodle", "curry noodle"],
     "kh": ["នំបញ្ចុក"]},
    {"en_canonical": "fried rice", "kh_canonical": "បាយឆា",
     "en": ["fried rice", "friedrice"],
     "kh": ["បាយឆា"]},
    {"en_canonical": "chicken rice", "kh_canonical": "បាយមាន់",
     "en": ["chicken rice", "hainanese"],
     "kh": ["បាយមាន់"]},
    {"en_canonical": "pork rice", "kh_canonical": "បាយសាច់ជ្រូក",
     "en": ["pork rice", "broken rice", "bai sach chrouk", "com tam"],
     "kh": ["បាយសាច់ជ្រូក"]},
    {"en_canonical": "rice", "kh_canonical": "បាយ",
     "en": ["rice"],
     "kh": ["បាយ"]},
    {"en_canonical": "lok lak", "kh_canonical": "ឡុកឡាក់",
     "en": ["lok lak", "beef lok lak"],
     "kh": ["ឡុកឡាក់", "បាយឡុកឡាក់"]},
    {"en_canonical": "amok", "kh_canonical": "អាម៉ុក",
     "en": ["amok", "fish amok"],
     "kh": ["អាម៉ុក", "អាមុក"]},
    {"en_canonical": "curry", "kh_canonical": "ការី",
     "en": ["curry", "red curry"],
     "kh": ["ការី", "សម្លការី"]},
    {"en_canonical": "coffee", "kh_canonical": "កាហ្វេ",
     "en": ["coffee", "cafe", "espresso", "latte", "cappuccino"],
     "kh": ["កាហ្វេ"]},
    {"en_canonical": "tea / boba", "kh_canonical": "តែ / តែគុជ",
     "en": ["tea", "milk tea", "bubble tea", "boba", "green tea", "matcha"],
     "kh": ["តែ", "តែគុជ", "តែបៃតង"]},
    {"en_canonical": "pizza", "kh_canonical": "ភីហ្សា",
     "en": ["pizza", "pizzeria"],
     "kh": ["ភីហ្សា"]},
    {"en_canonical": "burger", "kh_canonical": "ប៊ឺហ្គឺ",
     "en": ["burger", "hamburger"],
     "kh": ["ប៊ឺហ្គឺ", "បឺហ្គឺ"]},
    {"en_canonical": "bbq / grilled meat", "kh_canonical": "សាច់អាំង",
     "en": ["bbq", "barbecue", "grill", "grilled", "roast"],
     "kh": ["សាច់អាំង", "សាច់គោអាំង", "សាច់ជ្រូកអាំង"]},
    {"en_canonical": "seafood", "kh_canonical": "គ្រឿងសមុទ្រ",
     "en": ["seafood", "crab", "shrimp", "prawn", "squid", "fish"],
     "kh": ["គ្រឿងសមុទ្រ", "ក្តាម", "បង្គា", "មឹក", "ត្រី"]},
    {"en_canonical": "sushi / japanese", "kh_canonical": "ស៊ូស៊ី / ម្ហូបជប៉ុន",
     "en": ["sushi", "sashimi", "japanese"],
     "kh": ["ស៊ូស៊ី", "សាស៊ីមី", "ម្ហូបជប៉ុន"]},
    {"en_canonical": "soup / hotpot", "kh_canonical": "ស៊ុប / ហតផត",
     "en": ["soup", "hotpot", "shabu", "steamboat"],
     "kh": ["ស៊ុប", "ហតផត", "ស៊ុបគោ", "ស៊ុបឆ្នាំងភ្លើង"]},
    {"en_canonical": "dim sum", "kh_canonical": "ឌីមសាំ",
     "en": ["dim sum", "dimsum", "dumpling", "bao"],
     "kh": ["ឌីមសាំ"]},
    {"en_canonical": "bakery / bread", "kh_canonical": "នំប៉័ង / បង្អែម",
     "en": ["bakery", "bread", "baguette", "pastry", "sandwich", "num pang"],
     "kh": ["នំប៉័ង", "ប័ុង"]},
    {"en_canonical": "dessert / ice cream", "kh_canonical": "បង្អែម / ការ៉េម",
     "en": ["dessert", "ice cream", "sweet", "cake"],
     "kh": ["បង្អែម", "ការ៉េម", "នំខេក"]},
    {"en_canonical": "vegetarian", "kh_canonical": "ម្ហូបបួស",
     "en": ["vegetarian", "vegan"],
     "kh": ["ម្ហូបបួស", "បួស"]},
    {"en_canonical": "khmer food", "kh_canonical": "ម្ហូបខ្មែរ",
     "en": ["khmer food", "cambodian food", "khmer", "cambodian"],
     "kh": ["ម្ហូបខ្មែរ"]},
    {"en_canonical": "thai food", "kh_canonical": "ម្ហូបថៃ",
     "en": ["thai food", "thai"],
     "kh": ["ម្ហូបថៃ"]},
    {"en_canonical": "chinese food", "kh_canonical": "ម្ហូបចិន",
     "en": ["chinese food", "chinese"],
     "kh": ["ម្ហូបចិន"]},
    {"en_canonical": "korean food", "kh_canonical": "ម្ហូបកូរ៉េ",
     "en": ["korean food", "korean"],
     "kh": ["ម្ហូបកូរ៉េ"]},
    {"en_canonical": "vietnamese food", "kh_canonical": "ម្ហូបវៀតណាម",
     "en": ["vietnamese food", "vietnamese", "pho"],
     "kh": ["ម្ហូបវៀតណាម"]},
    {"en_canonical": "indian food", "kh_canonical": "ម្ហូបឥណ្ឌា",
     "en": ["indian food", "indian"],
     "kh": ["ម្ហូបឥណ្ឌា"]},
    {"en_canonical": "french food", "kh_canonical": "ម្ហូបបារាំង",
     "en": ["french food", "french"],
     "kh": ["ម្ហូបបារាំង"]},
    {"en_canonical": "italian food", "kh_canonical": "ម្ហូបអ៊ីតាលី",
     "en": ["italian food", "italian", "pasta"],
     "kh": ["ម្ហូបអ៊ីតាលី"]},
    {"en_canonical": "mexican food / tacos", "kh_canonical": "ម្ហូបម៉ិកស៊ិក",
     "en": ["mexican food", "mexican", "tacos", "taco", "burrito"],
     "kh": ["ម្ហូបម៉ិកស៊ិក", "តាកូ"]},
    {"en_canonical": "fast food", "kh_canonical": "អាហាររហ័ស",
     "en": ["fast food"],
     "kh": ["អាហាររហ័ស"]},
    {"en_canonical": "breakfast", "kh_canonical": "អាហារពេលព្រឹក",
     "en": ["breakfast", "brunch"],
     "kh": ["អាហារពេលព្រឹក"]},
    {"en_canonical": "halal food", "kh_canonical": "អាហារហាឡាល់",
     "en": ["halal food", "halal", "shawarma", "kebab", "middle eastern"],
     "kh": ["អាហារហាឡាល់", "ហាឡាល់", "កេបាប់", "សាវ៉ាម៉ា"]},
    {"en_canonical": "buffet", "kh_canonical": "អាហារប៊ូហ្វេ",
     "en": ["buffet", "all you can eat"],
     "kh": ["អាហារប៊ូហ្វេ", "ប៊ូហ្វេ"]},
    {"en_canonical": "steak", "kh_canonical": "ស្តេក",
     "en": ["steak", "steakhouse", "beef steak", "ribeye"],
     "kh": ["ស្តេក", "សាច់គោស្តេក"]},
    {"en_canonical": "salad / poke", "kh_canonical": "សាឡាដ / អាហារសុខភាព",
     "en": ["salad", "poke", "healthy food", "clean food"],
     "kh": ["សាឡាដ", "អាហារសុខភាព"]},
]

KHMER_VOCAB = set()
for _c in FOOD_CONCEPTS:
    KHMER_VOCAB.update(_c["kh"])
for _k, _info in {**KHAN_DETAILS, **PROVINCE_DETAILS}.items():
    KHMER_VOCAB.add(_info["kh"])
    for _a in _info["aliases"]:
        if KHMER_RE.search(_a):
            KHMER_VOCAB.add(_a)


def menu_entries(menu) -> list:
    if not isinstance(menu, str) or not menu.lstrip().startswith("["):
        return []
    try:
        items = json.loads(menu)
    except ValueError:
        return []
    return [it for it in items if isinstance(it, dict)] if isinstance(items, list) else []


def menu_names_list(menu) -> list:
    """The dish names on a place's menu (English and Khmer), once each. Prices, categories and descriptions are left
    out ("served with rice" would match every rice question)."""
    names = [str(it.get(f) or "").strip() for it in menu_entries(menu) for f in ("name_en", "name_kh", "name")]
    return list(dict.fromkeys(n for n in names if n))


def menu_names(menu) -> str:
    """What the place serves, for the search text."""
    return " ".join(menu_names_list(menu))


def khmer_has(key: str, text: str) -> bool:
    """key in text, but not as a subscript letter: "មី" (noodle) is inside "ថ្មី" (new), after the coeng sign ្, where it is
    not a word of its own. It had added kuy teav words to ~540 unrelated places (a cafe called "... ថ្មី")."""
    i = text.find(key)
    while i >= 0:
        if i == 0 or text[i - 1] != "\u17d2":
            return True
        i = text.find(key, i + 1)
    return False


def clean_df(raw: pd.DataFrame) -> pd.DataFrame:
    raw = raw.copy()
    missing = set(ALL_COLUMNS) - set(raw.columns)
    if missing:
        raise ValueError(f"restaurants.csv is missing columns: {sorted(missing)}")
    d = raw[ALL_COLUMNS].copy()
    d["id"] = d["id"].fillna("").astype(str).str.strip()
    d = d[~d["id"].isin(["", "id"])]                           # "id" = header row pasted again by a sheet import
    d = d.drop_duplicates("id", keep="first")                    # ids must be unique for ChromaDB
    # Foodpanda "Pandasend" pages (-pandasend in the link) are its parcel-courier service: shops and people who
    # send parcels (a nail salon, a clothes store, a home baker), with no menu to order from. Not places to eat at.
    # Left in the CSV (a scraper run puts them back); never searched or shown (QA B12: "pizza near CADT" ranked one first).
    d = d[~d["source_url"].fillna("").astype(str).str.contains("pandasend", case=False, regex=False)]
    # the seller's Facebook page / website (optional column): only real http(s) links are kept
    page = raw["page_url"] if "page_url" in raw.columns else pd.Series("", index=raw.index)
    d["page_url"] = page.reindex(d.index).fillna("").astype(str).str.strip()
    d.loc[~d["page_url"].str.match(r"^https?://\S+$"), "page_url"] = ""
    # restaurant menu items (optional column)
    menu_col = raw["menu"] if "menu" in raw.columns else pd.Series("", index=raw.index)
    d["menu"] = menu_col.reindex(d.index).fillna("").astype(str).str.strip()
    # delivery platforms the place is listed on (optional column): JSON [{"platform": "Grab", "url": ...}]
    deliv_col = raw["delivery"] if "delivery" in raw.columns else pd.Series("", index=raw.index)
    d["delivery"] = deliv_col.reindex(d.index).fillna("").astype(str).str.strip()
    # text: NFC + single spaces + strip; empty string instead of NaN
    for c in TEXT_COLS:
        d[c] = d[c].fillna("").astype(str).map(
            lambda s: re.sub(r"\s+", " ", ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFC", s))).strip())
    # lowercase the fields we search on (names and areas keep their case for display)
    for c in ["dish_en", "description", "tags"]:
        d[c] = d[c].str.lower()
    # one spelling per place ("Boeung Keng Kang" -> "Boeng Keng Kang") and the city/province it is in
    places = d["area"].map(canonical_place)
    d["area"], d["city"] = places.str[0], places.str[1]
    d["area_key"], d["city_key"] = d["area"].str.lower(), d["city"].str.lower()
    # numbers: prices may be written in riel; unknown values stay NaN (never guessed)
    d["price_usd"] = d["price_usd"].map(parse_price)
    for c in ["lat", "lng", "rating", "open_hour", "close_hour"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")

    # Bilingual enrichment: auto-fill missing dish categories and enrich doc_text with area and food concepts
    doc_texts = []
    for idx, r in d.iterrows():
        name_val = r["name"]
        dish_en_val = r["dish_en"]
        dish_kh_val = r["dish_kh"]
        desc_val = r["description"]
        tags_val = r["tags"].replace(";", " ")
        area_val = r["area"]

        combined = f"{name_val} {dish_en_val} {dish_kh_val} {desc_val} {tags_val}".lower()
        additions = []

        if area_val in KHAN_DETAILS:
            kd = KHAN_DETAILS[area_val]
            additions.append(f"{area_val} {kd['kh']} {' '.join(kd['aliases'])}")
        if r["city"] in PROVINCE_DETAILS:
            cd = PROVINCE_DETAILS[r["city"]]
            additions.append(f"{r['city']} {cd['kh']} {' '.join(cd['aliases'])}")

        for c in FOOD_CONCEPTS:
            matched = False
            for k in c["kh"]:
                if khmer_has(k, combined):
                    matched = True
                    break
            if not matched:
                for e in c["en"]:
                    if f" {e} " in f" {combined} " or combined.startswith(f"{e} ") or combined.endswith(f" {e}"):
                        matched = True
                        break
            if matched:
                additions.extend(c["kh"])
                additions.extend(c["en"])
                if not dish_kh_val:
                    d.at[idx, "dish_kh"] = c["kh_canonical"]
                    dish_kh_val = c["kh_canonical"]
                if not dish_en_val:
                    d.at[idx, "dish_en"] = c["en_canonical"]
                    dish_en_val = c["en_canonical"]

        extra = " ".join(dict.fromkeys(additions))
        # the menu's dish names come last: the embedding model reads only the start of a text, so the place's own
        # category stays what it is about; BM25 reads all of it ("Fish Amok" on a menu finds the place for "amok")
        full_doc = f"{name_val} {dish_en_val} {dish_kh_val} {desc_val} {tags_val} {area_val} {extra} {menu_names(r['menu'])}"
        full_doc = re.sub(r"https?://\S+", " ", full_doc)   # link codes ("…/restaurant/zqwv/…") are not words to search
        doc_texts.append(normalize_text(full_doc))

    d["doc_text"] = doc_texts
    # each menu dish name squeezed ("Steamed Fish Amok" -> "steamedfishamok"), "|" between dishes: hybrid_search
    # checks whether the menu has the dish asked for (the same test as the "matched" dishes shown on a card)
    d["menu_key"] = d["menu"].map(lambda m: "|".join(_compact(n) for n in menu_names_list(m)))
    # the whole searchable text squeezed the same way: whether a place names the dish asked for anywhere
    d["doc_key"] = d["doc_text"].map(_compact)
    return d


EN_STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "does",
    "for", "from", "had", "has", "have", "how", "i", "if", "in", "into", "is",
    "it", "its", "me", "my", "no", "not", "of", "on", "or", "our", "such",
    "that", "the", "their", "then", "there", "these", "they", "this", "to",
    "was", "we", "were", "what", "where", "which", "who", "will", "with",
    "you", "your",
})
KH_STOP_WORDS = frozenset({
    "និង", "ឬ", "នៃ", "នៅ", "ក្នុង", "ពី", "ទៅ", "មក", "ជា", "ដែល",
    "នេះ", "នោះ", "គឺ", "មាន", "មិន", "បាន", "សម្រាប់", "ដោយ", "លើ", "ក្រោម",
    "ខ្ញុំ", "ឯង",
})
STOP_WORDS = EN_STOP_WORDS | KH_STOP_WORDS


def tokenize(text, remove_stopwords: bool = False) -> list:
    """English words (with light plural stemming) + Khmer tokens (domain vocabulary words + runs + 2/3-grams)."""
    text = normalize_text(text)
    tokens = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
              for w in WORD_RE.findall(text)]
    for word in KHMER_VOCAB:
        if word in text:
            tokens.append(word)
    for run in KHMER_RE.findall(text):          # Khmer is written without spaces
        if len(run) <= 15:
            tokens.append(run)
        if len(run) < 2:
            tokens.append(run)
        for n in (2, 3):
            tokens += [run[i:i + n] for i in range(len(run) - n + 1)]
    if remove_stopwords:
        tokens = [t for t in tokens if t not in STOP_WORDS]
    return tokens


def build_inverted_index(d: pd.DataFrame) -> dict:
    """Inverted index mapping each stopword-filtered token -> {doc_row_index: term_frequency}."""
    index = {}
    for doc_idx, text in enumerate(d["doc_text"]):
        for tok in tokenize(text, remove_stopwords=True):
            postings = index.get(tok)
            if postings is None:
                index[tok] = {doc_idx: 1}
            else:
                postings[doc_idx] = postings.get(doc_idx, 0) + 1
    return index


def build_tfidf(index: dict, n_docs: int) -> tuple:
    """Smoothed IDF per term and L2 norm per document over log-TF * IDF weights."""
    idf = {term: math.log((n_docs + 1) / (len(postings) + 1)) + 1.0
           for term, postings in index.items()}
    sq_norms = np.zeros(n_docs, dtype=float)
    for term, postings in index.items():
        w_idf = idf[term]
        for doc_idx, tf in postings.items():
            w = (1.0 + math.log(tf)) * w_idf
            sq_norms[doc_idx] += w * w
    return idf, np.sqrt(sq_norms)


def build_bm25(d: pd.DataFrame):
    """BM25 index over the combined text + the English vocabulary (for typo fixing)."""
    corpus = [tokenize(t) for t in d["doc_text"]]
    vocab = sorted({t for doc in corpus for t in doc if WORD_RE.fullmatch(t)})
    return BM25Okapi(corpus), vocab


def build_food_vocab(d: pd.DataFrame) -> list:
    """Words that name food or a kind of place (from the dish names, tags and FOOD_CONCEPTS), not every word of the
    descriptions: 'pizza', 'cafe', 'kuy', 'teav', 'គុយទាវ'. Used to tell a food question from small talk."""
    words = set()
    for c in FOOD_CONCEPTS:
        for term in c["en"] + c["kh"]:
            words.update(tokenize(term))
    for col in ("dish_en", "dish_kh", "tags"):
        for text in d[col].drop_duplicates():
            words.update(tokenize(str(text).replace(";", " ")))
    words.update(("food", "eat", "restaurant", "cafe", "coffee", "drink", "breakfast", "lunch", "dinner", "snack",
                  "dessert", "street", "menu", "ម្ហូប", "ញ៉ាំ", "ហាង", "អាហារ", "ភេសជ្ជៈ"))
    return sorted(w for w in words if len(w) >= 2)


def place_count() -> int:
    """How many places the search knows (0 before the data is loaded)."""
    return 0 if df is None else len(df)


def about_food(query) -> bool:
    """Does the message ask for food or places to eat? 'piza' -> yes (a typo of a food word), 'near CADT' -> yes,
    'what's the weather today?' -> no. A place name we do not know also says no: the chat model then decides."""
    text, flt = parse_query_filters(query)
    if flt:
        return True
    vocab = set(FOOD_VOCAB or [])
    tokens = tokenize(text)
    return any(t in vocab for t in correct_tokens(tokens, FOOD_VOCAB or [], cutoff=85)) if tokens else False


RARE_DOCS = 5             # a known word in at most this many places can still be a typo ("chuk" for "chok")
FOOD_BONUS = 6            # when correcting, a food word wins over another word that is only slightly closer
_DOC_FREQ = {}


def doc_freq(word) -> int:
    """In how many places a word appears (read from the BM25 index, counted once per index)."""
    if _DOC_FREQ.get("_index") is not bm25:
        counts = {}
        for doc in getattr(bm25, "doc_freqs", []):
            for w in doc:
                counts[w] = counts.get(w, 0) + 1
        _DOC_FREQ.clear()
        _DOC_FREQ.update(counts)
        _DOC_FREQ["_index"] = bm25
    return _DOC_FREQ.get(word, 0)


def phrase_freq(first, second) -> int:
    """In how many places two words appear next to each other ("banh chok")."""
    if not first or df is None:
        return 0
    return int(df["doc_text"].str.contains(rf"\b{re.escape(first)} {re.escape(second)}\b", regex=True).sum())


_SPELLINGS = {}


def dish_spellings() -> dict:
    """The food words written without spaces -> the usual spelling: 'kuytiew' -> 'kuy tiew', 'loklak' -> 'lok lak'."""
    if not _SPELLINGS:
        for c in FOOD_CONCEPTS:
            for term in c["en"]:
                if " " in term:
                    _SPELLINGS[term.replace(" ", "").lower()] = term.lower()
    return _SPELLINGS


def correct_tokens(tokens, vocab, cutoff=None):
    """Typo fix for English words, measured in rag_chatbot.ipynb (section 2):
    * an unknown word becomes the closest vocabulary word, preferring food words and then common words
      ('carry' -> 'curry', not 'array', which is just as close);
    * a rare known word that is close to a much more common food word also searches for that word
      ('chuk', in 5 places -> 'chuk chok', as in 'num banh chok', in 106)."""
    vocab_set, food, fixed = set(vocab), set(FOOD_VOCAB or []), []
    cutoff = cutoff or TYPO_CUTOFF
    for i, t in enumerate(tokens):
        if len(t) < 4 or not WORD_RE.fullmatch(t):
            fixed.append(t)
            continue
        if t not in vocab_set and t in dish_spellings():      # "kuytiew", "loklak": a dish written as one word
            fixed.extend(dish_spellings()[t].split())
            continue
        if t in vocab_set:
            fixed.append(t)
            own = doc_freq(t)
            if own <= RARE_DOCS and food:
                options = process.extract(t, [w for w in food if w != t and len(w) >= 4], scorer=fuzz.ratio,
                                          score_cutoff=cutoff, limit=5)
                options = [w for w, *_ in options if doc_freq(w) >= 10 * max(1, own)]
                if options:                   # the word before decides: "banh chuk" -> "chok" ("banh chok"), not "chrouk"
                    prev = tokens[i - 1] if i else ""
                    fixed.append(max(options, key=lambda w: (phrase_freq(prev, w), doc_freq(w))))
            continue
        matches = process.extract(t, vocab, scorer=fuzz.ratio, score_cutoff=cutoff, limit=10)
        if matches:
            best = max(matches, key=lambda m: (m[1] + (FOOD_BONUS if m[0] in food else 0), doc_freq(m[0])))
            fixed.append(best[0])
        else:
            fixed.append(t)
    return fixed


def fix_typos(text) -> str:
    """The question with its English typos fixed (correct_tokens), Khmer words unchanged: what the embeddings search too."""
    words = normalize_text(text).split()
    if not words or bm25 is None:
        return text
    return " ".join(correct_tokens(words, BM25_VOCAB))


def fuzzy_scores(query, d: pd.DataFrame) -> np.ndarray:
    """Typo fallback: fuzzy match the query against names and dish names (spaces removed)."""
    q = normalize_text(query).replace(" ", "")
    fields = (d["name"] + " " + d["dish_en"] + " " + d["dish_kh"]).map(normalize_text).str.replace(" ", "")
    scores = np.array([fuzz.partial_ratio(q, f) for f in fields]) / 100
    scores[scores < FUZZY_MIN] = 0.0
    return scores


def bm25_scores(query):
    """Raw BM25 score per row of df (+ which method produced them)."""
    tokens = tokenize(query)
    if not tokens:
        return np.zeros(len(df)), "empty"
    fixed = correct_tokens(tokens, BM25_VOCAB)
    scores = np.asarray(bm25.get_scores(fixed), dtype=float)
    method = "bm25+typo-fix" if fixed != tokens else "bm25"
    if scores.max() <= 0:                    # no keyword hit at all -> fuzzy fallback
        scores, method = fuzzy_scores(query, df), "fuzzy"
    return scores, method


def bm25_search(query, k=TOP_K) -> pd.DataFrame:
    scores, method = bm25_scores(query)
    order = [i for i in np.argsort(-scores, kind="stable") if scores[i] > 0][:k]
    out = df.iloc[order][["id", "name", "dish_en", "dish_kh", "price_usd", "area"]].copy()
    out["score"] = scores[order].round(3)
    out["method"] = method
    return out.reset_index(drop=True)


def _rank_scores(scores: np.ndarray, k: int, method: str) -> pd.DataFrame:
    order = [i for i in np.argsort(-scores, kind="stable") if scores[i] > 0][:k]
    out = df.iloc[order][["id", "name", "dish_en", "dish_kh", "price_usd", "area"]].copy()
    out["score"] = scores[order].round(4)
    out["method"] = method
    return out.reset_index(drop=True)


def tfidf_scores(query: str, normalize: bool = False) -> np.ndarray:
    """TF-IDF scores using the inverted index; normalize=True yields exact Cosine Similarity."""
    scores = np.zeros(len(df), dtype=float)
    if inv_index is None or tfidf_idf is None:
        return scores
    tokens = [t for t in tokenize(query, remove_stopwords=True) if t in tfidf_idf]
    if not tokens:
        return scores
    q_counts = {}
    for t in tokens:
        q_counts[t] = q_counts.get(t, 0) + 1
    q_sq = 0.0
    for term, q_tf in q_counts.items():
        w_idf = tfidf_idf[term]
        wq = (1.0 + math.log(q_tf)) * w_idf
        q_sq += wq * wq
        for doc_idx, doc_tf in inv_index[term].items():
            scores[doc_idx] += wq * ((1.0 + math.log(doc_tf)) * w_idf)
    if normalize and q_sq > 0:
        q_norm = math.sqrt(q_sq)
        denom = np.where(tfidf_doc_norms > 0, tfidf_doc_norms * q_norm, 1.0)
        scores = scores / denom
    return scores


def tfidf_search(query: str, k=TOP_K) -> pd.DataFrame:
    """Classical TF-IDF search (unnormalized dot product over log-TF * IDF)."""
    return _rank_scores(tfidf_scores(query, normalize=False), k, "tfidf")


def tfidf_cosine_scores(query: str) -> np.ndarray:
    """Classical Vector Space Model: L2-normalized TF-IDF cosine similarity (0..1)."""
    return tfidf_scores(query, normalize=True)


def tfidf_cosine_search(query: str, k=TOP_K) -> pd.DataFrame:
    """Classical TF-IDF with Cosine Similarity ranking."""
    return _rank_scores(tfidf_cosine_scores(query), k, "tfidf_cosine")


_BOOL_TOK_RE = re.compile(r'"([^"]+)"|(\()|(\))|([^\s()]+)')


def _term_postings(term: str, is_phrase: bool = False) -> set:
    if inv_index is None:
        return set()
    if is_phrase:
        toks = tokenize(term, remove_stopwords=True)
        if not toks:
            return set()
        sets = [set(inv_index.get(t, {}).keys()) for t in toks]
        candidates = set.intersection(*sets) if sets else set()
        needle = normalize_text(term)
        return {i for i in candidates if needle in normalize_text(df["doc_text"].iloc[i])}
    if KHMER_RE.fullmatch(term) and term in inv_index:
        return set(inv_index[term].keys())
    toks = tokenize(term, remove_stopwords=True)
    if not toks:
        return set()
    sets = [set(inv_index.get(t, {}).keys()) for t in toks]
    return set.intersection(*sets) if sets else set()


def eval_boolean_query(query: str) -> tuple:
    """Parse and evaluate a Boolean query with AND, OR, NOT, parentheses, and quoted phrases.
    Returns (matching_doc_indices: set[int], positive_terms: list[str], parsed_repr: str)."""
    raw_tokens = []
    for m in _BOOL_TOK_RE.finditer(query.strip()):
        phrase, lparen, rparen, word = m.groups()
        if phrase is not None:
            raw_tokens.append(("PHRASE", phrase))
        elif lparen is not None:
            raw_tokens.append(("LPAREN", "("))
        elif rparen is not None:
            raw_tokens.append(("RPAREN", ")"))
        else:
            upper = word.upper()
            if upper in ("AND", "OR", "NOT"):
                raw_tokens.append((upper, upper))
            else:
                raw_tokens.append(("TERM", word))
    if not raw_tokens:
        return set(), [], ""

    all_docs = set(range(len(df)))
    pos = [0]
    positive_terms = []

    def peek():
        return raw_tokens[pos[0]] if pos[0] < len(raw_tokens) else (None, None)

    def consume():
        tok = raw_tokens[pos[0]]
        pos[0] += 1
        return tok

    def parse_or(negated=False):
        left_set, left_str = parse_and(negated)
        while peek()[0] == "OR":
            consume()
            right_set, right_str = parse_and(negated)
            left_set = left_set | right_set
            left_str = f"({left_str} OR {right_str})"
        return left_set, left_str

    def parse_and(negated=False):
        left_set, left_str = parse_not(negated)
        while True:
            kind, _ = peek()
            if kind == "AND":
                consume()
                right_set, right_str = parse_not(negated)
                left_set = left_set & right_set
                left_str = f"({left_str} AND {right_str})"
            elif kind in ("NOT", "LPAREN", "TERM", "PHRASE"):
                # Implicit AND between adjacent terms: "kuy teav" -> kuy AND teav
                right_set, right_str = parse_not(negated)
                left_set = left_set & right_set
                left_str = f"({left_str} AND {right_str})"
            else:
                break
        return left_set, left_str

    def parse_not(negated=False):
        if peek()[0] == "NOT":
            consume()
            sub_set, sub_str = parse_not(not negated)
            return all_docs - sub_set, f"(NOT {sub_str})"
        return parse_primary(negated)

    def parse_primary(negated=False):
        kind, val = peek()
        if kind == "LPAREN":
            consume()
            inner_set, inner_str = parse_or(negated)
            if peek()[0] != "RPAREN":
                raise ValueError("Unmatched '(' in Boolean query.")
            consume()
            return inner_set, f"({inner_str})"
        if kind == "PHRASE":
            consume()
            if not negated:
                positive_terms.append(val)
            return _term_postings(val, is_phrase=True), f'"{val}"'
        if kind == "TERM":
            consume()
            if not negated:
                positive_terms.append(val)
            return _term_postings(val, is_phrase=False), val
        raise ValueError(f"Unexpected token {val!r} in Boolean query.")

    matched, expr_str = parse_or(False)
    if pos[0] < len(raw_tokens):
        raise ValueError(f"Unexpected token {raw_tokens[pos[0]][1]!r} in Boolean query.")
    return matched, positive_terms, expr_str


def boolean_search(query: str, k=TOP_K) -> tuple:
    """Boolean search over the inverted index (AND, OR, NOT, parentheses, quoted phrases).
    Returns (top_k_df, total_matches, parsed_expr)."""
    matched, pos_terms, expr_str = eval_boolean_query(query)
    if not matched:
        empty = df.iloc[0:0][["id", "name", "dish_en", "dish_kh", "price_usd", "area"]].copy()
        empty["score"] = pd.Series(dtype=float)
        empty["method"] = pd.Series(dtype=str)
        return empty, 0, expr_str
    idx_list = sorted(matched)
    ratings = pd.to_numeric(df["rating"].iloc[idx_list], errors="coerce").fillna(0.0).to_numpy()
    if pos_terms:
        cos = tfidf_cosine_scores(" ".join(pos_terms))
        scores = cos[idx_list]
        order = sorted(range(len(idx_list)), key=lambda j: (-scores[j], -ratings[j]))
    else:
        scores = np.ones(len(idx_list), dtype=float)
        order = sorted(range(len(idx_list)), key=lambda j: -ratings[j])
    chosen = [idx_list[j] for j in order[:k]]
    chosen_scores = [round(float(scores[j]), 4) for j in order[:k]]
    out = df.iloc[chosen][["id", "name", "dish_en", "dish_kh", "price_usd", "area"]].copy()
    out["score"] = chosen_scores
    out["method"] = "boolean"
    return out.reset_index(drop=True), len(matched), expr_str


def embed_texts(texts) -> np.ndarray:
    """Unit-length sentence embeddings (so dot product = cosine similarity)."""
    return embedder.encode(list(texts), batch_size=32, normalize_embeddings=True,
                           convert_to_numpy=True, show_progress_bar=False)


@lru_cache(maxsize=2048)
def embed_query(query: str) -> np.ndarray:
    return embed_texts([normalize_text(query)])[0]


def open_chroma():
    return chromadb.PersistentClient(path=str(CHROMA_DIR), settings=Settings(anonymized_telemetry=False))


def get_text_collection(client):
    # one collection per embedding model, so switching EMBED_MODEL never mixes vector sizes
    name = ("food_text_" + re.sub(r"[^a-z0-9]+", "_", EMBED_MODEL.lower()))[:60].strip("_")
    return client.get_or_create_collection(name, metadata={"hnsw:space": "cosine"})


def row_metadata(r) -> dict:
    meta = {"name": r["name"], "area": r["area"], "source": r["source"]}
    for c in ["price_usd", "rating", "lat", "lng", "open_hour", "close_hour"]:
        if pd.notna(r[c]):                   # Chroma metadata cannot hold None/NaN
            meta[c] = float(r[c])
    return meta


def build_text_index(d: pd.DataFrame, collection, batch: int = 2000) -> int:
    """Upsert new or updated rows and delete ids that are no longer in the CSV."""
    stored = collection.get(include=["documents"])
    existing = dict(zip(stored["ids"], stored["documents"]))
    existing_ids = set(existing)
    needed = d[d["id"].map(existing.get) != d["doc_text"]]       # new ids, and rows whose text changed
    if len(needed) > 0:
        for start in range(0, len(needed), batch):
            part = needed.iloc[start:start + batch]
            collection.upsert(ids=part["id"].tolist(),
                              embeddings=embed_texts(part["doc_text"]).tolist(),
                              documents=part["doc_text"].tolist(),
                              metadatas=[row_metadata(r) for _, r in part.iterrows()])
    stale = sorted(existing_ids - set(d["id"]))
    for start in range(0, len(stale), batch):
        collection.delete(ids=stale[start:start + batch])
    return collection.count()


def embedding_scores(query) -> np.ndarray:
    """Cosine similarity per row of df (rows beyond EMBED_CANDIDATES, if any, get 0)."""
    n = min(EMBED_CANDIDATES, text_col.count())
    res = text_col.query(query_embeddings=[embed_query(query).tolist()], n_results=n,
                         include=["distances"])
    sims = {i: 1.0 - dist for i, dist in zip(res["ids"][0], res["distances"][0])}
    return np.array([sims.get(i, 0.0) for i in df["id"]])


def embedding_search(query, k=TOP_K) -> pd.DataFrame:
    scores = embedding_scores(query)
    order = np.argsort(-scores, kind="stable")[:k]
    out = df.iloc[order][["id", "name", "dish_en", "dish_kh", "price_usd", "area"]].copy()
    out["score"] = scores[order].round(3)
    return out.reset_index(drop=True)


def haversine_km(lat1, lng1, lat2, lng2):
    """Great-circle distance in km (works on numbers or numpy/pandas arrays)."""
    lat1, lng1, lat2, lng2 = (np.radians(np.asarray(x, dtype=float)) for x in (lat1, lng1, lat2, lng2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


def minmax(x) -> np.ndarray:
    """Scale to 0..1 so BM25 and cosine scores become comparable."""
    x = np.asarray(x, dtype=float)
    lo, hi = x.min(), x.max()
    return np.zeros_like(x) if hi - lo < 1e-12 else (x - lo) / (hi - lo)


PRICE_RE = re.compile(r"(?:under|below|less than|cheaper than|max|<|ក្រោម|តិចជាង|តម្លៃក្រោម|តំលៃក្រោម)\s*\$?\s*(\d+(?:\.\d+)?)"
                      r"\s*(\$|usd|dollars?|ដុល្លារ|khr|riel|៛|រៀល)?")
# "rated 4+", "rating above 4.5", "4 stars", "at least 4 stars", "ផ្កាយ 4" -> min_rating
RATING_RE = re.compile(r"\b(?:rated|rating|ratings|stars?)\s*(?:of\s+|above\s+|over\s+|at least\s+|>=?\s*)?"
                       r"(\d(?:\.\d)?)\s*\+?(?:\s*stars?)?|(?:at least\s+|over\s+|above\s+)?\b(\d(?:\.\d)?)\s*\+?\s*"
                       r"(?:stars?|\u2b50|-star)|ផ្កាយ\s*(\d(?:\.\d)?)", re.I)
FILTER_PHRASES = [  # (regex, filter name, value)
    (r"\bopen (?:right )?now\b|បើកឥឡូវ|កំពុងបើក|បើកពេលនេះ", "open_now", True),
    (r"\bopen late\b|\blate night\b|\blate\b|បើកយប់|យប់ជ្រៅ|ពេលយប់", "open_late", True),
    (r"\bcheap\b|\bbudget\b|ថោក|ថោកៗ|ធូរថ្លៃ|តម្លៃសមរម្យ|ធូរៗ", "max_price", CHEAP_MAX_USD),
    (r"\btop rated\b|\bbest rated\b|ល្បី|ពិន្ទុខ្ពស់", "min_rating", 4.5),
]


NEAR_ME_RE = re.compile(r"\b(?:near[\s.,]*me|nearby|near\s+here|around\s+me|around\s+here|close\s+to\s+me|closest|nearest)\b"
                        r"|ជិតខ្ញុំ|នៅជិតខ្ញុំ|ក្បែរខ្ញុំ|ជុំវិញខ្ញុំ|ជិតៗ")

SPATIAL_PREFIXES = r"(?:នៅម្ដុំ|នៅម្តុំ|ម្ដុំ|ម្តុំ|នៅក្បែរ|ក្បែរ|នៅជិត|ជិត|នៅ|ឯ|in|around|at|near)\s*"

# Khmer has no spaces between words, so a short filler word must not be cut out of the middle of a longer word
# ("ទេ" is in ប្រទេស "country", "ល្អ" in ល្អិត "tiny"). A particle that ends a phrase (ទេ ដែរ ផង អត់ ល្អ ល្បី) is only
# removed when no Khmer letter follows it; a leading one (មាន រក តើ) only when no Khmer letter precedes it (the words
# before it were already replaced by a space, or it follows ហាង/កន្លែង/តើ).
_KH = "ក-៿"
_NOT_IN_WORD_AFTER = r"(?![" + _KH + r"])"
_STARTS_A_WORD = r"(?:(?<![" + _KH + r"])|(?<=ហាង)|(?<=កន្លែង)|(?<=តើ))"
CONVERSATIONAL_STOP_PATTERNS = [
    r"តើមាន\s*ហាង", r"តើមាន\s*កន្លែង", r"តើមាន",
    _STARTS_A_WORD + r"មាន\s*ហាង", _STARTS_A_WORD + r"មាន\s*កន្លែង", _STARTS_A_WORD + r"មាន",
    r"ហាង", r"កន្លែង",
    r"ឆ្ងាញ់ៗ?", r"ល្អៗ?" + _NOT_IN_WORD_AFTER, r"ល្បី" + _NOT_IN_WORD_AFTER,
    r"ចង់ញ៉ាំ", r"ចង់រក", r"ចង់បាន",
    r"(?<!ជិត)(?<!ក្បែរ)(?<!ជុំវិញ)ខ្ញុំ",            # "I" (ខ្ញុំចង់ញ៉ាំ...), but not "near me" (ជិតខ្ញុំ)
    r"ជួយណែនាំ", r"សូមណែនាំ", r"ណែនាំ",
    r"ជួយរក", _STARTS_A_WORD + r"រក",
    _STARTS_A_WORD + r"អាច(?=ញ៉ាំ|រក|ទិញ)",                            # "can" in "តើខ្ញុំអាចញ៉ាំ…"
    r"(?<![" + _KH + r"])តើ" + r"(?![" + _KH + r"])|^\s*តើ",       # "តើ" = a question word ("is it that…")
    r"អត់" + _NOT_IN_WORD_AFTER + r"\s*\??", r"ទេ" + _NOT_IN_WORD_AFTER + r"\s*\??", r"ដែរ" + _NOT_IN_WORD_AFTER + r"\s*\??",
    r"ផង" + _NOT_IN_WORD_AFTER + r"\s*\??",
    r"ណាខ្លះ\s*\??", r"ខ្លះ\s*\??", r"មួយណា\s*\??", r"នៅឯណា\s*\??", r"ឯណា\s*\??",
    r"ណា(?=[^ក-៿]|$)", r"មួយ(?=[^ក-៿]|$)",
    r"\b(?:is|are)\s+there\s+any\b", r"\bwhere\s+(?:can\s+i|to)\s+(?:find|get|eat)\b",
    r"\blooking\s+for\b", r"\bi\s*(?:want|wanna|would\s+like|'?\s*d\s+like)\b(?:\s+(?:to\s+)?(?:eat|have|try)\b)?",
    r"\b(?:want\s+)?to\s+(?:eat|have|try)\b",
    r"\b(?:can\s+you\s+)?recommend(?:\s+me)?\b",
    r"\b(?:delicious|good|tasty|best|popular)\b",
    r"\b(?:restaurant|restaurants|resturants?|restuarants?|restaraunts?|place|places|shop|shops)\b",
    # "Shayoo Bite do u know this restaurant or store?": the question around a name is not part of it
    r"\b(?:do|did)\s+(?:you|u|ya)\s+know(?:\s+(?:about|of))?\b", r"\bhave\s+you\s+heard\s+of\b",
    r"\b(?:this|that)\s+(?=(?:restaurant|resturant|restuarant|place|shop|store|cafe)\b)",
    r"\bor\s+(?:a\s+)?store\b",
    r"\b(?:please|any|something|anything)\b",              # "something khmer" -> "khmer"
]


# words of a question that are not the dish ("where can I eat lok lak near me" -> "lok lak")
DISH_STOP = {"where", "can", "could", "i", "we", "you", "eat", "want", "wanna", "find", "me", "some", "something", "the",
             "a", "an", "good", "best", "nice", "place", "places", "restaurant", "restaurants", "shop", "food", "for",
             "to", "get", "show", "any", "near", "in", "at", "around", "cheap", "open", "now", "today", "tonight",
             "delivery", "deliver", "with", "and", "or", "of", "is", "are", "there", "what", "which", "please", "try",
             "buy", "order", "under", "over", "late", "early", "lunch", "dinner", "breakfast", "my", "our", "here",
             "nearby", "close", "closest", "nearest", "recommend", "like", "need", "have", "has", "do", "does", "menu"}


BROAD_DISH_WORDS = {"rice", "noodle", "noodles", "tea", "soup", "bread", "meat", "beef", "pork", "chicken", "fish",
                    "seafood", "ramen", "pho", "drink", "drinks", "dessert", "cake", "salad", "grill", "grilled", "fried",
                    "បាយ", "មី", "ស៊ុប", "សាច់", "ត្រី", "ទឹក", "នំ", "ភេសជ្ជៈ"}


def _compact(text) -> str:
    """'Beef Lok-Lak (rice)' -> 'beeflokrakrice' style key: lower case, no spaces or punctuation (Khmer kept whole)."""
    return re.sub(r"[\s\-_,.()/&'’!?:;+*\"]+", "", normalize_text(text))


# every known dish name and spelling, squeezed ("lok lak" -> "loklak", "គុយទាវ"), but not the broad words: a question
# that is one of these names a dish exactly (see hybrid_search)
DISH_TERMS = {_compact(x) for c in FOOD_CONCEPTS for x in c["en"] + c["kh"]} - BROAD_DISH_WORDS


def dish_keys(query_text, expand=True) -> list:
    """What a menu item must contain to be the dish asked for: the question's own dish words ("kuy teav" -> "kuyteav",
    also without a plural s) and their synonyms in FOOD_CONCEPTS ("គុយទាវ"). [] when no dish is named."""
    t = normalize_text(query_text)
    words = [w for w in WORD_RE.findall(t) if w not in DISH_STOP and not re.fullmatch(r"\$?\d+", w)]
    keys = []
    if words:
        keys += ["".join(words), "".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)]
    keys += [w for w in KHMER_RE.findall(t) if len(w) >= 3]
    if not expand:
        return list(dict.fromkeys(k for k in keys if k))
    own = set(keys)
    for c in FOOD_CONCEPTS:
        named = [k for k in c["kh"] if k in t] + [e for e in c["en"] if re.search(r"\b" + re.escape(e) + r"\b", t)]
        if any(_compact(x) not in BROAD_DISH_WORDS for x in named):      # named by a specific word, not just "soup"
            # synonyms and spellings ("kuytiew", "គុយទាវ"), but not a broad word of the group ("rice", "noodle")
            keys += [k for k in (_compact(x) for x in c["en"] + c["kh"]) if k not in BROAD_DISH_WORDS or k in own]
    return [k for k in dict.fromkeys(keys) if len(k) >= 3]


def menu_price_usd(item):
    """Menus store numeric amounts in USD or KHR. Zero denotes a missing price."""
    for field, divisor in (("price_usd", 1), ("price_khr", KHR_PER_USD)):
        try:
            price = float(item.get(field)) / divisor
        except (TypeError, ValueError):
            continue
        if math.isfinite(price) and price > 0:
            return round(price, 2)
    return np.nan


# menu sections that hold add-ons and condiments, not dishes: $0.10 of soy sauce is not "sushi under $1".
# A section that only mentions a sauce or topping ("Instant Noodles with Toppings") is still a dish section.
EXTRA_SECTION = re.compile(r"\badd[\s-]?ons?\b|condiment|seasoning|type\s+of\s+sauce|/\s*extra\s*$"
                           r"|^\W*(?:sauces?|dipping sauces?|(?:choice of )?toppings?|extras?|free|ទឹកជ្រលក់)\W*$", re.I)


def matching_dishes(items, keys, k=2, max_price=None) -> list:
    """The menu items (dicts with name_en / name_kh / name, price_usd) that are the dish asked for, best first:
    why a place was found ("lok lak" -> "Beef Lok Lak $3.50")."""
    if not keys or not items:
        return []
    found = []
    for it in items:
        if EXTRA_SECTION.search(str(it.get("category") or "")):
            continue
        if max_price is not None:
            price = menu_price_usd(it)
            if it.get("sold_out") or not 0 < price <= max_price:
                continue
        name = " ".join(str(it.get(f) or "") for f in ("name_en", "name_kh", "name"))
        key = _compact(name)
        if any(k in key for k in keys):
            found.append(it)
    return found[:k]


def dish_menu_price(menu, keys):
    """Lowest listed price for an available matching dish, across the full menu."""
    matches = matching_dishes(menu_entries(menu), keys, k=None)
    return min((price for it in matches if not it.get("sold_out")
                if (price := menu_price_usd(it)) > 0), default=np.nan)


def expand_query(text: str) -> str:
    """Expand search text with cross-lingual food synonyms (Khmer <-> English)."""
    t = normalize_text(text)
    if not t:
        return ""
    additions = []
    for c in FOOD_CONCEPTS:
        matched = False
        for k in c["kh"]:
            if k in t:
                matched = True
                break
        if not matched:
            for e in c["en"]:
                if re.search(r"\b" + re.escape(e) + r"\b", t):
                    matched = True
                    break
        if matched:
            additions.extend(c["kh"])
            additions.extend(c["en"])
    extra = " ".join(dict.fromkeys(additions))
    return f"{text} {extra}".strip() if extra else text


def parse_query_filters(query):
    """Pull conditions and location out of the query text, cleaning conversational filler.
    Returns (clean search text, filters dict)."""
    orig = normalize_text(query)
    q = orig
    f = {}

    # 1. Near me
    if NEAR_ME_RE.search(q):
        f["near"] = "me"
        q = NEAR_ME_RE.sub(" ", q)

    # 2. Price
    m = next((x for x in PRICE_RE.finditer(q) if x.group(0).replace(" ", "") != "<3"), None)   # "pizza <3": a heart
    if m:
        if not m.group(0).startswith("max"):
            f["strict_price"] = True
        amount = float(m.group(1))
        unit = m.group(2) or "$"
        f["max_price"] = khr_to_usd(amount) if unit in ("khr", "riel", "៛", "រៀល") else amount
        q = q.replace(m.group(0), " ")

    # 2b. Rating
    m = RATING_RE.search(q)
    if m:
        value = float(next(g for g in m.groups() if g))
        if 0 < value <= 5:
            f["min_rating"] = value
            q = q.replace(m.group(0), " ")

    # 3. Filter phrases (open now, open late, cheap, top rated)
    for pattern, key, value in FILTER_PHRASES:
        if re.search(pattern, q):
            f.setdefault(key, value)
            q = re.sub(pattern, " ", q)

    # 4. Place detection: a Phnom Penh khan ("BKK1", "ទួលគោក") and/or a city or province ("Siem Reap", "សៀមរាប")
    found = {}
    for alias, kind, value in PLACE_ALIASES:
        if kind in found:
            continue
        if KHMER_RE.search(alias):
            pattern = r"(?:" + SPATIAL_PREFIXES + r")?" + re.escape(alias)
        else:
            pattern = r"(?:" + SPATIAL_PREFIXES + r")?(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
        match = re.search(pattern, q)
        if match:
            found[kind] = value
            q = q[:match.start()] + " " + q[match.end():]
    found_area = found.get("area")
    if found_area:
        f["area"] = found_area               # every khan is in Phnom Penh, so the khan is enough
    elif found.get("city"):
        f["city"] = found["city"]

    # Strip remaining aliases of the same place if present (e.g. BKK1 when Boeung Keng Kang was already matched)
    for alias, kind, value in PLACE_ALIASES:
        if found.get(kind) == value:
            if KHMER_RE.search(alias):
                q = re.sub(re.escape(alias), " ", q)
            else:
                q = re.sub(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", " ", q)

    # 5. Near landmark (e.g. "near CADT", "ជិត CADT", "នៅម្តុំ CADT")
    if "near" not in f and not found_area:
        near_word = r"(?:near|around|ជិត|នៅជិត|ក្បែរ|នៅក្បែរ|នៅម្ដុំ|នៅម្តុំ)\s+"
        # a landmark of several words when it ends the query ("near Aeon Mall"), else the one word after "near"
        m_near = (re.search(near_word + r"([^,?.!]{2,60}?)\s*[?.!]*$", q)
                  or re.search(near_word + r"([^\s,?.!]{2,40})", q))
        if m_near:
            target = m_near.group(1).strip()
            if target.lower() not in AREA_MAP and target.lower() not in CITY_MAP:
                f["near"] = target
                q = q[:m_near.start()] + " " + q[m_near.end():]

    # 6. Conversational stop phrases & punctuation stripping
    for pat in CONVERSATIONAL_STOP_PATTERNS:
        q = re.sub(pat, " ", q, flags=re.IGNORECASE)

    q = re.sub(r"[?.,!():;\"\'/\\\[\]{}]+", " ", q)
    clean_q = re.sub(r"\s+", " ", q).strip()

    # If conversational stripping left nothing, fallback
    if not clean_q and not f:
        clean_q = re.sub(r"\s+", " ", orig).strip()

    return clean_q, f


def is_open_at(open_h, close_h, hour) -> bool:
    """Opening hours may cross midnight (e.g. 18 -> 2). Unknown hours = not open."""
    if pd.isna(open_h) or pd.isna(close_h):
        return False
    open_h, close_h = float(open_h), float(close_h) % 24
    if open_h == close_h:
        return True                          # open 24 hours
    if open_h < close_h:
        return open_h <= hour < close_h
    return hour >= open_h or hour < close_h


def closes_late(open_h, close_h) -> bool:
    if pd.isna(open_h) or pd.isna(close_h):
        return False
    return close_h >= LATE_HOUR or close_h < open_h


MIN_CHECKABLE = 3          # a price / rating / hours condition is applied when at least this many matching places have the value


def price_ceiling(filters):
    maximum = filters["max_price"]
    return math.nextafter(maximum, -math.inf) if filters.get("strict_price") else maximum


def apply_filters(d: pd.DataFrame, f: dict, now=None, relevant=None, unverified=None) -> np.ndarray:
    """Boolean mask. relevant = the rows that match the words of the question: a price, rating or opening-hours
    condition is applied only if at least MIN_CHECKABLE of those rows have the value to check. Otherwise the condition
    cannot really be checked in our data: it is not applied and its name ('price', 'rating', 'hours') is added to
    `unverified`, so the answer can say so instead of keeping only the one or two places that happen to have a price
    (QA 10 Nov: 2 of 1,055 kuy teav places have a price, and "cheap kuy teav" showed just one pho shop)."""
    mask = np.ones(len(d), dtype=bool)
    relevant = np.ones(len(d), dtype=bool) if relevant is None else relevant
    unverified = [] if unverified is None else unverified
    if f.get("area"):
        mask &= d["area_key"].eq(normalize_text(f["area"])).to_numpy()
    if f.get("city"):
        mask &= d["city_key"].eq(normalize_text(f["city"])).to_numpy()
    relevant = relevant & mask                    # only places in the named khan or city can tell whether a condition is checkable

    def condition(name, match, known):
        nonlocal mask
        if (known & relevant).sum() >= MIN_CHECKABLE:      # checkable (none may pass: an honest "nothing under $3")
            mask &= match
        elif name not in unverified:
            unverified.append(name)

    if f.get("max_price") is not None:
        bound = price_ceiling(f)
        known = d["price_usd"].notna().to_numpy()
        if "dish_budget" in d and (known & relevant).any():
            mask &= d["price_usd"].le(bound).to_numpy()
        else:
            condition("price", d["price_usd"].le(bound).to_numpy(), known)
    if f.get("min_rating") is not None:
        condition("rating", d["rating"].ge(f["min_rating"]).to_numpy(), d["rating"].notna().to_numpy())
    has_hours = (d["open_hour"].notna() & d["close_hour"].notna()).to_numpy()
    if f.get("open_now"):
        now = now or datetime.now(TZ)
        hour = now.hour + now.minute / 60
        condition("hours", np.array([is_open_at(o, c, hour) for o, c in zip(d["open_hour"], d["close_hour"])], dtype=bool),
                  has_hours)
    if f.get("open_late"):
        condition("hours", np.array([closes_late(o, c) for o, c in zip(d["open_hour"], d["close_hour"])], dtype=bool),
                  has_hours)
    return mask


_geocache = {}
_last_geocode = [0.0]
LANDMARK_MARGIN = 0.15                       # how much better known (OSM "importance") a place outside Phnom Penh must be


def _nominatim(params):
    wait = 1.1 - (time.monotonic() - _last_geocode[0])
    if wait > 0:
        time.sleep(wait)
    _last_geocode[0] = time.monotonic()
    r = requests.get("https://nominatim.openstreetmap.org/search", timeout=6,
                     headers={"User-Agent": "food-search-student-project (Information Retrieval course)"},
                     params={"format": "jsonv2", "limit": 1, "countrycodes": "kh", **params})
    r.raise_for_status()
    hits = r.json()
    if not hits:
        return None
    return float(hits[0]["lat"]), float(hits[0]["lon"]), float(hits[0].get("importance") or 0)


def geocode_place(name: str, city: str = None):
    """Landmark name -> (lat, lng) via OpenStreetMap's Nominatim (max 1 request per second).
    Looks in the given city, else in Phnom Penh first and then anywhere in Cambodia ("near Angkor Wat")."""
    name = re.sub(r"\s+", " ", name or "").strip()[:60]
    if len(name) < 2:
        return None
    key = f"{name.lower()}|{(city or '').lower()}"
    if key in _geocache:
        return _geocache[key]
    try:
        if city and city != HOME_CITY:
            hit = _nominatim({"q": f"{name}, {city}"})
        else:
            hit = _nominatim({"q": f"{name}, {HOME_CITY}", "viewbox": "104.75,11.75,105.05,11.40", "bounded": 1})
            if not city:                     # a famous place elsewhere ("Angkor Wat") beats a small namesake in Phnom Penh
                wide = _nominatim({"q": name})
                if wide and (not hit or wide[2] > hit[2] + LANDMARK_MARGIN):
                    hit = wide
    except Exception as e:
        log.warning("geocoding failed (%s)", type(e).__name__)
        return None                          # not cached, so a later try can work
    spot = hit[:2] if hit else None
    _geocache[key] = spot
    return spot


# words that do not single out a place: "Coffee Shop" or "Kuy Teav Restaurant" are not names a question can mean
GENERIC_NAME_WORDS = {"the", "and", "of", "restaurant", "cafe", "coffee", "shop", "store", "house", "food", "kitchen",
                      "bar", "co", "ltd", "branch", "eatery", "corner", "place", "stall", "mart", "express", "khmer",
                      # everyday words that are also whole place names ("Today", "Best", "Family"): never a name alone
                      "today", "tonight", "tomorrow", "now", "open", "best", "good", "nice", "new", "happy", "home",
                      "time", "fresh", "hot", "cold", "sweet", "love", "friends", "family", "night", "day", "morning",
                      "weather", "near", "me", "my", "your", "here", "there", "what", "where", "how", "is", "it"}


def named_place_mask(query_text, names, full_text=None) -> np.ndarray:
    """Which of these places the question names ("9K Foods (Chhouk Meas) what's on the menu?" -> 9k Foods Chhouk Meas):
    every word of the place's name is in the question, and the name has a word that is neither food nor generic, so a
    place called "Kuy Teav" is not what "kuy teav near me" means. Branches whose name contains it are kept too.
    full_text = the whole question before the area was taken out of it: "Shayoo Bite (Toul Sangke)" names "Shayoo Bite
    Toul Sangke" although "Toul Sangke" became the area filter. The distinctive word must still be in query_text, so
    "pizza in Toul Kork" does not name a place called "Toul Kork"."""
    query_words = {t for t in tokenize(query_text) if WORD_RE.fullmatch(t)}
    all_words = query_words | ({t for t in tokenize(full_text) if WORD_RE.fullmatch(t)} if full_text else set())
    food = set(FOOD_VOCAB or [])
    names = list(names)
    name_words = [{t for t in tokenize(name) if WORD_RE.fullmatch(t)} for name in names]
    qnorm = normalize_text(full_text or query_text)
    # a name's Khmer words must be in the question too: "នំបញ្ចុក Wifi" is not named by "do they have wifi?"
    khmer_ok = [all(w in qnorm for w in KHMER_RE.findall(normalize_text(n)) if len(w) >= 2) for n in names]
    named = [ws for ws, ok in zip(name_words, khmer_ok)
             if ok and ws and ws <= all_words
             and len("".join(t for t in ws & query_words if t not in food and t not in GENERIC_NAME_WORDS)) >= 3]
    # Chain / brand query without a bare flagship row ("Tube Coffee", "Texas Chicken", "The Pizza Company")
    distinctive_query = {t for t in query_words if t not in food and t not in GENERIC_NAME_WORDS and len(t) >= 3}
    # a typo corrected into a food word ("num banh chuk" -> "chok") is a dish, not a brand: "chuk" is not in the food words
    corrected = set(tokenize(fix_typos(query_text))) - set(tokenize(query_text)) if query_text else set()
    if distinctive_query and not named and not (corrected & food):
        clean_q = {t for t in query_words if t not in {"in", "at", "near", "menu", "on", "the", "of", "and"}}
        if clean_q and any(clean_q <= ws for ws in name_words):
            named.append(clean_q)
    # the named place and its branches ("Pizza Company" -> "The Pizza Company - BKK1")
    return np.array([any(key <= ws for key in named) for ws in name_words], dtype=bool)


MIN_BM25_SHARE = 0.15      # a keyword match counts when it scores at least 15% of the best match for the query
# The place's menu lists the dish asked for ("Fish Amok" for "amok"). One menu line among 100 dishes scores ~10% of a
# place tagged with the dish, so places that only sound similar (seafood for "amok") came first. A menu match now
# scores at least what the best "similar in meaning only" place can (embedding 1.0, keyword share just under
# MIN_BM25_SHARE): above those, and below the places whose name, category or tags have the dish. A flat bonus instead
# reordered "pizza" and "coffee" towards places that have a Foodpanda menu (measured on data/eval, 9 Nov).


_reranker = None


def load_reranker():
    """The cross-encoder (loaded on first use): it reads the question and one place together."""
    global _reranker
    if _reranker is None:
        from sentence_transformers import CrossEncoder
        _reranker = CrossEncoder(RERANK_MODEL, device=DEVICE, max_length=256)
    return _reranker


def rerank_head(text, out, n) -> pd.DataFrame:
    """Put the first n rows of `out` in the order the cross-encoder gives, the rest keep theirs. Measured on 160
    questions (docs/reports/embedding-experiments.md): nDCG@5 0.885 -> 0.927 for n = 10, about 0.2 s per question."""
    head = out.head(n)
    docs = [f'{r["name"]}. {r["dish_en"]} {r["dish_kh"]}. {str(r["tags"]).replace(";", ", ")}. {r["area"]}. '
            f'{menu_names(r["menu"])[:150]}' for _, r in head.iterrows()]
    scores = load_reranker().predict([(text, d) for d in docs], batch_size=32, show_progress_bar=False)
    return pd.concat([head.iloc[np.argsort(-np.asarray(scores), kind="stable")], out.iloc[n:]])


def text_relevance(text, weight=None):
    """How well each place matches one wording of the question: (score, match mask, method, typo-fixed text, bm25,
    embedding). score = weight * embeddings + (1 - weight) * BM25 (both scaled 0..1) plus the menu floor;
    match = the places that really match (a keyword hit, close in meaning, or the named dish, see below)."""
    weight = HYBRID_WEIGHT if weight is None else weight
    fixed = fix_typos(text)
    search_text = expand_query(fixed)                # both halves search the corrected words ("carry" -> "curry")
    bm, method = bm25_scores(search_text)
    em = embedding_scores(search_text)
    bmn, emn = minmax(bm), minmax(em)
    score = weight * emn + (1 - weight) * bmn
    # relevant = a real keyword match (not just a shared word piece: Khmer n-grams match almost every place) or close
    # in meaning. Measured: "kuy teav" -> 1,026 places, "lok lak" -> 104; bubble tea (0.035) no longer counts for kuy teav
    match_mask = (bmn >= MIN_BM25_SHARE) | (em >= MIN_EMBED_SIM)
    keys = [k for k in dish_keys(text) if k not in BROAD_DISH_WORDS]    # "rice" is on every menu
    if keys:
        on_menu = df["menu_key"].map(lambda m: bool(m) and any(k in m for k in keys)).to_numpy()
        menu_floor = weight + (1 - weight) * MIN_BM25_SHARE
        score = score + np.where(on_menu, np.maximum(0, menu_floor - score), 0)
        # The question is a known dish ("lok lak", "kuy teav", "piza" -> pizza, "បាយសាច់ជ្រូក"): a place must name it
        # (its name, Khmer name or another spelling, in the place's text or menu). Closeness in meaning and broad
        # related words ("beef" for lok lak, "pho" for kuy teav) still rank, but alone they are not a match. QA 10 Nov:
        # "lok lak in Toul Kork" listed Carl's Jr. (0.55 close in meaning) and a coffee shop with beef on its menu;
        # "cheap kuy teav" listed 5 KOI Thé shops. A description ("spicy noodle soup") or an unknown word keeps the
        # looser test.
        own = set(dish_keys(text)[:2] + dish_keys(fixed)[:2])            # the question's own words, squeezed
        if own & DISH_TERMS:
            strict_keys = [k for k in dict.fromkeys(dish_keys(fixed) + keys) if k not in BROAD_DISH_WORDS]
            names_it = df["doc_key"].map(lambda t: any(k in t for k in strict_keys)).to_numpy() | on_menu
            if names_it.any():
                match_mask = names_it
    return score, match_mask, method, fixed, bmn, emn


def rrf_order(lists, weights, rows) -> np.ndarray:
    """Reciprocal rank fusion of several score lists over the candidate rows (a boolean mask): each list ranks the
    candidates, and a place scores sum(weight / (RRF_K + rank)). Returns the fused score (0 outside the candidates)."""
    idx = np.flatnonzero(rows)
    fused = np.zeros(len(rows))
    for scores, w in zip(lists, weights):
        order = idx[np.argsort(-scores[idx], kind="stable")]
        fused[order] += w / (RRF_K + np.arange(1, len(order) + 1))
    return fused


def hybrid_search(query, k=TOP_K, user_loc=None, weight=None, filters=None,
                  use_query_filters=True, now=None, variants=None, hyde=None) -> pd.DataFrame:
    """BM25 + embeddings + rating + distance, after filters. user_loc = (lat, lng).
    variants = other wordings of the same search, hyde = a made-up description of an ideal place (both written by the
    AI, see llm.expand_search): each one ranks the matching places too, and the lists are merged with reciprocal rank
    fusion (RAG-Fusion). The conditions (price, area, open now, near) always come from `query` itself, so another
    wording cannot change them; the places that count as a match too, unless the question alone finds 1 to k-1."""
    weight = HYBRID_WEIGHT if weight is None else weight
    text, parsed = parse_query_filters(query) if use_query_filters else (normalize_text(query), {})
    flt = {**parsed, **(filters or {})}
    flt = {key: v for key, v in flt.items() if v is not None}      # filters={"open_now": None} drops a condition
    if "max_price" not in flt:
        flt.pop("strict_price", None)
    out = df.copy()
    budget_keys = []
    if text:
        score, match_mask, method, fixed, bmn, emn = text_relevance(text, weight)
    else:                                    # query was only conditions, e.g. "open now"
        score, match_mask, method = np.zeros(len(df)), np.ones(len(df), dtype=bool), "filters-only"
        bmn = emn = np.zeros(len(df))
    out["bm25"], out["embed"] = bmn, emn
    out["rating_boost"] = RATING_BOOST * out["rating"].fillna(0) / 5
    out["distance_km"], out["distance"] = np.nan, 0.0
    if user_loc:
        out["distance_km"] = haversine_km(user_loc[0], user_loc[1], out["lat"], out["lng"])
        out["distance"] = DISTANCE_WEIGHT / (1 + out["distance_km"].fillna(1e6))
    out["home"] = 0.0
    if not (flt.get("area") or flt.get("city") or user_loc):      # no place named: Phnom Penh first
        out["home"] = HOME_CITY_BONUS * out["city"].eq(HOME_CITY)
    bonus = (out["rating_boost"] + out["distance"] + out["home"]).to_numpy()
    out["final"] = score + bonus
    # other wordings / HyDE (not for "near": those are sorted by distance; not for conditions alone)
    lists, weights, used = [out["final"].to_numpy()], [FUSION_MAIN_WEIGHT], []
    if text and not flt.get("near"):
        alt_match = np.zeros(len(df), dtype=bool)
        for v in dict.fromkeys(" ".join(str(v).split()) for v in (variants or []) if v and str(v).strip()):
            v_text = parse_query_filters(v)[0] if use_query_filters else normalize_text(v)
            if not v_text or v_text == text:
                continue
            v_score, v_match, *_ = text_relevance(v_text, weight)
            lists.append(v_score + bonus)
            weights.append(1.0)
            alt_match |= v_match
            used.append(v_text)
        if hyde and str(hyde).strip():
            lists.append(minmax(embedding_scores(normalize_text(hyde))) + bonus)
            weights.append(1.0)
            used.append("hyde")
        # the question alone finds a few places: the wordings may add places. Finding none is left to search_with_retry,
        # which only takes a wording that names a dish we know ("zzqxw stuff" must not bring places that say "stuff")
        if alt_match.any() and 0 < match_mask.sum() < k:
            match_mask = match_mask | alt_match
    if flt.get("max_price") is not None and text:
        from .dishes import equivalent_names
        aliases = equivalent_names(text) or equivalent_names(fixed)
        keys = list(dict.fromkeys(dish_keys(text, expand=False) + dish_keys(fixed, expand=False)
                                  + [_compact(name) for name in aliases]))
        generic = {"food", "foods", "place", "places", "restaurant", "restaurants", "shop", "shops", "ម្ហូប", "អាហារ"}
        if set(keys) - generic:
            # A venue price cannot substantiate the price of a specific dish.
            budget_keys = keys
            out["dish_budget"] = price_ceiling(flt)
            has_menu = match_mask & out["menu"].ne("").to_numpy()
            out["price_usd"] = np.nan
            out.loc[has_menu, "price_usd"] = out.loc[has_menu, "menu"].map(lambda menu: dish_menu_price(menu, keys))
    unverified = []
    keep = apply_filters(out, flt, now, match_mask, unverified)
    if text:                                   # never pad with places that do not match: none left (a dish we do not
        keep &= match_mask                     # have, "martian soup", or nothing "under $3") = an honest "no match"
    fused = len(lists) > 1 and keep.any()
    if fused:
        out["fused"] = rrf_order(lists, weights, keep)
    out = out[keep].sort_values("final", ascending=False, kind="stable")
    if text and len(out):                      # the question names one place (or a chain): only that place
        named = named_place_mask(text, out["name"].head(1000).astype(str), query)
        if named.any():
            out = out.head(1000)[named]
            flt["named_place"] = True
            fused = False                      # a name is found by its own words, not by other wordings
    rerank_n = max(RERANK_TOP, k)
    if fused:
        method += " + fusion(" + ", ".join(["query"] + used) + ")"
        if RERANK_MODEL and FUSION_AS_CANDIDATES and not flt.get("near"):
            # the wordings only add candidates: the reranker reads the question's own best places and the merged list's
            # best places together and orders them itself (the merge alone moved good places out, see config)
            head = list(dict.fromkeys(list(out["id"].head(rerank_n)) +
                                      list(out.sort_values("fused", ascending=False, kind="stable")["id"].head(rerank_n))))
            first = out["id"].isin(head).to_numpy()
            out = pd.concat([out[first], out[~first]])
            rerank_n = len(head)
        else:
            out = out.sort_values("fused", ascending=False, kind="stable")
    if flt.get("near") and user_loc and len(out):      # "near me" / "near X": closest of the clearly relevant places first
        pool = out[out["final"] >= 0.7 * out["final"].iloc[0]].head(NEAR_POOL)
        out = pool.sort_values("distance_km", kind="stable")
    reranked = False
    if RERANK_MODEL and text and len(out) > 1 and not flt.get("near"):    # optional: a cross-encoder orders the best
        # places; not for "near me" / "near X": those promise the closest first (it scored higher on them, but a
        # relevance order breaks that promise: tests/test_chatbot.py::test_near_me_with_location_sorts_by_distance)
        try:
            out = rerank_head(text, out, rerank_n)
            reranked = True
        except Exception as e:                           # model missing or offline: keep the hybrid order
            log.warning("reranker failed (%s): continuing without it", e)
    matched_count = len(out)
    out = out.head(k).reset_index(drop=True)
    out.attrs.update(budget_keys=budget_keys, matched_count=matched_count, filters=flt, method=method, query_text=text, unverified=unverified, fused=used if fused else [],
                     reranked=reranked, n_match=int(match_mask.sum()) if text else None)
    return out


# A search that finds nothing is tried again before saying so (corrective retrieval). The conditions are dropped one
# by one, the softest first: whether it is open now, then the price and the rating. Where it is (a khan or city the
# user named) is never dropped: "lok lak in Toul Kork" with none there stays an honest "nothing in Toul Kork", whose
# reply offers the search without the district (tests/test_chatbot.py::test_a_filter_never_leaves_places_without_the_dish).
RELAX_ORDER = ["open_now", "open_late", "max_price", "min_rating"]


def search_with_retry(query, k=TOP_K, user_loc=None, variants=None, hyde=None, now=None) -> pd.DataFrame:
    """hybrid_search, and when it finds nothing:
    1. the words matched no place at all ("noodle soup Khmer style" phrased oddly): another wording from the AI that
       names a dish we know ("kuy teav") is searched with the same conditions (attrs["retried_with"]);
    2. the words matched but the conditions left nothing ("kuy teav open now in Sen Sok" at 3 am): the conditions are
       dropped one at a time in RELAX_ORDER until places are found (attrs["relaxed"] = the dropped ones).
    A question nothing matches even then ("martian soup") stays an honest "no match"."""
    out = hybrid_search(query, k, user_loc, variants=variants, hyde=hyde, now=now)
    if len(out) or not out.attrs.get("query_text"):
        return out
    flt = dict(out.attrs.get("filters", {}))
    if not out.attrs.get("n_match"):                     # 1. the words found nothing: another wording
        for v in variants or []:
            v_text = parse_query_filters(str(v))[0]
            if not v_text or v_text == out.attrs["query_text"] or not set(dish_keys(v_text)[:3]) & DISH_TERMS:
                continue
            again = hybrid_search(v_text, k, user_loc, filters=flt, use_query_filters=True, now=now)
            if len(again):
                log.info("search_with_retry: no match -> another wording found %d places", len(again))
                again.attrs.update(retried_with=v_text, asked_text=out.attrs["query_text"])
                return again
        return out
    dropped = []                                         # 2. the conditions left nothing: drop them one by one
    for key in RELAX_ORDER:
        if flt.get(key) in (None, False):
            continue
        dropped.append(key)
        again = hybrid_search(query, k, user_loc, filters={d: None for d in dropped}, variants=variants, hyde=hyde,
                              now=now)
        if len(again):
            log.info("search_with_retry: nothing with %s -> dropped it", "+".join(dropped))
            again.attrs["relaxed"] = {d: flt[d] for d in dropped}
            return again
    return out


def get_rows(ids) -> pd.DataFrame:
    """Rows for the given ids, in that order (unknown ids are skipped)."""
    known = set(df["id"])
    ids = [i for i in dict.fromkeys(ids) if i in known]
    return df.set_index("id").loc[ids].reset_index()


CLIP_ARCH, CLIP_PRETRAINED = "ViT-B-32", "laion2b_s34b_b79k"
_clip = {}          # model, preprocess, tokenizer (loaded on first use): the photo -> dish check in dishes.py


def load_clip():
    if not _clip:
        import open_clip
        model, _, preprocess = open_clip.create_model_and_transforms(
            CLIP_ARCH, pretrained=CLIP_PRETRAINED, device=DEVICE)
        model.eval()
        _clip.update(model=model, preprocess=preprocess, tokenizer=open_clip.get_tokenizer(CLIP_ARCH))
    return _clip["model"], _clip["preprocess"], _clip["tokenizer"]


def init():
    """Load data/restaurants.csv and build (or refresh) every index. Call once at startup."""
    global df, bm25, BM25_VOCAB, FOOD_VOCAB, inv_index, tfidf_idf, tfidf_doc_norms, embedder, text_col
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from sentence_transformers import SentenceTransformer
    df = clean_df(pd.read_csv(DATA_DIR / "restaurants.csv", dtype={"id": str, "phone_public": str, "price_usd": str}))
    bm25, BM25_VOCAB = build_bm25(df)
    inv_index = build_inverted_index(df)
    tfidf_idf, tfidf_doc_norms = build_tfidf(inv_index, len(df))
    FOOD_VOCAB = build_food_vocab(df)
    embedder = SentenceTransformer(EMBED_MODEL, device=DEVICE)
    client = open_chroma()
    text_col = get_text_collection(client)
    build_text_index(df, text_col)
    log.info("search ready: %d places, device=%s", len(df), DEVICE)
    from . import dishes                 # photo -> dish + recipes (imported here: dishes needs this module loaded)
    dishes.init()
