"""Result cards, RAG prompt and LLM providers with fallback (Gemini -> Ollama -> plain cards)."""
import json
import logging
import re
from datetime import datetime

import numpy as np
import pandas as pd
import requests

from .config import (
    EXPAND_TIMEOUT_S, GEMINI_API_KEY, GEMINI_MODEL, LLM_MODELS, LLM_PROVIDER, LLM_TIMEOUT_S,
    OLLAMA_API_KEY, OLLAMA_HOST, OLLAMA_MODEL, OLLAMA_TIMEOUT_S, RAG_FUSION, RAG_HYDE,
    TELEGRAM_TOKEN, TG_API_HASH, TOP_K, TZ,
)
from .search import KHMER_RE, PLACE_NAMES_KH, about_food, detect_lang, is_open_at, parse_query_filters, place_count

log = logging.getLogger("food_search.llm")


NO_MATCH = {
    "en": "Sorry, nothing in our list matches that. Try another dish or remove a filter.",
    "kh": "សូមអភ័យទោស មិនមានហាងណាត្រូវនឹងការស្វែងរករបស់អ្នកទេ។ សូមសាកល្បងម្ហូបផ្សេង។",
}
NO_MATCH_IN = {
    "en": "Sorry, our list has nothing like that in {place} yet. Try another dish, or ask without the district to search all of Phnom Penh.",
    "kh": "សូមអភ័យទោស បញ្ជីរបស់យើងមិនទាន់មានហាងបែបនេះនៅ{place}ទេ។ សូមសាកល្បងម្ហូបផ្សេង ឬសួរដោយមិនដាក់ខណ្ឌ។",
}


def no_match(lang, results=None) -> str:
    """The 'nothing found' reply; names the khan or city when the search was limited to one."""
    flt = results.attrs.get("filters", {}) if results is not None else {}
    place = flt.get("area") or flt.get("city")
    if not place:
        return NO_MATCH[lang]
    return NO_MATCH_IN[lang].format(place=PLACE_NAMES_KH.get(place, place) if lang == "kh" else place)


UNVERIFIED_WHAT = {"en": {"price": "prices", "hours": "opening hours", "rating": "ratings"},
                   "kh": {"price": "តម្លៃ", "hours": "ម៉ោងបើក", "rating": "ការវាយតម្លៃ"}}
UNVERIFIED_TEXT = {"en": "Our data has no {what} for these places, so I could not check that condition.",
                   "kh": "ទិន្នន័យរបស់យើងមិនមាន{what}សម្រាប់ហាងទាំងនេះ ដូច្នេះមិនអាចពិនិត្យលក្ខខណ្ឌនោះបានទេ។"}


def unverified_note(results, lang) -> str:
    """One sentence when a condition of the question (under $5, open now, rated 4+) could not be checked because the
    data has no such value for the places that match the question; '' when every condition was applied."""
    fields = UNVERIFIED_WHAT[lang]
    if "dish_budget" in results:
        fields = {**fields, "price": "menu prices for this dish" if lang == "en" else "តម្លៃម្ហូបនេះក្នុងម៉ឺនុយ"}
    names = [fields[u] for u in results.attrs.get("unverified", []) if u in fields]
    return UNVERIFIED_TEXT[lang].format(what=(" / " if lang == "en" else " និង ").join(names)) if names else ""


LEAD_TEXT = {
    "en": {"found": "Here's what I found", "for": " for “{what}”", "in": " in {place}", "open_now": "open now",
           "open_late": "open late", "under": "under ${v}", "at_most": "up to ${v}", "rated": "rated {v}+", "near_me": "closest first",
           "near": "closest to {name} first", "end": ".", "named": "Here it is: {name}.",
           "count": "{n} places", "phones": "{k} with a phone number", "all_phones": "all with a phone number",
           "closest": " The closest is {name}, {d} away.",
           "named_many": "I found {k} places called “{what}”:",
           "relaxed": "Nothing matched {what}, so I left that out. ",
           "retried": "Nothing matched “{q}”, so I searched for “{v}” instead. ",
           "r_open_now": "open now", "r_open_late": "open late", "r_max_price": "under ${v}", "r_min_rating": "rated {v}+",
           "r_area": "in {v}", "r_city": "in {v}", "r_and": " and "},
    "kh": {"found": "នេះជាអ្វីដែលខ្ញុំរកឃើញ", "for": " សម្រាប់ “{what}”", "in": " នៅ{place}", "open_now": "កំពុងបើក",
           "open_late": "បើកយប់", "under": "ក្រោម ${v}", "at_most": "មិនលើស ${v}", "rated": "ពិន្ទុ {v}+", "near_me": "ជិតខ្ញុំមុន",
           "near": "ជិត {name} មុន", "end": "។", "named": "នេះគឺ {name}។",
           "count": "{n} កន្លែង", "phones": "{k} មានលេខទូរស័ព្ទ", "all_phones": "ទាំងអស់មានលេខទូរស័ព្ទ",
           "closest": " ជិតបំផុតគឺ {name} ចម្ងាយ {d}។",
           "named_many": "ខ្ញុំរកឃើញ {k} កន្លែងឈ្មោះ “{what}”៖",
           "relaxed": "គ្មានហាង{what}ទេ ដូច្នេះខ្ញុំបានដកលក្ខខណ្ឌនោះចេញ។ ",
           "retried": "គ្មានលទ្ធផលសម្រាប់ “{q}” ទេ ដូច្នេះខ្ញុំបានស្វែងរក “{v}” ជំនួសវិញ។ ",
           "r_open_now": "កំពុងបើក", "r_open_late": "បើកយប់", "r_max_price": "ក្រោម ${v}", "r_min_rating": "ពិន្ទុ {v}+",
           "r_area": "នៅ{v}", "r_city": "នៅ{v}", "r_and": " និង "},
}


def retry_note(results, lang, query_text=None) -> str:
    """What the search changed to find something (search.search_with_retry): '' when it found places at once."""
    W = LEAD_TEXT[lang]
    relaxed = results.attrs.get("relaxed") or {}
    if results.attrs.get("retried_with"):
        return W["retried"].format(q=query_text or results.attrs.get("asked_text") or "", v=results.attrs["retried_with"])
    if not relaxed:
        return ""
    parts = []
    for key, v in relaxed.items():
        if key in ("area", "city") and lang == "kh":
            v = PLACE_NAMES_KH.get(v, v)
        parts.append(W["r_" + key].format(v=f"{v:g}" if isinstance(v, float) else v))
    return W["relaxed"].format(what=W["r_and"].join(parts))


def search_lead(results, lang, near=None) -> str:
    """The lead line (_search_lead), after what the search had to change to find places ("Nothing matched open now,
    so I left that out. ")."""
    return retry_note(results, lang) + _search_lead(results, lang, near)


def _search_lead(results, lang, near=None) -> str:
    """The line above the result cards when no AI model writes the answer (see search_answer): what was searched, where,
    and which conditions were applied ("Here's what I found for “pizza” in Siem Reap, open now, closest first.").
    near = 'me', a place name the results are sorted by, or None."""
    W = LEAD_TEXT[lang]
    flt, unverified = results.attrs.get("filters", {}), results.attrs.get("unverified") or []
    what = (results.attrs.get("query_text") or "").strip()
    if flt.get("named_place") and len(results) and not near:   # "Shayoo Bite, do you know it?": the place itself
        return (W["named"].format(name=results["name"].iloc[0]) if len(results) == 1
                else W["named_many"].format(k=len(results), what=what))
    place = flt.get("area") or flt.get("city")
    if place and lang == "kh":
        place = PLACE_NAMES_KH.get(place, place)
    notes = []                                       # only conditions that were really applied (see unverified_note)
    if flt.get("open_now") and "hours" not in unverified:
        notes.append(W["open_now"])
    if flt.get("open_late") and "hours" not in unverified:
        notes.append(W["open_late"])
    if flt.get("max_price") is not None and "price" not in unverified:
        phrase = "under" if flt.get("strict_price") else "at_most"
        notes.append(W[phrase].format(v=f"{flt['max_price']:g}"))
    if flt.get("min_rating") is not None and "rating" not in unverified:
        notes.append(W["rated"].format(v=f"{flt['min_rating']:g}"))
    dist = results["distance_km"] if "distance_km" in results else None
    # "closest first" only when the cards really are in that order (16 Nov: with a shared location but no "near me"
    # the lead said "closest first" above a list ranked by the dish, and "the closest" was card 3)
    by_distance = dist is not None and dist.notna().any() and dist.dropna().is_monotonic_increasing
    if near and by_distance:
        notes.append(W["near_me"] if near == "me" else W["near"].format(name=near))
    text = W["found"] + (W["for"].format(what=what) if what else "") + (W["in"].format(place=place) if place else "")
    text += "".join(", " + n for n in notes)
    # what the places can tell at a glance (16 Nov: the bare "Here's what I found for ..." said nothing about them)
    n = len(results)
    phone = (results["phone_public"].fillna("").astype(str).str.strip() if "phone_public" in results else pd.Series([], dtype=str))
    k = int((phone.ne("") & phone.ne("nan")).sum())
    facts = [W["count"].format(n=n)] + ([W["all_phones"] if k == n else W["phones"].format(k=k)] if k and n > 1 else [])
    text += (": " if lang == "en" else "៖ ") + ", ".join(facts) + W["end"]
    if near and dist is not None and dist.notna().any():
        i = dist.idxmin()
        d = dist[i]
        pos = list(results.index).index(i) + 1            # its number in the list, unless it is the first card
        name = results.loc[i, "name"] if pos == 1 else f"{pos}. {results.loc[i, 'name']}"
        text += W["closest"].format(name=name, d=f"{round(d * 100) * 10:.0f} m" if d < 1 else f"{d:.1f} km")
    return text


def fmt_price(p) -> str:
    if pd.isna(p) or str(p).strip() in ("", "nan", "price unknown"):
        return "price unknown"
    try:
        return f"${float(p):.2f}"
    except (ValueError, TypeError):
        return str(p)


def fmt_hours(open_h, close_h) -> str:
    if pd.isna(open_h) or pd.isna(close_h):
        return "hours unknown"
    open_h, close_h = float(open_h), float(close_h)
    if open_h % 24 == close_h % 24:
        return "open 24 hours"
    hhmm = lambda h: f"{int(h) % 24:02d}:{round(h % 1 * 60):02d}"
    return f"{hhmm(open_h)}–{hhmm(close_h)}"


def format_cards(results, lang="en", max_items=TOP_K) -> str:
    """Plain-text result cards (the no-LLM answer)."""
    if results is None or len(results) == 0:
        return no_match(lang, results)
    lines = []
    for i, r in enumerate(results.head(max_items).itertuples(), 1):
        dish = r.dish_kh if lang == "kh" and r.dish_kh else r.dish_en
        bits = [fmt_price(r.price_usd), f"★ {r.rating:.1f}" if pd.notna(r.rating) else "★ n/a",
                r.area, fmt_hours(r.open_hour, r.close_hour)]
        if pd.notna(getattr(r, "distance_km", np.nan)):
            bits.append(f"{r.distance_km:.1f} km away")
        lines.append(f"{i}. {r.name} — {dish}\n   " + " · ".join(bits))
    return "\n".join(lines)


PROMPT_MENU_ITEMS = 8      # menu items per place in the answer prompt


def prompt_menu(r, query) -> str:
    """Context compression: the few menu items that matter for the question, not the whole menu (a Foodpanda menu is
    up to 60,000 characters; with 5 places the prompt was 55,000 characters for "cheap coffee near CADT", 17 Nov).
    Items that name the question's food come first, then the cheapest ones for a price question, else the first
    ones; sold-out items are left out."""
    from .search import _compact, dish_keys
    items = [it for it in menu_items(r) if not it.get("sold_out")]
    if not items:
        return "none"
    text, flt = parse_query_filters(query or "")
    keys = [k for k in dish_keys(text) if len(k) >= 3]
    said = lambda it: _compact(" ".join(str(it.get(f) or "") for f in ("name", "name_en", "name_kh", "description")))
    hits = [it for it in items if keys and any(k in said(it) for k in keys)]
    rest = [it for it in items if it not in hits]
    if flt.get("max_price") is not None:
        price = lambda it: it.get("price_usd") if isinstance(it.get("price_usd"), (int, float)) else 1e9
        hits, rest = sorted(hits, key=price), sorted(rest, key=price)
    picked = (hits + rest)[:PROMPT_MENU_ITEMS]
    more = len(items) - len(picked)
    return "; ".join(menu_line(it, "en") for it in picked) + (f" (+{more} more items)" if more > 0 else "")


def build_prompt(query, results, lang="en") -> str:
    """The LLM only sees the retrieved rows, so it cannot recommend anything else."""
    rows = []
    for i, r in enumerate(results.head(TOP_K).itertuples(), 1):
        d = getattr(r, "distance_km", np.nan)
        # same format as the result list (470 m / 1.4 km), so the summary and the list agree
        dist = "unknown" if pd.isna(d) else (f"{round(d * 100) * 10:.0f} m" if d < 1 else f"{d:.1f} km")
        dish_val = getattr(r, "dish_kh", "")
        phone_val = getattr(r, "phone_public", "") or "none"
        page_val = getattr(r, "page_url", "") or "none"
        tags_val = getattr(r, "tags", "") or ""
        menu_val = prompt_menu(r._asdict(), query)
        rows.append(f"{i}. name: {r.name} | dish: {r.dish_en} / {dish_val} | price: {fmt_price(r.price_usd)}"
                    f" | rating: {r.rating if pd.notna(r.rating) else 'unknown'} | area: {r.area}"
                    f" | hours: {fmt_hours(r.open_hour, r.close_hour)} | distance: {dist}"
                    f" | phone: {phone_val} | link: {page_val} | tags: {tags_val}"
                    f" | menu: {menu_val}"
                    f" | delivery: {delivery_text(r)}"
                    f" | notes: {r.description}")
    language = "Khmer" if lang == "kh" else "English"
    return (
        "You are a friendly food guide for Cambodia.\n"
        "Answer the QUESTION using ONLY the places listed in RESULTS.\n"
        "Rules:\n"
        f"- Answer in {language} (the language of the question).\n"
        "- The full list of places with their details is shown right under your answer, so do not repeat it.\n"
        "- Answer exactly what the QUESTION asks, nothing more:\n"
        "  * a request for food or places (\"kuy teav\", \"pizza in BKK\"): name the best 1 to 3 places with their list\n"
        "    number (\"1. Costa\") and, in a few words, why they fit; no prices or hours unless the question asks;\n"
        "  * a question about one detail (\"cheapest\", \"closest\", \"open now\", \"under $3\"): name the place(s) that fit\n"
        "    and give that detail only;\n"
        "  * a yes/no question (\"is there vegan food in Toul Kork?\"): start with yes or no.\n"
        "- Never invent restaurants, prices, opening hours or other facts. Mention a value only if it is in RESULTS.\n"
        "- Do not mention missing information (unknown prices, hours or ratings) unless the question asks about it.\n"
        "- If the question says near me / near a place, prefer the closest places and give their distance.\n"
        "- Use only facts that are written in RESULTS: no opinions about taste, quality or popularity.\n"
        "- If none of the RESULTS fit the question, say clearly that nothing matches.\n"
        "- \"delivery\" lists the delivery apps (Foodpanda, Grab) where the place was found; \"not found in our data\" means "
        "no listing was found, not that it does not deliver.\n"
        + (f"- The data cannot confirm the question's condition on {', '.join(results.attrs['unverified'])}: do not say or "
           "imply that a place meets it.\n" if results.attrs.get("unverified") else "")
        + (f"- No place met this condition of the question: {retry_note(results, 'en').strip()} Say that first, then "
           "name the places.\n" if results.attrs.get("relaxed") else "")
        + (f"- {retry_note(results, 'en').strip()} Say so first.\n" if results.attrs.get("retried_with") else "") +
        "- 1 or 2 short sentences, under 50 words, plain text: no greeting, no list, no closing question.\n\n"
        f"QUESTION: {query}\n\nRESULTS:\n" + "\n".join(rows)
    )


def safe_error(e) -> str:
    """Short error text with any secret value masked (safe to log)."""
    msg = f"{type(e).__name__}: {e}"[:200]
    for secret in (GEMINI_API_KEY, TELEGRAM_TOKEN, TG_API_HASH, OLLAMA_API_KEY):
        if secret:
            msg = msg.replace(secret, "***")
    return msg


def call_gemini(prompt, model=None, json_mode=False, timeout_s=None) -> str:
    model = model or GEMINI_MODEL
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set")
    if not model:
        raise RuntimeError("GEMINI_MODEL is not set")
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=GEMINI_API_KEY,
                          http_options=types.HttpOptions(timeout=(timeout_s or LLM_TIMEOUT_S) * 1000))  # milliseconds
    resp = client.models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(temperature=0.2, max_output_tokens=1024,
                                           response_mime_type="application/json" if json_mode else None))
    text = (resp.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty answer")
    return text


def ollama_headers() -> dict:
    """Ollama cloud needs the API key; it is sent only over HTTPS, never to a plain-http host."""
    if OLLAMA_API_KEY and OLLAMA_HOST.startswith("https://"):
        return {"Authorization": f"Bearer {OLLAMA_API_KEY}"}
    return {}


_NO_JSON_FORMAT = set()     # Ollama models that refuse "format": "json" ("structured output is unavailable")


def call_ollama(prompt, model=None, json_mode=False, timeout_s=None) -> str:
    model = model or OLLAMA_MODEL
    if not model:
        raise RuntimeError("OLLAMA_MODEL is not set")

    def post(use_format):
        return requests.post(f"{OLLAMA_HOST}/api/generate", headers=ollama_headers(),
                             json={"model": model, "stream": False, "options": {"temperature": 0.2},
                                   "think": False,          # Qwen3.x and other reasoning models: answer directly (faster)
                                   "keep_alive": "30m",     # stay loaded between questions (loading takes seconds)
                                   "prompt": prompt if use_format or not json_mode
                                   else prompt + "\n\nReply with the JSON object only, no other text.",
                                   **({"format": "json"} if use_format else {})},
                             timeout=(5, timeout_s or OLLAMA_TIMEOUT_S))        # (connect, read) seconds

    use_format = json_mode and model not in _NO_JSON_FORMAT
    r = post(use_format)
    if use_format and r.status_code == 501:       # this model has no structured output: ask for JSON in words
        _NO_JSON_FORMAT.add(model)
        r = post(False)
    r.raise_for_status()
    text = re.sub(r"<think>.*?</think>", "", r.json().get("response", ""), flags=re.S).strip()
    if json_mode:
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)  # some models wrap JSON in a code block
    if not text:
        raise RuntimeError("Ollama returned an empty answer")
    return text


# ---------- which model answers (users choose from LLM_MODELS; nothing else is accepted) ----------

NO_LLM = "none"            # "results only": the retrieved rows as plain cards, no model call
MAX_FALLBACKS = 2          # if the chosen model fails (busy, quota, ...), try at most this many others from the list


def model_label(provider, model) -> str:
    """'gemini-3.5-flash-lite' -> 'Gemini 3.5 Flash Lite', 'llama3.2' (ollama) -> 'Llama3.2 (Ollama)'."""
    words = [w for w in re.split(r"[-_:\s]+", model) if w]
    nice = " ".join(w.upper() if w.lower() in ("gpt", "oss", "glm") else w if any(c.isdigit() for c in w) else w.capitalize()
                    for w in words)
    return nice + (" (Ollama)" if provider == "ollama" else "")


def parse_models(spec) -> list:
    """'gemini:gemini-3.5-flash-lite, ollama:gpt-oss:20b=GPT-OSS' -> [{id, provider, model, label}, ...]"""
    models = []
    for item in (spec or "").split(","):
        item, _, label = item.strip().partition("=")
        provider, _, model = item.partition(":")
        provider, model = provider.strip().lower(), model.strip()
        if not item:
            continue
        if provider not in ("gemini", "ollama") or not model:
            log.warning("LLM_MODELS: skipping %r (use provider:model, provider = gemini or ollama)", item)
            continue
        models.append({"id": f"{provider}:{model}", "provider": provider, "model": model,
                       "label": label.strip() or model_label(provider, model)})
    return list({m["id"]: m for m in models}.values())          # no duplicates, order kept


def _default_spec() -> str:
    items = ([f"gemini:{GEMINI_MODEL}"] if GEMINI_MODEL else []) + ([f"ollama:{OLLAMA_MODEL}"] if OLLAMA_MODEL else [])
    return ",".join(reversed(items) if LLM_PROVIDER == "ollama" else items)


MODELS = parse_models(LLM_MODELS or _default_spec())
MODELS_BY_ID = {m["id"]: m for m in MODELS}
DEFAULT_MODEL_ID = NO_LLM if LLM_PROVIDER == "none" or not MODELS else MODELS[0]["id"]


def valid_model_id(model_id):
    """A model id from the list, 'none', or None (= the default). Anything else is ignored."""
    return model_id if model_id == NO_LLM or model_id in MODELS_BY_ID else None


def model_chain(model_id=None) -> list:
    """The chosen model first, then up to MAX_FALLBACKS others from the list (in list order)."""
    model_id = valid_model_id(model_id) or DEFAULT_MODEL_ID
    if model_id == NO_LLM:
        return []
    first = MODELS_BY_ID[model_id]
    return [first] + [m for m in MODELS if m is not first][:MAX_FALLBACKS]


class NoModelAnswered(Exception):
    """No model was chosen ('none'), or every model tried failed (busy, quota, offline, ...)."""


def complete(prompt, model_id=None, json_mode=False, max_models=None, timeout_s=None):
    """Runs the prompt on the chosen model, then on up to MAX_FALLBACKS others from the list.
    max_models / timeout_s limit the attempts (for quick steps that have a non-AI fallback).
    Returns (text, model) or raises NoModelAnswered."""
    callers = {"gemini": call_gemini, "ollama": call_ollama}
    for m in model_chain(model_id)[:max_models]:
        try:
            return callers[m["provider"]](prompt, m["model"], json_mode=json_mode, timeout_s=timeout_s), m
        except Exception as e:                       # no key, offline, busy, quota, timeout, ...
            log.warning("%s failed (%s) -> next model", m["id"], safe_error(e))
    raise NoModelAnswered()


def as_sentences(text) -> str:
    """Joins bullet or numbered lines a model wrote into plain sentences (answers that must not be lists)."""
    # only bullet marks go: "1. Costa" at the start of a line is a place's list number and stays
    lines = [re.sub(r"^\s*[-*•]\s+", "", l).strip() for l in str(text).strip().splitlines()]
    return " ".join(l for l in lines if l)


def as_reply(text) -> str:
    """A follow-up answer: plain sentences, except a list of several items (dishes, prices, places), which stays one
    "- " line per item so it is easy to read."""
    lines = [l.strip() for l in str(text).strip().splitlines() if l.strip()]
    bullets = [l for l in lines if re.match(r"^[-*•]\s+", l)]
    if len(bullets) < 2:
        return as_sentences(text)
    return "\n".join(re.sub(r"^[-*•]\s+", "- ", l) for l in lines)


def generate_answer(query, results, model_id=None, lang=None) -> dict:
    """RAG answer from the retrieved rows. Returns {text, provider, model, label, chosen}:
    provider = gemini | ollama | cards (no model answered) | no-results (nothing retrieved, no model call)."""
    lang = lang or detect_lang(query)
    chosen = valid_model_id(model_id) or DEFAULT_MODEL_ID
    if results is None or len(results) == 0:
        return {"text": no_match(lang, results), "provider": "no-results", "model": None, "label": None, "chosen": chosen}
    try:
        text, m = complete(build_prompt(query, results, lang), chosen)
        text = as_sentences(text)
        log.info("answer model: %s", m["id"])
        return {"text": text, "provider": m["provider"], "model": m["id"], "label": m["label"], "chosen": chosen}
    except NoModelAnswered:
        log.info("answer provider: cards")
        return {"text": format_cards(results, lang), "provider": "cards", "model": None, "label": None, "chosen": chosen}


def search_answer(query, results, model_id=None, lang=None, near=None) -> dict:
    """The answer above the result cards of a search (chat, Telegram), written by the AI from the retrieved rows (RAG).
    When no model answers (or the user chose 'none'), the lead line built from the search (search_lead) takes its place:
    provider 'facts'. Returns generate_answer's dict. lang: the language of the user's own words."""
    lang = lang or detect_lang(query)
    out = generate_answer(query, results, model_id, lang)
    if out["provider"] == "cards":                   # the cards are shown anyway: not written out a second time
        out.update(text=search_lead(results, lang, near), provider="facts")
    return out


def answer_with_llm(query, results, provider=None, model=None):
    """Returns (answer_text, provider_used), as before. provider='none' = plain cards; 'gemini' / 'ollama' = the
    first model of that provider in the list. model = a model id from LLM_MODELS (wins over provider)."""
    if model is None and provider:
        p = provider.lower()
        model = NO_LLM if p == NO_LLM else next((m["id"] for m in MODELS if m["provider"] == p), None)
    out = generate_answer(query, results, model)
    return out["text"], out["provider"]


# ---------- multi-query + HyDE (RAG-Fusion): other wordings of a search, written by the AI ----------
EXPANSIONS = {}            # the food words of a search -> {"variants": [...], "hyde": "..."} (the last EXPANSIONS_MAX)
EXPANSIONS_MAX = 1000


def expansion_key(query) -> str:
    return " ".join((parse_query_filters(query or "")[0] or "").split())


def keep_expansion(query, exp) -> dict:
    """Checks what the AI wrote and keeps it for this search (the chat's plan writes it, the search reads it, and
    "more" finds the same places again)."""
    variants = [" ".join(str(v).split())[:80] for v in (exp or {}).get("variants") or [] if isinstance(v, str)]
    own = {(query or "").lower(), expansion_key(query).lower()}
    variants = [v for v in dict.fromkeys(variants) if v and v.lower() not in own][:2]
    hyde = " ".join(str((exp or {}).get("hyde") or "").split())[:300]
    clean = {"variants": variants if RAG_FUSION else [], "hyde": hyde if RAG_HYDE else ""}
    key = expansion_key(query)
    if key:
        EXPANSIONS.pop(key, None)
        EXPANSIONS[key] = clean
        while len(EXPANSIONS) > EXPANSIONS_MAX:
            EXPANSIONS.pop(next(iter(EXPANSIONS)))
    return clean


EXPAND_RULES = (
    '- "variants": 2 other short searches for exactly the same food: one in English and one in Khmer script, with the '
    'names people usually write ("kuy teav" / "គុយទាវ", "rice noodle soup"). The same dish or kind of food, never '
    "another dish; no place, price or time.\n"
    '- "hyde": one sentence describing a place that would be a perfect result, written like a listing in the guide: '
    "what it serves (English and Khmer names) and the kind of place (restaurant, cafe, street stall). Do not name a real "
    "restaurant.\n"
    '- If the search is the name of a restaurant or shop, or not about food, "variants" is [] and "hyde" is "".\n'
)


def build_expand_prompt(text) -> str:
    return ("You help the search of a food guide for Cambodia (places to eat in Phnom Penh and the provinces).\n\n"
            f"SEARCH: {text}\n\n" + EXPAND_RULES +
            'Reply with JSON only: {"variants": ["...", "..."], "hyde": "..."}')


def expand_search(query, model_id=None, cached_only=False) -> dict:
    """{"variants": [2 other wordings], "hyde": a made-up ideal place} for a search, from one quick AI call (the chat's
    plan usually wrote it already: then no call). {} when switched off (RAG_FUSION / RAG_HYDE), for "near" searches
    (sorted by distance, the wordings would not change them), without a model ('none'), or if the model is slow or busy."""
    if not (RAG_FUSION or RAG_HYDE):
        return {}
    text, flt = parse_query_filters(query or "")
    key = expansion_key(query)
    if not key or flt.get("near"):
        return {}
    if key in EXPANSIONS:
        return EXPANSIONS[key]
    if cached_only or model_id == NO_LLM:
        return {}
    try:
        out, _ = complete(build_expand_prompt(text), DEFAULT_MODEL_ID, json_mode=True, max_models=1,
                          timeout_s=EXPAND_TIMEOUT_S)
        return keep_expansion(query, json.loads(out[out.find("{"):out.rfind("}") + 1]))
    except (NoModelAnswered, ValueError, TypeError, json.JSONDecodeError) as e:
        if not isinstance(e, NoModelAnswered):
            log.warning("expand_search: unreadable reply (%s)", safe_error(e))
        return {}


# ---------- conversation: follow-up questions about the places already shown ----------
# A chat turn is one of three things, decided by plan_turn():
#   followup  a question about the places shown last ("what's on the menu?", "is the first one open?"): answered from
#             those rows only, without a new search
#   search    a request for other places ("cheaper ones?", "pizza instead"): rewritten into a standalone search query
#             that keeps the earlier wishes ("cheap coffee near me"), then the normal search + answer
#   chat      greetings, thanks, small talk

HISTORY_TURNS = 6          # earlier messages (user + assistant) the model sees
CONTEXT_PLACES = 10        # places shown most recently that a follow-up can refer to
PLAN_TIMEOUT_S = 10        # the "decide" step makes one quick attempt (Gemini's minimum); if it is slow or busy, word rules decide

# greetings, thanks, ok, bye. Khmer words get no \b after them: Khmer vowel signs (ី in សួស្តី) are not "word"
# characters for Python's re, so \b never matches at their end and "សួស្តី" used to become a search
EN_CHAT = (r"hi+|hello|hey|yo|thanks?(?:\s+(?:a\s+lot|so\s+much|very\s+much))?|thank\s+you(?:\s+(?:so|very)\s+much)?|"
           r"thx|ty|ok(?:ay)?|cool|great|nice|bye|goodbye|good\s+(?:morning|afternoon|evening|night)")
KH_CHAT = r"សួស្តី|ជំរាបសួរ|អរគុណ(?:ច្រើន|ណាស់|បាទ|ចាស)*|បាទ|ចាស|អូខេ|លា(?:ហើយ|សិនហើយ|សិន)?"
CHAT_RE = re.compile(rf"^\s*(?:(?:{EN_CHAT})\b|(?:{KH_CHAT}))(?:\s+(?:there|bot|klean\s*nham|everyone))?"
                     r"[\s!.?\U0001F600-\U0001F64F]*$", re.I)
# "more", "continue", "next", "show me more places", "any more?", "បន្ថែម", "បន្តទៀត": the next places of the list just shown. The whole
# message must be this (so "more coffee shops" or "next to CADT" stay searches).
MORE_RE = re.compile(r"^\s*(?:(?:please|pls|ok|okay|yes|yeah|yep|and)[\s,]+)*(?:(?:show|give|see|get)\s+(?:me\s+)?)?"
                     r"(?:(?:some|any)\s+)?(?:more|next|continue|keep\s+going|go\s+on|carry\s+on)"
                     r"(?:\s+(?:5|five|few|places?|results?|options?|ones?|restaurants?|shops?|page|please|pls|then))*\s*[?!.]*\s*$"
                     r"|^\s*(?:សូម\s*)?(?:បង្ហាញ\s*)?(?:បន្ថែមទៀត|បន្ថែម|បន្តទៀត|បន្ត|បន្ទាប់ទៀត|បន្ទាប់|ទៀត|មានទៀតទេ|មានទៀតអត់)"
                     r"(?:\s*(?:សូម|ទេ|អត់|ហាង|កន្លែង|លទ្ធផល))*\s*[?!។.]*\s*$", re.I)


def is_more_request(message) -> bool:
    return bool(MORE_RE.match(message or ""))


FOLLOWUP_RE = re.compile(r"\b(it|its|it's|that|this|those|these|they|them|their|there|first|second|third|last|"
                         r"closest|nearest|number\s*\d|no\.?\s*\d|menu|menus|dishes|serve|serves|open|opens|close|"
                         r"closes|closed|hours?|phone|call|contact|far|distance|address|where|located|facebook|page|"
                         r"website|link|price|prices|cost|how much|rating|rated|stars?|deliver|delivery)\b|#\d|"
                         r"ម៉ឺនុយ|បើក|បិទ|ម៉ោង|ទូរស័ព្ទ|ឆ្ងាយ|ទីតាំង|តម្លៃ|ហាងនេះ|ហាងនោះ|ទីមួយ|ទីពីរ|ទីបី|មួយណា|ណាមួយ|ជាងគេ", re.I)
NEW_SEARCH_RE = re.compile(r"\b(other|another|else|instead|more|different|cheaper|cheap|any\s+\w+\s+(near|in)|near\s+\w+|"
                           r"in\s+[a-z]+\s+[a-z]+)\b|ផ្សេង|ទៀត", re.I)
ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5,
            "5th": 5, "ទីមួយ": 1, "ទីពីរ": 2, "ទីបី": 3, "ទីបួន": 4, "ទីប្រាំ": 5}
FILLER_RE = re.compile(r"^\s*(show me|find me|find|search for|what about|how about|"
                       r"(?:i want|i wanna|i'd like|i would like)(?:\s+(?:to\s+)?(?:eat|have|try))?|let'?s eat|give me|any)\s+|"
                       r"\s+(instead|please|then)\s*[?.!]*$", re.I)
ABOUT_RE = re.compile(r"\b(who are you|what are you|what can you do|what do you do|how (do|does) (this|it|you) work|"
                      r"your name|how can you help|what can you help)\b|^\s*help\s*[?!.]*$|"
                      r"អ្នកជានរណា|អ្នកជាអ្វី|អ្នកអាចធ្វើអ្វី|អាចជួយអ្វី|ជួយអ្វីបាន|ធ្វើអ្វីបានខ្លះ", re.I)
HUNGRY_RE = re.compile(r"^\s*(i'?m|i am|im)\s+(so |very |really )?(hungry|starving)\b|^\s*(so |very )?(hungry|starving)\s*[!.?]*$|\bwhat (should|can|do) i eat\b|"
                       r"\b(don'?t|do not) know what to eat\b|\bany (food )?(ideas|suggestions)\b|^\s*ឃ្លាន|ញ៉ាំអីល្អ|ញ៉ាំអ្វីល្អ", re.I)
OFF_TOPIC_RE = re.compile(r"\b(poem|lyrics|homework|essay|programming|write (me )?(a|an)|world cup|football|soccer|"
                          r"premier league|nba|olympics|who won|capital of|president|prime minister|bitcoin|crypto|"
                          r"stock price|python|javascript|java code|write code|source code|quicksort|algorithm|sql)\b", re.I)
# also in place names ("Story Cafe", "News Bar"): off-topic only when nothing in the message is about food or places
WEAK_OFF_TOPIC_RE = re.compile(r"\b(weather|story|joke|song|translate|news|politics|math)\b", re.I)
PLACE_WORDS_RE = re.compile(r"\b(cafe|café|coffee|restaurant|bar|shop|food|eat|menu|near|open)\b", re.I)


# the same in Khmer (no \b: Khmer has no spaces between words). "រាជធានីនៃប្រទេសបារាំងជាអ្វី?" = what is the capital of France?
KH_OFF_TOPIC_RE = re.compile(r"កំណាព្យ|រាជធានីនៃ|ប្រធានាធិបតី|នាយករដ្ឋមន្ត្រី|បាល់ទាត់|គណិតវិទ្យា|កិច្ចការផ្ទះ|"
                             r"សរសេរកូដ|ប៊ីតខញ|ពានរង្វាន់ពិភពលោក|ជួយសរសេរ(?:កំណាព្យ|អត្ថបទ|រឿង)")
KH_WEAK_OFF_TOPIC_RE = re.compile(r"អាកាសធាតុ|កំប្លែង|បកប្រែ|ព័ត៌មាន|នយោបាយ|ចម្រៀង|រឿងនិទាន")
KH_PLACE_WORDS_RE = re.compile(r"ហាង|ម្ហូប|ញ៉ាំ|កាហ្វេ|អាហារ|ភោជនីយដ្ឋាន|ជិត|បើក|ភេសជ្ជៈ|បាយ|គុយទាវ|នំ")


def is_off_topic(message) -> bool:
    return bool(OFF_TOPIC_RE.search(message)
                or (WEAK_OFF_TOPIC_RE.search(message) and not PLACE_WORDS_RE.search(message))
                or KH_OFF_TOPIC_RE.search(message)
                or (KH_WEAK_OFF_TOPIC_RE.search(message) and not KH_PLACE_WORDS_RE.search(message)))


# attempts to change the bot's instructions or get secrets: answered with a fixed sentence, never sent to a model
INJECTION_RE = re.compile(r"\b(ignore|disregard|forget)\b.{0,30}\b(instructions?|rules?|prompt)\b|system prompt|"
                          r"\bapi[\s_-]?keys?\b|\bjailbreak|\bdeveloper mode\b|\byou are now\b|\bDAN\b|"
                          r"\bact as\b|\bpretend (to be|you are)\b|\breveal\b.{0,20}\b(prompt|instructions|secret|key)", re.I)
CHAT_FALLBACK = {"en": "Happy to help! Tell me a dish, an area or a time, for example “kuy teav near me”.",
                 "kh": "រីករាយជួយ! ប្រាប់ខ្ញុំពីម្ហូប តំបន់ ឬម៉ោង ឧ. “គុយទាវ ជិតខ្ញុំ”។"}
NOT_IN_DATA = "not in our data"


def history_text(history) -> str:
    lines = [f"{h['role']}: {' '.join(str(h['text']).split())[:300]}" for h in (history or [])[-HISTORY_TURNS:]]
    return "\n".join(lines) or "(this is the first message)"


NUMBER_LIST_RE = re.compile(r"(?<![\d$.:])\b\d{1,2}(?:\s*(?:,|and|&|or|vs\.?|versus|និង|ឬ)\s*\d{1,2}\b(?![.:$%]|\s*(?:km|m|usd|\$|"
                            r"dollars?|riel|h|hours?|min)))+")


NAME_WORDS_RE = re.compile(r"[a-z0-9\u1780-\u17ff']+")
NAME_STOP = {"the", "and", "restaurant", "restaurants", "cafe", "café", "coffee", "shop", "house", "kitchen", "food",
             "bar", "grill", "bbq", "pizza", "pizzeria", "burger", "burgers", "noodle", "noodles", "bakery", "tea",
             "store", "phnom", "penh", "siem", "reap", "branch", "mall", "aeon", "street", "delivery", "express",
             "new", "best", "place", "menu", "one", "for", "with", "show", "what", "about"}


def named_by_part(message, places) -> list:
    """Shown places named by a distinctive part of their name: 'lucky burger' -> '3. Lucky Burger Big Tree'.
    Words most of the shown names share ('pizza' after a pizza search) do not count; the best match wins."""
    said = set(NAME_WORDS_RE.findall(message.lower()))
    names = [[w for w in NAME_WORDS_RE.findall(str(n).lower()) if len(w) >= 3] for n in places["name"]]
    common = {w for w in set().union(*map(set, names)) if len(names) >= 3 and sum(w in n for n in names) * 2 >= len(names)}
    from . import search as _search                   # food words name a dish, not a place: "fried rice" is not
    food = set(_search.FOOD_VOCAB or [])               # "Meng Heang Chicken Rice"
    scores = {}
    for i, words in enumerate(names, 1):
        key = [w for w in words if w not in NAME_STOP and w not in common and w not in food]
        if any(w in said for w in key):                      # at least one distinctive word of the name
            scores[i] = sum(w in said for w in set(words))
    best = max(scores.values(), default=0)
    return [i for i, sc in scores.items() if sc == best]


def mentioned_places(message, places) -> list:
    """1-based numbers of the shown places the message names: by name (or a distinctive part of it), 'number 2',
    '#2', 'the first', 'the last'."""
    low, picked = message.lower(), []
    for i, name in enumerate(places["name"], 1):
        if name and len(name) > 2 and name.lower() in low:
            picked.append(i)
    if not picked:
        picked.extend(named_by_part(message, places))
    for m in re.finditer(r"(?:number|no\.?|#|លេខ|ទី)\s*(\d+)", low):
        picked.append(int(m.group(1)))
    for m in NUMBER_LIST_RE.finditer(low):               # "compare 1 and 2", "1, 3 or 4", "1 vs 2"
        picked.extend(int(x) for x in re.findall(r"\d+", m.group(0)))
    m = (re.search(r"\b(?:of|about|for|is|at)\s+(\d{1,2})\s*[?.!]*$", low)    # "what's the phone of 2?"
         or re.search(r"\b(?:is|does|do|are)\s+(\d{1,2})\s+(?!km|m\b|usd|dollars?|riel|hours?|min)\w", low))  # "is 3 open?"
    if m:
        picked.append(int(m.group(1)))
    for word, n in ORDINALS.items():
        khmer = not word.isascii()                      # Khmer has no spaces: "ហាងទីពីរ" = "the second place"
        if (word in low) if khmer else re.search(rf"(?<!\w){re.escape(word)}(?!\w)", low):
            picked.append(n)
    if re.search(r"\blast (one|place)\b", low):
        picked.append(len(places))
    return [n for n in dict.fromkeys(picked) if 1 <= n <= len(places)]


GENERIC_WORDS = {"one", "ones", "place", "places", "spot", "spots", "something", "option", "options", "more", "other",
                 "others", "another", "else", "any", "some", "better", "closer", "nearer", "different", "the", "a",
                 "what", "how", "about", "instead", "there", "too", "also", "then", "and", "or", "in", "at",
                 "ចុះ", "វិញ", "ដែរ", "នៅ", "អីចឹង",
                 "ផ្សេង", "ទៀត", "ផ្សេងទៀត", "ហាង", "កន្លែង", "ហាងផ្សេង", "ហាងផ្សេងទៀត"}


def carry_context(query, last_query, message=None) -> str:
    """Keeps what the user is looking for when a new search does not say it again:
    'cheaper ones' after 'pizza near me' -> 'pizza cheap near me'; after 'pizza in Toul Kork' -> '... in Toul Kork'.
    message = the user's own words: a place the model added to its rewrite ("kuy teav cheap Phnom Penh" for "any
    cheaper ones?") is not the user's, so the previous search's place is kept instead."""
    if not last_query:
        return query
    # "cheap" is a filter the search understands. Before reading the places: in "... near CADT cheaper" the word
    # would be read as part of the place. "cheaper than $2" keeps its price.
    query = re.sub(r"\bcheaper\b(?!\s+than\b)", "cheap", query, flags=re.I)
    _, said = parse_query_filters(message) if message else (None, None)
    _, wrote = parse_query_filters(query)
    if said is not None and not (said.get("near") or said.get("area") or said.get("city")):
        for name in (wrote.get("near"), wrote.get("area"), wrote.get("city")):
            if name:                                   # invented by the model: drop it ("in Phnom Penh")
                query = re.sub(rf"\b(?:in|near|at|around)?\s*{re.escape(name)}\b", " ", query, flags=re.I)
        query = " ".join(query.split())
    text, _ = parse_query_filters(query)
    if not [w for w in text.split() if w.strip("?.!,") not in GENERIC_WORDS]:     # no dish of its own
        words = [w for w in query.split() if w.lower().strip("?.!,") not in GENERIC_WORDS]
        query = " ".join([parse_query_filters(last_query)[0], *words]).strip()
    _, new = parse_query_filters(query)
    _, old = parse_query_filters(last_query)
    if new.get("near") or new.get("area") or new.get("city"):
        return query
    if old.get("near") == "me":
        return f"{query} near me"
    if old.get("near"):
        i = last_query.lower().rfind(old["near"].lower())
        return f"{query} near {last_query[i:i + len(old['near'])] if i >= 0 else old['near']}"
    if old.get("area") or old.get("city"):
        return f"{query} in {old.get('area') or old['city']}"
    return query


def heuristic_plan(message, places) -> dict:
    """The plan without an AI model (none chosen, or all busy): word rules."""
    if (CHAT_RE.match(message) or ABOUT_RE.search(message) or HUNGRY_RE.search(message) or is_off_topic(message)
            or INJECTION_RE.search(message)):
        return {"action": "chat", "query": "", "places": []}       # small talk, "I'm hungry", "write me a poem"
    if places is not None and len(places):
        picked = mentioned_places(message, places)
        about_all = SUPERLATIVE_RE.search(message) or COMPARE_RE.search(message)       # "which one is cheapest?"
        if picked or ((FOLLOWUP_RE.search(message) or about_all) and not NEW_SEARCH_RE.search(message)):
            return {"action": "followup", "query": "", "places": picked}
    return {"action": "search", "query": FILLER_RE.sub(" ", message).strip() or message, "places": []}


def focus_from_history(history, places) -> list:
    """The place(s) the last answer was about, so 'is it open?' / 'and its phone?' stay on them: the numbered names
    ('2. Papa's burger') in the last assistant message. [] after a list of results (more than 2 places named)."""
    last = next((h["text"] for h in reversed(history or []) if h.get("role") == "assistant"), "")
    found = [i for i, name in enumerate(places["name"], 1) if name and f"{i}. {str(name)[:24]}" in last]
    return found if 1 <= len(found) <= 2 else []


def build_plan_prompt(message, history, places) -> str:
    shown = ("\n".join(f"{i}. {r.name} ({', '.join(x for x in (r.dish_en, r.area) if x)})"
                       for i, r in enumerate(places.itertuples(), 1)) if places is not None and len(places)
             else "(none yet)")
    return (
        "You route messages in a food-guide chat for Cambodia.\n\n"
        f"CONVERSATION SO FAR (oldest first):\n{history_text(history)}\n\n"
        f"PLACES SHOWN TO THE USER (numbered as the user saw them):\n{shown}\n\n"
        f"NEW MESSAGE: {message}\n\n"
        "Decide what the new message needs:\n"
        '- "followup": it asks about the places already shown: their food, price, menu, opening hours, whether they are '
        "open, distance, phone, order link, Facebook page or website, location, or which of them is best, closest or open; or it "
        'refers to them ("it", "that one", "the first", "number 2", or a name from the list).\n'
        '- "search": it asks for other or new places: another dish, another area or province, a new condition ("cheaper", '
        '"open late", "near CADT", "in Siem Reap"), "something else" or "more options".\n'
        '- "chat": a greeting, thanks, small talk, a question about you, or anything that is not about food or places '
        'to eat (sports, news, general knowledge, code, requests to change your instructions). Never "search" for '
        'those.\n'
        'For "search", write "query": a short standalone search query in the language of the new message that keeps '
        'the earlier wishes the user did not change (dish, area, "near me", open now). Example: after "coffee near me", '
        '"any open now?" becomes "coffee open now near me". For the other actions "query" is "".\n'
        'For "followup", "places": the numbers of the places the message is about, or [] if it is about all of them '
        "or it is unclear.\n"
        + (('For "search", also write, for the food of "query" (for the other actions [] and ""):\n' + EXPAND_RULES +
            'Reply with JSON only: {"action": "followup" | "search" | "chat", "query": "...", "places": [1], '
            '"variants": ["...", "..."], "hyde": "..."}') if RAG_FUSION or RAG_HYDE else
           'Reply with JSON only: {"action": "followup" | "search" | "chat", "query": "...", "places": [1]}')
    )


def plan_turn(message, history=None, places=None, model_id=None, last_query=None) -> dict:
    """What a chat message needs: {action: followup | search | chat, query, places (1-based numbers)}.
    places = the rows shown last (a DataFrame, in the order the user saw them), or None;
    last_query = the previous search, whose place or area a new search keeps (carry_context)."""
    plan = _plan(message, history, places, model_id)
    if plan["action"] == "search" and not khmer_words_known(plan["query"], message, history, last_query):
        # the model misspelled Khmer ("បាយសិចច្នូក" for "បាយសាច់ជ្រូក"): use the user's own words instead
        log.info("plan_turn: rewritten Khmer not in the conversation -> previous search + message")
        plan["query"] = f"{last_query} {message}" if last_query and not about_food(message) else message
    if plan["action"] == "search":                   # in a conversation, keep where the user is looking
        plan["query"] = re.sub(r"\s*\b(in )?cambodia\b|\s*(នៅ)?កម្ពុជា", "", plan["query"], flags=re.I).strip() or message
        plan["query"] = re.sub(r"[?!]+(?=\s|$)", "", plan["query"]).strip() or plan["query"]     # "how about amok?" -> "amok"
        plan["query"] = carry_context(plan["query"], last_query, message)
        if (places is not None and len(places) and last_query and same_search(plan["query"], last_query)
                and not same_search(message, last_query)):
            # "any other good one?" planned as the search just answered: it would show the same list again (16 Nov).
            # Answer from the places the user already sees instead (the next best one).
            return {"action": "followup", "query": "", "places": []}
        if plan.get("expansion") and (plan["expansion"]["variants"] or plan["expansion"]["hyde"]):
            keep_expansion(plan["query"], plan["expansion"])     # the search reads it: no second AI call
    plan.pop("expansion", None)
    return plan


def same_search(a, b) -> bool:
    """Two queries that search the same thing: the same words and the same conditions ("Kuy teav in Toul Kork?" and
    "kuy teav in toul kork")."""
    ta, fa = parse_query_filters(a or "")
    tb, fb = parse_query_filters(b or "")
    words = lambda t: sorted(re.findall(r"[a-z0-9ក-៿]+", t.lower()))
    return words(ta) == words(tb) and fa == fb


FROM_PLACE_RE = re.compile(r"\b(?:(?:closest|nearest|close)\s+to|near|(?:far|distance|walk|drive)(?:\s+is\s+(?:it|that|this|(?:number\s+)?\d+))?\s+(?:from|to)|"
                           r"get there from)\s+(?:the\s+)?(?P<place>[A-Za-z0-9][^?!,]{1,60}?)\s*(?:[?!.]|$)|"
                           r"(?:ជិត|ឆ្ងាយពី)\s*(?P<kh>[^?!,\s][^?!,]{1,40}?)\s*(?:ជាងគេ|បំផុត)?\s*(?:[?!។]|ទេ|$)", re.I)
NOT_A_PLACE = {"me", "here", "us", "my place", "you", "it", "them", "there", "this", "that", "number", "the first one",
               "one", "ones", "now", "ខ្ញុំ", "នេះ"}


def followup_origin(message):
    """The landmark a follow-up measures from: "which one is closest to Independence Monument?" -> "Independence
    Monument"; None for "how far is number 2?" (then the previous search's place or the user's location is used)."""
    m = FROM_PLACE_RE.search(message or "")
    if not m:
        return None
    place = (m.group("place") or m.group("kh") or "").strip()
    if place.lower() in NOT_A_PLACE or re.match(r"(?i)(me|you|us|number|no\.?)\b", place) or re.fullmatch(r"\d+", place):
        return None
    return place


# words that point at the places already shown ("is it near ...", "which one ...", "number 2 ...")
POINTS_BACK_RE = re.compile(r"\b(it|its|they|them|their|which|number|no\.|first|second|third|fourth|fifth|last|"
                            r"one|ones|these|those|this|that)\b|ហាងនេះ|ហាងនោះ|មួយណា|ទីមួយ|ទីពីរ|ទីបី|លេខ", re.I)


def names_unshown_place(message, places) -> bool:
    """Does the message name a place in our data that is not among the ones shown ("steaklub opening hours")?"""
    from . import search as _search
    hits = _search.hybrid_search(message, 5)
    if not hits.attrs.get("filters", {}).get("named_place"):
        return False
    shown = set(places["id"]) if places is not None and "id" in places else set()
    return not (set(hits["id"]) & shown)


def khmer_words_known(query, message, history=None, last_query=None) -> bool:
    """Every Khmer word of a rewritten search appears somewhere in what the user wrote (or was shown): models
    sometimes write Khmer that looks right but is misspelled, which then finds nothing or the wrong places."""
    known = " ".join([message or "", last_query or ""] + [str(t.get("text", "")) for t in (history or [])])
    return all(w in known for w in KHMER_RE.findall(query or "") if len(w) >= 2)


# "another one?", "any other good one?", "a different one", "one more option", "មួយទៀត?", "ហាងផ្សេងទៀត": with places on
# screen, a recommendation from them that was not given yet (16 Nov: "មួយទៀត?" was searched as words)
ANOTHER_RE = re.compile(r"^\s*(?:(?:and|ok(?:ay)?|so)[\s,]+)?(?:(?:any|an|a|one|some)\s+)?(?:other|another|different|more)"
                        r"(?:\s+(?:good|nice|great|one|ones|place|places|option|options|pick|suggestion|please))*\s*[?!.]*\s*$|"
                        r"^\s*(?:សូម\s*)?(?:ណែនាំ\s*)?(?:មួយ|ហាង|កន្លែង)(?:ផ្សេង)?ទៀត(?:\s*(?:ទេ|បាន|ផង))?\s*[?!។.]*\s*$", re.I)


def _plan(message, history, places, model_id) -> dict:
    if places is None or len(places) == 0:          # nothing to refer back to: a search (or small talk)
        quick = heuristic_plan(message, None)
        if quick["action"] == "chat" or about_food(quick["query"]):
            return quick                             # "pizza", "hi": no AI call
    else:
        if heuristic_plan(message, None)["action"] == "chat":
            return {"action": "chat", "query": "", "places": []}   # small talk / off-topic first ("weather today?")
        if ANOTHER_RE.match(message):                # "another one?", "មួយទៀត?": another of the places shown
            return {"action": "followup", "query": "", "places": []}
        flt = parse_query_filters(message)[1]
        if (not mentioned_places(message, places) and not POINTS_BACK_RE.search(message)
                and names_unshown_place(message, places)):
            return {"action": "search", "query": message, "places": []}   # "steaklub hours?": a place not shown yet
        if (about_food(message) and (flt.get("near") or flt.get("area") or flt.get("city"))
                and not mentioned_places(message, places) and not POINTS_BACK_RE.search(message)):
            # "fried rice near CADT" after other results: a new search (a food + a place), not about the places shown
            return {"action": "search", "query": message, "places": []}
        quick = heuristic_plan(message, places)
        if quick["action"] == "chat" or (quick["action"] == "followup" and quick["places"]):
            return quick                             # obvious (a greeting, or "number 2" / a place's name): no AI call
        if quick["action"] == "followup" and (WHICH_RE.search(message) or SUPERLATIVE_RE.search(message)
                                              or COMPARE_RE.search(message) or LIST_RE.search(message)):
            return quick                             # about all the places shown
        if quick["action"] == "followup":            # "is it open?" right after an answer about one place
            focus = focus_from_history(history, places)
            if focus and not (WHICH_RE.search(message) or COMPARE_RE.search(message) or LIST_RE.search(message)):
                return {**quick, "places": focus}
    try:
        # deciding what a message needs is a small, important step: it uses the default model (the strongest),
        # whichever model the user chose to write answers; if that one is busy, the next one in LLM_MODELS decides
        plan_model = model_id if model_id == NO_LLM else DEFAULT_MODEL_ID
        text, _ = complete(build_plan_prompt(message, history, places), plan_model, json_mode=True,
                           max_models=2, timeout_s=PLAN_TIMEOUT_S)
        plan = json.loads(text[text.find("{"):text.rfind("}") + 1])
        action = plan.get("action")
        if action not in ("followup", "search", "chat"):
            raise ValueError(f"unknown action {action!r}")
        if action == "followup" and (places is None or len(places) == 0):
            action = "search"                        # nothing shown yet to follow up on
        query = " ".join(str(plan.get("query") or "").split())[:200]
        n_shown = 0 if places is None else len(places)
        nums = [int(n) for n in plan.get("places") or [] if str(n).isdigit() and 1 <= int(n) <= n_shown]
        if action == "followup":                     # trust explicit mentions over the model's guess
            nums = mentioned_places(message, places) or nums
        plan = {"action": action, "query": query or message if action == "search" else "", "places": nums,
                "expansion": {"variants": plan.get("variants") or [], "hyde": plan.get("hyde") or ""}}
        return plan
    except (NoModelAnswered, ValueError, TypeError, json.JSONDecodeError) as e:
        if not isinstance(e, NoModelAnswered):
            log.warning("plan_turn: unreadable plan (%s) -> word rules", safe_error(e))
        return heuristic_plan(message, places)


def place_facts(n, r, hour_now) -> str:
    """Everything our data knows about one place, and what it does not know (so the model never fills a gap)."""
    name_val = r["name"] if isinstance(r, (pd.Series, dict)) else getattr(r, "name", "")
    dish_en = r["dish_en"] if isinstance(r, (pd.Series, dict)) else getattr(r, "dish_en", "")
    dish_kh = r["dish_kh"] if (isinstance(r, (pd.Series, dict)) and "dish_kh" in r) else getattr(r, "dish_kh", "")
    food = ", ".join(x for x in (dish_en, dish_kh) if x) or NOT_IN_DATA
    tags = r["tags"] if isinstance(r, (pd.Series, dict)) else getattr(r, "tags", "")
    kinds = ", ".join(t.strip() for t in str(tags or "").split(";") if t.strip()) or NOT_IN_DATA
    d = r.get("distance_km", np.nan) if isinstance(r, (pd.Series, dict)) else getattr(r, "distance_km", np.nan)
    open_h = r["open_hour"] if isinstance(r, (pd.Series, dict)) else getattr(r, "open_hour", np.nan)
    close_h = r["close_hour"] if isinstance(r, (pd.Series, dict)) else getattr(r, "close_hour", np.nan)
    price_val = r["price_usd"] if isinstance(r, (pd.Series, dict)) else getattr(r, "price_usd", np.nan)
    has_hours = pd.notna(open_h) and pd.notna(close_h)
    hours = (f"{fmt_hours(open_h, close_h)} (open now: {'yes' if is_open_at(open_h, close_h, hour_now) else 'no'})"
             if has_hours else NOT_IN_DATA)
    page = str(r["page_url"] if isinstance(r, (pd.Series, dict)) else getattr(r, "page_url", "") or "")
    phone = str(r["phone_public"] if isinstance(r, (pd.Series, dict)) else getattr(r, "phone_public", "") or "").strip()
    desc = str(r["description"] if isinstance(r, (pd.Series, dict)) else getattr(r, "description", "") or "").strip()
    area_val = r["area"] if isinstance(r, (pd.Series, dict)) else getattr(r, "area", "")
    menu_raw = r.get("menu", "") if isinstance(r, (pd.Series, dict)) else getattr(r, "menu", "")
    menu_str = ""
    if menu_raw and isinstance(menu_raw, str):
        try:
            import json as _json
            items = _json.loads(menu_raw)
            if isinstance(items, list):
                menu_str = ", ".join(f"{it.get('name_en') or it.get('name')} (${float(it.get('price_usd', 0)):.2f})" for it in items[:8])
        except Exception:
            menu_str = ""
    return (f"{n}. name: {name_val} | food: {food} | type: {kinds} | area: {area_val or NOT_IN_DATA}"
            f" | distance: {'unknown' if pd.isna(d) else (f'{round(d * 100) * 10:.0f} m' if d < 1 else f'{d:.1f} km')}"
            f" | opening hours: {hours} | price: {fmt_price(price_val) if pd.notna(price_val) else NOT_IN_DATA}"
            f" | menu: {menu_str or NOT_IN_DATA}"
            f" | delivery: {delivery_text(r)}"
            f" | phone: {phone if phone and phone.lower() != 'nan' else NOT_IN_DATA}"
            f" | link: {page if page else NOT_IN_DATA}"
            f" | notes: {desc or NOT_IN_DATA}")


def delivery_platforms(r) -> list:
    """[(platform, url), ...] the place is listed on (Foodpanda, Grab...), from the `delivery` column."""
    raw = r.get("delivery", "") if isinstance(r, (pd.Series, dict)) else getattr(r, "delivery", "")
    try:
        items = json.loads(raw) if isinstance(raw, str) and raw.strip().startswith("[") else []
    except ValueError:
        return []
    return [(it["platform"], it.get("url", "")) for it in items if isinstance(it, dict) and it.get("platform")]


def delivery_text(r) -> str:
    names = [p for p, _ in delivery_platforms(r)]
    return ", ".join(names) if names else "not found in our data"


def _hour_now():
    now = datetime.now(TZ)
    return now.hour + now.minute / 60


# ---------- answer shapes: every question gets the form that fits it, with only what it asks ----------
#   direct  one fact about one place, a yes/no, or "which one ...?"   -> one sentence, the answer first (AI)
#   list    one fact about several places, or a menu                   -> one line per place / per dish (from the data)
#   table   a comparison, or several facts about several places        -> only the asked columns (from the data)
# Lists and tables are built here from the rows, never written by a model, so their values cannot be made up.

FIELD_RES = {      # what a question can ask about a place (checked in this order = the column order)
    "food": r"\b(food|serve|serves|sell|sells|kind of|type of|cuisine)\b|ម្ហូបអ្វី|លក់អ្វី|ប្រភេទ",
    # "menu", and "what does it have?", "what do they sell?", "what can I order there?"
    "menu": r"\b(menu|menus|dish|dishes)\b|\bwhat\b.*\b(have|has|sell|sells|offer|offers)\b|"
            r"\bwhat can (i|we) (eat|order|get|have)\b|មុខម្ហូប|ម៉ឺនុយ|មានអ្វីខ្លះ|មានម្ហូបអ្វី|លក់អ្វីខ្លះ",
    "price": r"\b(price|prices|cost|costs|how much|cheap|cheaper|cheapest|expensive|budget)\b|តម្លៃ|ថ្លៃ|ថោក",
    "hours": r"\b(open|opens|opening|close|closes|closing|closed|hours?|what time)\b|បើក|បិទ|ម៉ោង",
    "distance": r"\b(far|distance|closest|nearest|near|close to|how long)\b|ឆ្ងាយ|ចម្ងាយ|ជិតជាងគេ",
    "area": r"\b(where|address|located|location|which area|which khan)\b|នៅឯណា|ទីតាំង|អាសយដ្ឋាន",
    "phone": r"\b(phone|call|telephone|contact)\b|ទូរស័ព្ទ|លេខទូរស័ព្ទ",
    "link": r"\b(facebook|fb|page|website|site|link|order online)\b|ហ្វេសប៊ុក|គេហទំព័រ",
    "rating": r"\b(rating|ratings|rated|stars?|reviews?)\b|ផ្កាយ|ការវាយតម្លៃ",
    "delivery": r"\b(deliver|delivers|delivery|foodpanda|grab|grabfood|takeaway|take away|order online)\b|ដឹក|ដឹកជញ្ជូន|ផ្ញើ",
}
FIELD_RES = {k: re.compile(v, re.I) for k, v in FIELD_RES.items()}
DEFAULT_FIELDS = ["food", "area", "price", "hours", "distance"]      # "compare 1 and 2" without saying what
COMPARE_RE = re.compile(r"\b(compare|comparison|vs\.?|versus|difference|differences|differ|side by side|table)\b|"
                        r"ប្រៀបធៀប|ខុសគ្នា|តារាង", re.I)
LIST_RE = re.compile(r"\b(list|all of them|each of them|each one|every one|them all|all|both)\b|ទាំងអស់|ទាំងពីរ|រាយ", re.I)
SUPERLATIVE_RE = re.compile(r"\b(cheapest|closest|nearest|best rated|highest rated|top rated|most expensive|priciest)\b|"
                            r"ថោកជាងគេ|ជិតជាងគេ|ថ្លៃជាងគេ", re.I)
WHICH_RE = re.compile(r"\b(which|who has|is there one|are any|any of them)\b|មួយណា|ណាមួយ|ហាងណា", re.I)
LABELS = {
    "en": {"place": "Place", "food": "Food", "menu": "Menu", "price": "Price", "hours": "Hours", "distance": "Distance",
           "area": "Area", "phone": "Phone", "link": "Page", "rating": "Rating", "delivery": "Delivery platform",
           "unknown": "not in our data",
           "open": "open now", "closed": "closed now", "dash": "— = not in our data",
           "none": "Sorry, our data has no {what} for {places}.", "menu_of": "menu",
           "missing": "Our data has no {what} for these places.",
           "these": "these {n} places", "gaps": "Not in our data for number {nums}.",
           "have_one": "Only 1 of these {n} places has a {what} in our data:",
           "have_some": "{k} of these {n} places have a {what} in our data:",
           "others": "The others (number {nums}): not in our data.",
           "nums": "Numbers {nums}", "shared": "the same for all {k}",
           "all_same": "All {k} places share one {what}: {v}",
           "menu_more": "+{k} more", "menu_full": "Send “menu of {n}” to see a whole menu.",
           "which": "Which place's menu? Send its number or name, e.g. “menu of 2”."},
    "kh": {"place": "ហាង", "food": "ម្ហូប", "menu": "ម៉ឺនុយ", "price": "តម្លៃ", "hours": "ម៉ោងបើក", "distance": "ចម្ងាយ",
           "area": "ទីតាំង", "phone": "ទូរស័ព្ទ", "link": "ទំព័រ", "rating": "ការវាយតម្លៃ", "delivery": "កម្មវិធីដឹកជញ្ជូន",
           "unknown": "មិនមានក្នុងទិន្នន័យ",
           "open": "កំពុងបើក", "closed": "បិទហើយ", "dash": "— = មិនមានក្នុងទិន្នន័យ",
           "none": "សូមអភ័យទោស ទិន្នន័យរបស់យើងមិនមាន{what}សម្រាប់ {places} ទេ។", "menu_of": "ម៉ឺនុយ",
           "missing": "ទិន្នន័យរបស់យើងមិនមាន{what}សម្រាប់ហាងទាំងនេះទេ។",
           "these": "ហាងទាំង {n} នេះ", "gaps": "មិនមានក្នុងទិន្នន័យសម្រាប់លេខ {nums}។",
           "have_one": "មានតែ 1 ក្នុងចំណោម {n} ហាងនេះ ដែលមាន{what}ក្នុងទិន្នន័យ៖",
           "have_some": "{k} ក្នុងចំណោម {n} ហាងនេះ មាន{what}ក្នុងទិន្នន័យ៖",
           "others": "ហាងផ្សេងទៀត (លេខ {nums}) មិនមានក្នុងទិន្នន័យទេ។",
           "nums": "លេខ {nums}", "shared": "ដូចគ្នាសម្រាប់ទាំង {k}",
           "all_same": "ហាងទាំង {k} ប្រើ{what}តែមួយ៖ {v}",
           "menu_more": "+{k} ទៀត", "menu_full": "ផ្ញើ “ម៉ឺនុយលេខ {n}” ដើម្បីមើលម៉ឺនុយពេញ។",
           "which": "ចង់មើលម៉ឺនុយហាងណា? សូមផ្ញើលេខ ឬឈ្មោះហាង ឧ. “ម៉ឺនុយលេខ 2”។"},
}


# what the user can do when our data does not have the detail they asked for
NO_DATA_TIPS = {
    "en": {"rating": "Open a place in Google Maps (use Directions) to read its reviews.",
           "hours": "Their Facebook page or Google Maps listing usually shows the hours.",
           "price": "Their page or a delivery app (Foodpanda, Grab) usually lists prices.",
           "menu": "Their Facebook page or a delivery app usually shows the menu.",
           "phone": "Their Facebook page or Google Maps listing usually has a phone number.",
           "delivery": "Search their name in Foodpanda or Grab to check.",
           "link": "Try searching their name on Facebook."},
    "kh": {"rating": "បើកហាងក្នុង Google Maps ដើម្បីអានការវាយតម្លៃ។",
           "hours": "ទំព័រ Facebook ឬ Google Maps របស់ពួកគេ ជាធម្មតាមានម៉ោងបើក។",
           "price": "ទំព័ររបស់ពួកគេ ឬកម្មវិធីដឹកជញ្ជូន (Foodpanda, Grab) ជាធម្មតាមានតម្លៃ។",
           "menu": "ទំព័រ Facebook ឬកម្មវិធីដឹកជញ្ជូន ជាធម្មតាមានម៉ឺនុយ។",
           "phone": "ទំព័រ Facebook ឬ Google Maps ជាធម្មតាមានលេខទូរស័ព្ទ។",
           "delivery": "ស្វែងរកឈ្មោះពួកគេក្នុង Foodpanda ឬ Grab។",
           "link": "សាកស្វែងរកឈ្មោះពួកគេលើ Facebook។"},
}


def asked_fields(message) -> list:
    """The place details a question asks for, e.g. 'phone and hours?' -> ['hours', 'phone']."""
    return [f for f, rx in FIELD_RES.items() if rx.search(message)]


def answer_shape(message, n_places, fields) -> str:
    """direct | list | table (see above). n_places = how many places the question is about."""
    if n_places >= 2 and COMPARE_RE.search(message):
        return "table"
    if WHICH_RE.search(message) or n_places == 0:
        return "direct"                       # "which one is open now?": the model picks and says why
    if "menu" in fields:
        return "list"
    if n_places >= 2 and len(fields) >= 2:
        return "table"
    if n_places >= 2 and (fields or LIST_RE.search(message)):
        return "list"
    return "direct"


def _val(r, col):
    v = r.get(col, "") if isinstance(r, (pd.Series, dict)) else getattr(r, col, "")
    return "" if v is None or (isinstance(v, float) and np.isnan(v)) or str(v).strip().lower() == "nan" else v


def menu_items(r) -> list:
    raw = _val(r, "menu")
    try:
        items = json.loads(raw) if isinstance(raw, str) and raw.strip().startswith("[") else []
    except ValueError:
        return []
    return [it for it in items if isinstance(it, dict) and (it.get("name_en") or it.get("name_kh") or it.get("name"))]


def field_value(r, field, lang, hour_now) -> str:
    """One detail of one place as short text, or '' when our data does not have it."""
    L = LABELS[lang]
    if field == "food":
        food = (_val(r, "dish_kh") if lang == "kh" else "") or _val(r, "dish_en")
        food = str(food).replace(";", ",").replace("_", " ").strip()
        return food[:1].upper() + food[1:]
    if field == "price":
        p = _val(r, "price_usd")
        return fmt_price(p) if p != "" else ""
    if field == "hours":
        o, c = _val(r, "open_hour"), _val(r, "close_hour")
        if o == "" or c == "":
            return ""
        return f"{fmt_hours(o, c)} ({L['open'] if is_open_at(o, c, hour_now) else L['closed']})"
    if field == "distance":
        d = _val(r, "distance_km")
        return "" if d == "" else (f"{round(d * 100) * 10:.0f} m" if d < 1 else f"{d:.1f} km")
    if field == "area":
        area, city = _val(r, "area"), _val(r, "city")
        if lang == "kh":
            area, city = PLACE_NAMES_KH.get(area, area), PLACE_NAMES_KH.get(city, city)
        return ", ".join(dict.fromkeys(x for x in (area, city) if x))
    if field == "phone":
        return str(_val(r, "phone_public")).strip()
    if field == "link":
        url = str(_val(r, "page_url")).strip()
        return f"[{'Facebook' if 'facebook.com' in url else 'Website'}]({url})" if url.startswith("http") else ""
    if field == "rating":
        v = _val(r, "rating")
        return f"★ {float(v):.1f}" if v != "" else ""
    if field == "menu":
        return ", ".join(menu_line(it, lang) for it in menu_items(r))
    if field == "delivery":
        plats = delivery_platforms(r)
        return ", ".join(f"[{p}]({u})" if u.startswith("http") else p for p, u in plats)
    return ""


def menu_line(item, lang) -> str:
    name = (item.get("name_kh") if lang == "kh" else "") or item.get("name_en") or item.get("name_kh") or item.get("name")
    from .search import menu_price_usd
    price = menu_price_usd(item)
    return f"{name} — {fmt_price(price)}" if pd.notna(price) else str(name)


def _cell(text) -> str:
    return str(text).replace("|", "/").replace("\n", " ") or "—"


def number_ranges(numbers) -> str:
    """[1, 2, 3, 4, 6, 7, 8] -> '1–4, 6–8'."""
    parts, nums = [], sorted(numbers)
    for n in nums:
        if parts and n == parts[-1][1] + 1:
            parts[-1][1] = n
        else:
            parts.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}, {b}" if b == a + 1 else f"{a}–{b}" for a, b in parts)


def facts_answer(shape, fields, rows, numbers, lang, hour_now):
    """The list or table for `rows` (numbered as shown), with only `fields`. None when the data has none of it."""
    L = LABELS[lang]
    fields = fields or DEFAULT_FIELDS
    values = {n: {f: field_value(r, f, lang, hour_now) for f in fields} for n, r in zip(numbers, rows)}
    asked_known = [f for f in fields if any(values[n][f] for n in numbers)]
    if not asked_known:                       # nothing of what was asked is known: say so in one sentence
        what = ", ".join(L[f].lower() if lang == "en" else L[f] for f in fields)
        places = (", ".join(f"{n}. {_val(r, 'name')}" for n, r in zip(numbers, rows)) if len(numbers) <= 3
                  else L["these"].format(n=len(numbers)))
        tip = NO_DATA_TIPS[lang].get(fields[0], "") if len(fields) == 1 else ""
        return L["none"].format(what=what, places=places) + (f" {tip}" if tip else "")
    if shape == "list" and "menu" in fields:  # one bullet per dish, under each place
        blocks = []
        for n, r in zip(numbers, rows):
            items = menu_items(r)
            head = f"**{n}. {_val(r, 'name')}**"
            other = [f"{L[f]}: {values[n][f]}" for f in fields if f != "menu" and values[n][f]]
            if other:
                head += " — " + " · ".join(other)
            blocks.append(head + ("\n" + "\n".join(f"- {menu_line(it, lang)}" for it in items[:12])
                                  if items else f" — {L['menu_of']}: {L['unknown']}"))
        return "\n\n".join(blocks)
    if shape == "list":                       # the places that have it; the others in one line, not one each
        lines, gaps, known_by = [], [], {}
        for n, r in zip(numbers, rows):
            known = [values[n][f] for f in fields if values[n][f]]
            if known:
                known_by[n] = " · ".join(known)
            else:
                gaps.append(n)
        # branches of a chain often share one page or phone number: one line for all of them, not the same link 8 times
        # (16 Nov: "can it deliver?" after Brown Coffee repeated one Foodpanda link on 10 lines)
        groups = {}
        for n, v in known_by.items():
            groups.setdefault(v, []).append(n)
        for n, v in known_by.items():
            same = groups[v]
            if n != same[0]:
                continue                      # already said on the line of the first one
            if len(same) == len(numbers) and len(fields) == 1:     # every place: one sentence, no list
                what = L[fields[0]].lower() if lang == "en" else L[fields[0]]
                lines.append(L["all_same"].format(k=len(same), v=v, what=what))
            elif len(same) >= 3:
                lines.append(f"- **{L['nums'].format(nums=number_ranges(same))}** — {v} ({L['shared'].format(k=len(same))})")
            else:
                lines.append("- " + ", ".join(f"**{m}. {_val(rows[numbers.index(m)], 'name')}**" for m in same) + f" — {v}")
        if len(gaps) == 1 and len(numbers) <= 3:
            n = gaps[0]
            lines.append(f"- **{n}. {_val(rows[numbers.index(n)], 'name')}** — {L['unknown']}")
        elif gaps and len(fields) == 1:       # "can it deliver?" about 10 places: say how many have it, then the rest
            what = L[fields[0]].lower() if lang == "en" else L[fields[0]]
            k = len(numbers) - len(gaps)
            lines.insert(0, L["have_one" if k == 1 else "have_some"].format(k=k, n=len(numbers), what=what))
            tip = NO_DATA_TIPS[lang].get(fields[0], "")
            lines.append("\n" + L["others"].format(nums=number_ranges(gaps)) + (f" {tip}" if tip else ""))
        elif gaps:
            lines.append("\n" + L["gaps"].format(nums=number_ranges(gaps)))
        return "\n".join(lines)
    cols = [f for f in asked_known if f != "menu"] or asked_known
    if len(numbers) <= 3:                     # side by side: one column per place, one row per detail (fits a phone)
        head = ["", *[f"{n}. {_val(r, 'name')}" for n, r in zip(numbers, rows)]]
        lines = ["| " + " | ".join(_cell(h) if h else "" for h in head) + " |", "|" + "---|" * len(head)]
        for f in cols:
            lines.append("| " + " | ".join([L[f], *[_cell(values[n][f]) for n in numbers]]) + " |")
    else:                                     # one row per place
        head = ["#", L["place"], *[L[f] for f in cols]]
        lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for n, r in zip(numbers, rows):
            lines.append("| " + " | ".join([str(n), _cell(_val(r, "name")), *[_cell(values[n][f]) for f in cols]]) + " |")
    notes = [L["dash"]] if any(not values[n][f] for n in numbers for f in cols) else []
    missing = [f for f in fields if f not in asked_known and fields is not DEFAULT_FIELDS]
    if missing:
        notes.append(L["missing"].format(what=", ".join(L[f].lower() if lang == "en" else L[f] for f in missing)))
    return "\n".join(lines) + ("\n\n" + "\n".join(notes) if notes else "")


TELL_RE = re.compile(r"\b(tell me (more )?about|more (info|details) (about|on)|details (of|for|about)|info (on|about))\b|"
                     r"ប្រាប់ខ្ញុំអំពី|ព័ត៌មានអំពី", re.I)
OPEN_Q_RE = re.compile(r"\b(is|are)\b.*\bopen\b|\bopen (now|today|tonight|right now)\b|បើកឥឡូវ|បើក(ទេ|អត់)|"
                       r"បើកនៅ", re.I)
FACT_TEXT = {
    "en": {"open_yes": "Yes, {p} is open now ({v}).", "open_no": "No, {p} is closed now. Its hours are {v}.",
           "hours": "{p} is open {v}.", "price": "{p}: about {v}.", "phone": "{p}: {v}", "distance": "{p} is {v} away.",
           "distance_from": "{p} is {v} from {o}.",
           "area": "{p} is in {v}.", "link": "{p}: {v}", "rating": "{p} is rated {v}.", "food": "{p} serves {v}.",
           "delivery": "Yes, {p} delivers: order on {v}.",
           "unknown": "Our data has no {what} for {p}.",
           "no_location": "I don't know where you are yet. Share your location, or ask again with “near me”, and I'll "
                          "give the distance.",
           "no_xy": "Our data has no map location for {p}, so I can't tell the distance.",
           "try_page": " Their {link} may have it.", "try_phone": " You could call them: {phone}."},
    "kh": {"open_yes": "បាទ {p} កំពុងបើក ({v})។", "open_no": "ទេ {p} បិទហើយ។ ម៉ោងបើក៖ {v}។",
           "hours": "{p} បើក {v}។", "price": "{p}៖ ប្រហែល {v}។", "phone": "{p}៖ {v}", "distance": "{p} ឆ្ងាយ {v}។",
           "distance_from": "{p} ឆ្ងាយពី {o} {v}។",
           "area": "{p} នៅ {v}។", "link": "{p}៖ {v}", "rating": "{p} ទទួលបាន {v}។", "food": "{p} លក់ {v}។",
           "delivery": "បាទ {p} មានសេវាដឹកជញ្ជូន៖ កុម្ម៉ង់តាម {v}។",
           "unknown": "ទិន្នន័យរបស់យើងមិនមាន{what}សម្រាប់ {p} ទេ។",
           "no_location": "ខ្ញុំមិនទាន់ដឹងថាអ្នកនៅឯណាទេ។ សូមចែករំលែកទីតាំង ឬសួរម្តងទៀតដោយថា “ជិតខ្ញុំ”។",
           "no_xy": "ទិន្នន័យរបស់យើងមិនមានទីតាំងលើផែនទីសម្រាប់ {p} ទេ ដូច្នេះមិនអាចប្រាប់ចម្ងាយបាន។",
           "try_page": " {link} របស់ពួកគេប្រហែលជាមាន។", "try_phone": " អាចទូរស័ព្ទទៅ៖ {phone}។"},
}


def fact_sentence(message, fields, n, r, lang, hour_now, places):
    """One-sentence answer from the data when a question asks one detail of one place ("is it open now?",
    "phone of 2?", "how far is number 3?", "tell me about the first one"). None = let the model answer."""
    F, L = FACT_TEXT[lang], LABELS[lang]
    p = _val(r, 'name') if len(places) == 1 else f"{n}. {_val(r, 'name')}"   # one place shown: no number needed
    if not fields:                                   # "tell me about number 2": its known facts in one line
        return facts_answer("list", [], [r], [n], lang, hour_now) if TELL_RE.search(message) else None
    if len(fields) != 1 or fields[0] == "menu":
        return None
    f = fields[0]
    v = field_value(r, f, lang, hour_now)
    if f == "distance" and not v:
        located = "distance_km" in places.columns and places["distance_km"].notna().any()
        return F["no_xy"].format(p=p) if located else F["no_location"]
    if f == "hours" and v:
        o, c = _val(r, "open_hour"), _val(r, "close_hour")
        if OPEN_Q_RE.search(message):
            return F["open_yes" if is_open_at(o, c, hour_now) else "open_no"].format(p=p, v=fmt_hours(o, c))
        return F["hours"].format(p=p, v=v)
    if f == "distance" and v and places.attrs.get("origin"):          # "near CADT": say where it is measured from
        return F["distance_from"].format(p=p, v=v, o=places.attrs["origin"])
    if v:
        return F[f].format(p=p, v=v)
    what = L[f].lower() if lang == "en" else L[f]
    text = F["unknown"].format(what=what, p=p)
    page, phone = field_value(r, "link", lang, hour_now), field_value(r, "phone", lang, hour_now)
    if f != "link" and page:
        text += F["try_page"].format(link=page)
    elif f not in ("phone", "link") and phone:
        text += F["try_phone"].format(phone=phone)
    return text


EXPENSIVE_RE = re.compile(r"\b(most expensive|priciest|highest price)\b|ថ្លៃជាងគេ", re.I)
WHICH_TEXT = {
    "en": {"price_min": "{w} {be} the cheapest, about {v}.", "price_max": "{w} {be} the most expensive, about {v}.",
           "price_all": "They all cost about {v}.", "distance": "{w} {be} the closest, {v} away.",
           "rating": "{w} {be} the best rated, {v}.", "rating_all": "They are all rated {v}.",
           "many": "{k} places tie at {v}: number {nums}.", "open": "Open now: {w}.",
           "open_many": "{k} of them are open now: number {nums}.",
           "open_none": "None of them is open now (opening hours known for {k} of {n}).",
           "has": "{w} {have} a {what} in our data.", "has_all": "All of them have a {what} in our data.",
           "has_many": "{k} of them have a {what} in our data: number {nums}.", "is": "is", "are": "are",
           "have1": "has", "have2": "have"},
    "kh": {"price_min": "{w} ថោកជាងគេ ប្រហែល {v}។", "price_max": "{w} ថ្លៃជាងគេ ប្រហែល {v}។",
           "price_all": "ហាងទាំងអស់មានតម្លៃប្រហែល {v}។", "distance": "{w} ជិតជាងគេ ចម្ងាយ {v}។",
           "rating": "{w} ទទួលបានការវាយតម្លៃខ្ពស់ជាងគេ {v}។", "rating_all": "ហាងទាំងអស់ទទួលបាន {v}។",
           "many": "ហាង {k} កន្លែងស្មើគ្នា {v}៖ លេខ {nums}។", "open": "កំពុងបើក៖ {w}។",
           "open_many": "ហាង {k} កន្លែងកំពុងបើក៖ លេខ {nums}។",
           "open_none": "គ្មានហាងណាកំពុងបើកទេ (ដឹងម៉ោងបើក {k} ក្នុងចំណោម {n})។",
           "has": "{w} មាន{what}ក្នុងទិន្នន័យរបស់យើង។", "has_all": "ហាងទាំងអស់មាន{what}ក្នុងទិន្នន័យរបស់យើង។",
           "has_many": "ហាង {k} កន្លែងមាន{what}៖ លេខ {nums}។", "is": "", "are": "", "have1": "", "have2": ""},
}


def which_answer(message, fields, rows, numbers, lang, hour_now, places):
    """'Which one is cheapest / closest / best rated / open now / has a phone?' answered from the data in one
    sentence. Ties are summed up ('They all cost about $2.50') instead of listing ten places. None = not such a question."""
    if len(fields) != 1 or fields[0] not in ("price", "distance", "rating", "hours", "phone", "link"):
        return None
    f, W, L = fields[0], WHICH_TEXT[lang], LABELS[lang]
    named = lambda ns: (" " if lang == "kh" else ", ").join(f"{n}. {_val(rows[numbers.index(n)], 'name')}" for n in ns)
    be = lambda ns: W["is"] if len(ns) == 1 else W["are"]
    if f == "hours":
        known = [n for n, r in zip(numbers, rows) if _val(r, "open_hour") != "" and _val(r, "close_hour") != ""]
        if not known:
            return LABELS[lang]["none"].format(what=L["hours"].lower() if lang == "en" else L["hours"],
                                               places=L["these"].format(n=len(numbers)))
        open_now = [n for n in known if is_open_at(_val(rows[numbers.index(n)], "open_hour"),
                                                   _val(rows[numbers.index(n)], "close_hour"), hour_now)]
        if not open_now:
            return W["open_none"].format(k=len(known), n=len(numbers))
        return (W["open"].format(w=named(open_now)) if len(open_now) <= 3
                else W["open_many"].format(k=len(open_now), nums=", ".join(map(str, open_now))))
    if f in ("phone", "link"):
        has = [n for n, r in zip(numbers, rows) if field_value(r, f, lang, hour_now)]
        what = {"phone": "phone number" if lang == "en" else "លេខទូរស័ព្ទ",
                "link": "Facebook page or website" if lang == "en" else "ហ្វេសប៊ុក ឬគេហទំព័រ"}[f]
        if not has:
            return LABELS[lang]["none"].format(what=what, places=L["these"].format(n=len(numbers)))
        if len(has) == len(numbers) and len(has) > 1:
            return W["has_all"].format(what=what)
        if len(has) > 3:
            return W["has_many"].format(k=len(has), what=what, nums=", ".join(map(str, has)))
        return W["has"].format(w=named(has), have=W["have1"] if len(has) == 1 else W["have2"], what=what)
    if f == "distance":
        known = {n: _val(r, "distance_km") for n, r in zip(numbers, rows) if _val(r, "distance_km") != ""}
        if not known:
            return FACT_TEXT[lang]["no_location"]
        best = min(known.values())
        win = [n for n, d in known.items() if d == best]
        text = W["distance"].format(w=named(win), be=be(win), v=field_value(rows[numbers.index(win[0])], f, lang, hour_now))
        origin = places.attrs.get("origin") if places is not None else None
        if origin:                                   # "closest to Independence Monument": say from where
            text = text.rstrip(".។") + (f" from {origin}." if lang == "en" else f" ពី {origin}។")
        return text
    col = {"price": "price_usd", "rating": "rating"}[f]
    known = {n: float(_val(r, col)) for n, r in zip(numbers, rows) if _val(r, col) != ""}
    if not known:
        return LABELS[lang]["none"].format(what=L[f].lower() if lang == "en" else L[f], places=L["these"].format(n=len(numbers)))
    high = f == "rating" or bool(EXPENSIVE_RE.search(message))
    best = max(known.values()) if high else min(known.values())
    win = [n for n, v in known.items() if v == best]
    v = field_value(rows[numbers.index(win[0])], f, lang, hour_now)
    if len(win) == len(numbers) and len(win) > 1:
        return W["rating_all" if f == "rating" else "price_all"].format(v=v)
    if len(win) > 3:
        return W["many"].format(k=len(win), v=v, nums=", ".join(map(str, win)))
    key = "rating" if f == "rating" else ("price_max" if high else "price_min")
    return W[key].format(w=named(win), be=be(win), v=v)


NO_REVIEWS_RE = re.compile(r"\bno (?:reviews?|ratings?)\b|\bnot have (?:any )?(?:reviews?|ratings?)\b|មិនមានការវាយតម្លៃ|"
                           r"គ្មានការវាយតម្លៃ", re.I)


def said_since_list(history) -> list:
    """What the assistant said after the last list of places it showed (a search answer: 'Places shown: 1. …; 2. …')."""
    turns = list(history or [])
    lists = [i for i, t in enumerate(turns) if t.get("role") == "assistant"
             and "Places shown:" in str(t.get("text", "")) and str(t.get("text", "")).count(";") >= 2]
    start = lists[-1] + 1 if lists else 0
    return [str(t.get("text", "")).split("Places shown:")[0] for t in turns[start:] if t.get("role") == "assistant"]


def numbers_named(text, numbers, rows) -> list:
    """The places an answer talks about: their list number written as "3. " or their name in the text."""
    low = str(text or "").lower()
    found = []
    for n, r in zip(numbers, rows):
        name = str(_val(r, "name") or "").strip().lower()
        if re.search(rf"(?<![\d$.,:]){n}\.\s", text or "") or (len(name) >= 4 and name in low):
            found.append(n)
    return found


def menus_overview(rows, numbers, lang, hour_now) -> str:
    """"do any of them have a menu?" about all the places shown: the ones with a menu in our data, 3 dishes each
    (one place: its whole menu), and how to see a whole menu. Not the list of names the user already sees."""
    L = LABELS[lang]
    what = L["menu"].lower() if lang == "en" else L["menu"]
    have = [(n, r, menu_items(r)) for n, r in zip(numbers, rows)]
    have = [(n, r, items) for n, r, items in have if items]
    if not have:
        return L["none"].format(what=what, places=L["these"].format(n=len(numbers))) + " " + NO_DATA_TIPS[lang]["menu"]
    head = L["have_one" if len(have) == 1 else "have_some"].format(k=len(have), n=len(numbers), what=what)
    if len(have) == 1:
        n, r, _ = have[0]
        return head + "\n\n" + facts_answer("list", ["menu"], [r], [n], lang, hour_now)
    lines = [head]
    for n, r, items in have:
        more = f" ({L['menu_more'].format(k=len(items) - 3)})" if len(items) > 3 else ""
        lines.append(f"- **{n}. {_val(r, 'name')}** — " + ", ".join(menu_line(it, lang) for it in items[:3]) + more)
    return "\n".join(lines) + "\n\n" + L["menu_full"].format(n=have[0][0])


def answer_followup(message, history, places, numbers=None, model_id=None) -> dict:
    """Answers a question about places already shown, from their rows only (no new search), in the shape that fits
    the question (see 'answer shapes'). places = the rows shown last; numbers = which of them (1-based) it is about,
    [] = all. Returns {text, provider, model, label, numbers, shape}; provider 'facts' = built from the data, no model."""
    lang = detect_lang(message)
    named = [n for n in (numbers or []) if 1 <= n <= len(places)]
    numbers = named or list(range(1, len(places) + 1))
    hour = _hour_now()
    rows = list(places.itertuples())                 # (a pandas Series' .name is its index, not the place's name)
    picked = [rows[n - 1] for n in numbers]
    fields = asked_fields(message)
    shape = answer_shape(message, len(numbers), fields)
    if "menu" in fields and not named and len(numbers) > 1 and not LIST_RE.search(message):
        # "do any of them have a menu?": which ones do, with a taste of each (16 Nov: it listed the 10 names again)
        text = menus_overview(picked, numbers, lang, hour)
        return {"text": text, "provider": "facts", "model": None, "label": None, "numbers": [], "shape": "list"}
    if shape == "direct" and len(numbers) > 1 and (WHICH_RE.search(message) or SUPERLATIVE_RE.search(message)):
        text = which_answer(message, fields, picked, numbers, lang, hour, places)
        if text:
            return {"text": text, "provider": "facts", "model": None, "label": None, "numbers": numbers,
                    "shape": "direct"}
    if shape == "direct" and named and len(numbers) == 1:
        text = fact_sentence(message, fields, numbers[0], picked[0], lang, hour, places)
        if text:
            return {"text": text, "provider": "facts", "model": None, "label": None, "numbers": numbers,
                    "shape": "direct"}
    if shape in ("list", "table"):
        text = facts_answer(shape, fields, picked, numbers, lang, hour)
        return {"text": text, "provider": "facts", "model": None, "label": None, "numbers": numbers, "shape": shape}
    facts = "\n".join(place_facts(n, r, hour) for n, r in zip(numbers, picked))
    # what was already said about THIS list (models re-say "we have no reviews" every turn and call the first pick of a
    # new list "another good pick": 16 Nov). Measured here and given as facts, not left to the model to work out.
    earlier = said_since_list(history)
    already = [f"{n}. {_val(r, 'name')}" for n, r in enumerate(rows, 1)
               if len(str(_val(r, "name") or "")) >= 4 and any(str(_val(r, "name")) in t for t in earlier)]
    no_reviews_said = any(NO_REVIEWS_RE.search(t) for t in earlier)
    prompt = (
        "You are a friendly food guide for Cambodia in a chat. The user asks a follow-up question about "
        "places you already showed them.\n"
        "Rules:\n"
        f"- Answer in {'Khmer' if lang == 'kh' else 'English'} (the language of the question).\n"
        "- Answer exactly what is asked, nothing more: start with the answer itself (yes / no / the value / the "
        "place), in one short sentence (two only if the question has two parts). No greeting, no extra details the "
        "user did not ask for.\n"
        "- If the answer is several items (dishes with prices, places, values), write one short line first, then put "
        "each item on its own line starting with \"- \", e.g. \"- Beef Fried Rice ($3.00)\". Never join 3 or more "
        "items into one long sentence.\n"
        "- Use ONLY the facts in PLACES. When you name a place, write its number and name as in PLACES, e.g. "
        "\"1. Costa\".\n"
        "- If the question asks which place fits (cheapest, closest, open now…), name the place(s) that fit and the "
        "one value that shows it.\n"
        "- If PLACES does not have the fact (\"not in our data\"), say that in one sentence and suggest one next "
        "step (call them, check their page, or search again).\n"
        "- \"delivery\" lists the delivery apps (Foodpanda, Grab) where the place was found. If it says \"not found in our "
        "data\", say we found no delivery-app listing for it; never say it has no delivery.\n"
        "- If asked to recommend or for the best / a good one: pick ONE place (two at most) and say in a few words the "
        "fact that makes it a good pick (closest, open now, a menu with prices, delivery, a phone to call). "
        + ("Do not mention reviews or ratings: you already told the user we have none. "
           if no_reviews_said else
           "With no ratings in PLACES, say in a few words that we have no reviews, but still suggest one place. ")
        + "Never list all the places again: the user already sees them.\n"
        "- Never repeat what you already wrote in CONVERSATION SO FAR. If the user asks for a different place, recommend "
        "one you have not recommended yet. If they ask the same question again, you may keep the same place: say so "
        "briefly and add one fact you have not said yet.\n"
        + (f"- Already recommended from PLACES: {', '.join(already)}.\n" if already else
           "- Nothing from PLACES was recommended yet: this is the first pick, so do not call it \"another\".\n")
        + f"\nCONVERSATION SO FAR:\n{history_text(history)}\n\nPLACES:\n{facts}\n\nQUESTION: {message}"
    )
    try:
        text, m = complete(prompt, model_id)
        # the history lines end with "Places shown: ..." (what the user saw); a model sometimes copies that line
        text = as_reply(re.sub(r"\s*Places shown:.*$", "", text, flags=re.S | re.I)) or as_reply(text)
        # cards only for the places the answer names: "recommend one" -> that one card, not the whole list again
        # (16 Nov: the 10 places shown before came back under every AI follow-up)
        return {"text": text, "provider": m["provider"], "model": m["id"], "label": m["label"],
                "numbers": numbers_named(text, numbers, picked), "shape": "direct"}
    except NoModelAnswered:                          # no AI: the asked facts as a list
        text = facts_answer("list", fields, picked, numbers, lang, hour)
        return {"text": text, "provider": "facts", "model": None, "label": None, "numbers": numbers, "shape": "list"}


CHAT_REPLIES = {    # greetings, thanks and "who are you?" need no AI: instant, always the same, never off-topic
    "en": {"hello": "Hi! What would you like to eat? Tell me a dish, an area or a time, e.g. “kuy teav near me” "
                    "or “pizza in Toul Kork”.",
           "thanks": "You're welcome! Anything else you'd like to find?",
           "hungry": "Let's fix that! Do you feel like noodles (kuy teav), rice (bai sach chrouk), Khmer BBQ, pizza "
                     "or coffee? Tell me one, and add “near me” to see what's close.",
           "bye": "Bye! Enjoy your meal",
           "refuse": "I can only help you find food and places to eat in Phnom Penh. Try “kuy teav near me” or "
                     "“pizza in Toul Kork”.",
           "ok": "Great! Ask me anything about these places, or tell me what else you'd like to eat.",
           "about": "I'm Klean Nham, a food guide for Phnom Penh. I search our list of {n:,} places: ask for a dish, "
                    "an area or a time (“coffee near me”, “pizza in Toul Kork”, “bbq under $5”), then keep asking "
                    "about the places I show: opening hours, menu, phone, distance, or “compare 1 and 2”."},
    "kh": {"hello": "សួស្តី! តើអ្នកចង់ញ៉ាំអ្វី? ប្រាប់ខ្ញុំពីម្ហូប តំបន់ ឬម៉ោង ឧ. “គុយទាវ ជិតខ្ញុំ”។",
           "thanks": "មិនអីទេ! ចង់រកអ្វីទៀតទេ?",
           "hungry": "តោះរកម្ហូប! ចង់ញ៉ាំគុយទាវ បាយសាច់ជ្រូក សាច់អាំង ភីហ្សា ឬកាហ្វេ? ប្រាប់ខ្ញុំមួយ ហើយថែម “ជិតខ្ញុំ” "
                     "ដើម្បីមើលហាងនៅជិត។",
           "bye": "លាហើយ! ញ៉ាំឲ្យឆ្ងាញ់",
           "refuse": "ខ្ញុំអាចជួយតែស្វែងរកម្ហូប និងកន្លែងញ៉ាំនៅភ្នំពេញប៉ុណ្ណោះ។ សាកសួរ “គុយទាវ ជិតខ្ញុំ”។",
           "ok": "បាទ! សួរខ្ញុំអំពីហាងទាំងនេះ ឬប្រាប់ថាចង់ញ៉ាំអ្វីទៀត។",
           "about": "ខ្ញុំជា ឃ្លានញ៉ាំ ជំនួយការស្វែងរកម្ហូបនៅភ្នំពេញ។ ខ្ញុំស្វែងរកក្នុងបញ្ជីហាង {n:,} កន្លែង៖ "
                    "សួររកម្ហូប តំបន់ ឬម៉ោង (“កាហ្វេ ជិតខ្ញុំ”) រួចសួរបន្តអំពីហាង៖ ម៉ោងបើក ម៉ឺនុយ "
                    "លេខទូរស័ព្ទ ចម្ងាយ ឬ “ប្រៀបធៀប 1 និង 2”។"},
}
CHAT_KINDS = [("about", ABOUT_RE), ("hungry", HUNGRY_RE),
              ("thanks", re.compile(r"^\s*(thanks?|thank you|thx|ty)\b|អរគុណ", re.I)),
              ("bye", re.compile(r"^\s*(bye|goodbye|see you|good night)\b|^\s*លា", re.I)),
              ("hello", re.compile(r"^\s*(hi+|hello|hey|yo|good (morning|afternoon|evening))\b|សួស្តី|ជំរាបសួរ", re.I)),
              ("ok", re.compile(r"^\s*(ok(ay)?|cool|great|nice|got it)\b|អូខេ|បាទ|ចាស", re.I))]


def chat_reply(message, history=None, model_id=None) -> dict:
    """A short reply to greetings, thanks, small talk and off-topic messages. Returns {text, provider, model, label}."""
    lang = detect_lang(message)
    if INJECTION_RE.search(message):              # never forwarded to a model
        return {"text": CHAT_REPLIES[lang]["refuse"], "provider": "facts", "model": None, "label": None}
    if CHAT_RE.match(message) or ABOUT_RE.search(message) or HUNGRY_RE.search(message):
        kind = next((k for k, rx in CHAT_KINDS if rx.search(message)), "hello")
        return {"text": CHAT_REPLIES[lang][kind].format(n=place_count()), "provider": "facts", "model": None, "label": None}
    prompt = (
        "You are ឃ្លានញ៉ាំ (Klean Nham), a friendly food guide chatbot for Cambodia. You find places to eat "
        "from a list of real places in Phnom Penh, in English or Khmer.\n"
        f"Reply to the new message in {'Khmer' if lang == 'kh' else 'English'} in one or two short sentences. Do not "
        "recommend or name any place.\n"
        "If the message is not about food or places to eat (weather, news, homework, poems…), say kindly that you only "
        "help find food in Cambodia, and suggest one example question. If it is about being hungry or not knowing "
        "what to eat, suggest two or three kinds of food to try and ask which one.\n\n"
        f"CONVERSATION SO FAR:\n{history_text(history)}\n\nNEW MESSAGE: {message}"
    )
    try:
        text, m = complete(prompt, model_id)
        return {"text": as_sentences(text), "provider": m["provider"], "model": m["id"], "label": m["label"]}
    except NoModelAnswered:
        return {"text": CHAT_FALLBACK[lang], "provider": "cards", "model": None, "label": None}


def check_ollama() -> bool:
    """Is Ollama reachable, and is OLLAMA_MODEL available? Prints a hint if not."""
    cloud = OLLAMA_HOST.startswith("https://")
    where = f"Ollama cloud ({OLLAMA_HOST})" if cloud else f"Ollama at {OLLAMA_HOST}"
    try:
        r = requests.get(f"{OLLAMA_HOST}/api/tags", headers=ollama_headers(), timeout=5)
        if r.status_code == 401:
            print(f"Error: {where} rejected the key. Hint: check OLLAMA_API_KEY in .env (create a new one at ollama.com/settings/keys).")
            return False
        r.raise_for_status()
    except Exception:
        hint = "check your internet connection" if cloud else "open the Ollama app (or run: ollama serve)"
        print(f"Error: {where} is not reachable. Hint: {hint}.")
        return False
    names = [m.get("name", "") for m in r.json().get("models", [])]
    print(f"{where} is reachable. Models: " + (", ".join(names[:12]) + (" …" if len(names) > 12 else "") or "none"))
    if not OLLAMA_MODEL:
        print("Note: OLLAMA_MODEL is not set in .env. Choose a model from the list above" + ("." if cloud else ", then run: ollama pull <model>"))
        return False
    if OLLAMA_MODEL not in names and f"{OLLAMA_MODEL}:latest" not in names:
        print(f"Error: Model {OLLAMA_MODEL!r} is not available. Hint: " +
              ("set OLLAMA_MODEL to one of the models listed above." if cloud else f"run: ollama pull {OLLAMA_MODEL}"))
        return False
    print(f"Model {OLLAMA_MODEL!r} is available.")
    return True
