"""Telegram bot (python-telegram-bot v20+): formatter, handlers and app builder."""
import asyncio
import functools
import html
import io
import logging
import os
import re
import tempfile
import time
from collections import Counter, defaultdict, deque
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, quote_plus, urlencode

import numpy as np
import pandas as pd
from telegram import (BotCommand, BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, LinkPreviewOptions,
                      MenuButtonWebApp, ReplyKeyboardMarkup, ReplyKeyboardRemove, WebAppInfo)
from telegram.constants import ChatAction, ParseMode
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler
from telegram.ext import filters as tg_filters

from . import dishes, voice
from .config import ADMIN_IDS, GOOGLE_MAPS_API_KEY, MAX_VOICE_MB, MAX_VOICE_SECONDS, RATE_LIMIT_PER_MIN, TZ, WEBAPP_URL
from .llm import (expand_search, CONTEXT_PLACES, DEFAULT_MODEL_ID, HISTORY_TURNS, MODELS, MODELS_BY_ID, NO_LLM, answer_followup, no_match,
                  asked_fields, chat_reply, followup_origin, fmt_hours, fmt_price, menu_items, menu_line, plan_turn, safe_error,
                  search_answer, search_lead, unverified_note, is_more_request)
from . import search as search_module
from .search import (search_with_retry, detect_lang, dish_keys, geocode_place, haversine_km, is_open_at,
                     matching_dishes,
                     parse_query_filters, HOME_CITY, PLACE_NAMES_KH)

log = logging.getLogger("food_search.bot")


def maps_url(lat, lng, name="", city="") -> str:
    """Link behind every map button. With GOOGLE_MAPS_API_KEY and a public https WEBAPP_URL it goes through our
    /api/go/map, which looks up the Google place id on the click and opens the exact listing (nothing is looked up
    while searching, so results stay fast). Otherwise it is the plain Google Maps link below."""
    name_clean = re.sub(r"\s+", " ", str(name or "")).strip()
    if GOOGLE_MAPS_API_KEY and WEBAPP_URL.startswith("https://") and name_clean and not (pd.isna(lat) or pd.isna(lng)):
        return f"{WEBAPP_URL}/api/go/map?" + urlencode({"name": name_clean, "lat": f"{lat:.6f}", "lng": f"{lng:.6f}", "city": city or ""})
    return direct_maps_url(lat, lng, name, city)


def direct_maps_url(lat, lng, name="", city="") -> str:
    """Google Maps link that opens the place itself (its listing with rating, photos and hours), not just a pin.
    The name is what is searched; the coordinates only centre the map, so a chain opens its closest branch."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    has_xy = not (pd.isna(lat) or pd.isna(lng))
    if not name:
        return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lng:.6f}" if has_xy else "https://www.google.com/maps"
    where = f"{name} {city or HOME_CITY}"
    if not has_xy:
        return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(where)
    return f"https://www.google.com/maps/search/{quote(where, safe='')}/@{lat:.6f},{lng:.6f},17z"


TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")


def _md_inline(line) -> str:
    """One line of light Markdown -> Telegram HTML: escaped < > &, **bold**, [text](https://link), "- " bullets."""
    line = html.escape(line, quote=False)
    line = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", lambda m: f'<a href="{m[2].replace(chr(34), "%22")}">{m[1]}</a>', line)
    line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
    line = re.sub(r"^\s*[*-]\s+", "• ", line)
    return re.sub(r"(?<![<\w])\*|\*(?![\w>])", "", line)


def _table_lines(rows) -> list:
    """Telegram has no tables: '| 1 | Costa | $2 | 07:00–22:00 |' -> '• <b>1. Costa</b> — Price: $2 · Hours: 07:00–22:00'."""
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    cells = [c for c in cells if not all(re.fullmatch(r":?-{2,}:?", x) for x in c)]     # the |---| line
    if len(cells) < 2:
        return [_md_inline(r) for r in rows]
    head, out = cells[0], []
    for c in cells[1:]:
        name = f"{c[0]}. {c[1]}" if len(c) > 1 and c[0].isdigit() else c[0]
        rest = [f"{h}: {v}" for h, v in zip(head[2:], c[2:]) if v and v != "—"] if c[0].isdigit() else \
               [f"{h}: {v}" for h, v in zip(head[1:], c[1:]) if v and v != "—"]
        out.append(f"• **{name}**" + (" — " + " · ".join(rest) if rest else ""))
    return [_md_inline(x) for x in out]


def llm_to_telegram_html(text) -> str:
    """Answers use light Markdown (bold, bullets, links, tables); Telegram HTML mode has <b> and <a> but no tables."""
    lines, out, i = text.strip().split("\n"), [], 0
    while i < len(lines):
        if TABLE_ROW_RE.match(lines[i]):
            block = []
            while i < len(lines) and TABLE_ROW_RE.match(lines[i]):
                block.append(lines[i])
                i += 1
            out.extend(_table_lines(block))
            continue
        if lines[i].startswith("— = ") and any(TABLE_ROW_RE.match(x) for x in lines):
            lines[i] = ""                                     # the legend: empty cells are left out here
        out.append(_md_inline(lines[i]))
        i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


SOURCE_LABELS = {"openstreetmap": "OpenStreetMap", "telegram": "Telegram channel", "telegram-public": "Telegram channel",
                 "facebook": "Facebook page", "survey": "Field survey", "overture": "Overture Maps (Meta)"}


def page_label(url) -> str:
    """'facebook' or 'website' for a seller's page link; empty when it is not a real http(s) link."""
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return ""
    host = url.split("/")[2].lower()
    return "facebook" if host.endswith(("facebook.com", "fb.com")) else "website"


# Data attribution is not repeated in every message; it lives in the /about text
FOOTER_TEXT = {"en": {"from": "From {where}", "me": "your location"},
               "kh": {"from": "ចម្ងាយគិតពី{where}", "me": "ទីតាំងរបស់អ្នក"}}
NO_LLM_LABEL = "No AI (results only)"


def fmt_km(km) -> str:
    return f"{round(km * 100) * 10:.0f} m" if km < 1 else f"{km:.1f} km"


def place_card(i, r, lang="en", hour_now=None, with_menu=False, keys=()) -> str:
    """One place, three short lines at most:
    <b>1. Name</b> · 0.6 km
    Coffee · Chroy Changvar · Facebook
    07:00–17:00 · open now · $2.00 · ★ 4.5      (only the facts we know)"""
    esc = lambda x: html.escape(str(x), quote=False)
    title = f"<b>{i}. {esc(r.name)}</b>"
    if pd.notna(getattr(r, "distance_km", np.nan)):
        title += f" · {fmt_km(r.distance_km)}"
    dish = ((r.dish_kh if lang == "kh" and r.dish_kh else r.dish_en) or "").replace(";", ",").replace("_", " ").strip()
    sub = []
    if dish and dish.lower() not in str(r.name).lower():          # "Starbucks Coffee": no extra "coffee"
        sub.append(esc(dish[:1].upper() + dish[1:]))
    if r.area:
        area_name = PLACE_NAMES_KH.get(r.area, r.area) if lang == "kh" else r.area
        sub.append(esc(area_name))
    url = str(getattr(r, "page_url", "") or "").strip()
    kind = page_label(url)
    if kind:
        sub.append(f'<a href="{html.escape(url, quote=True)}">{"Facebook" if kind == "facebook" else "Website"}</a>')
    facts = []
    if pd.notna(r.open_hour) and pd.notna(r.close_hour):
        facts.append(fmt_hours(r.open_hour, r.close_hour))
        if hour_now is not None and is_open_at(r.open_hour, r.close_hour, hour_now):
            facts.append("open now" if lang != "kh" else "កំពុងបើក")
    if pd.notna(r.price_usd):
        facts.append(fmt_price(r.price_usd))
    if pd.notna(r.rating):
        facts.append(f"★ {r.rating:.1f}")
    lines = [title] + [" · ".join(x) for x in (sub, facts) if x]
    matched = matching_dishes(menu_items(r), keys, max_price=getattr(r, "dish_budget", None)) if keys and not with_menu else []
    if matched:                                    # the dish asked for, on its menu: why this place was found
        lines.append(("Menu: " if lang != "kh" else "ម៉ឺនុយ៖ ") + " · ".join(esc(menu_line(it, lang)) for it in matched))
    if with_menu:                                  # "9K Foods menu": the dishes, one per line
        items = menu_items(r)
        if items:
            lines.append("Menu:" if lang != "kh" else "ម៉ឺនុយ៖")
            lines += [f"• {esc(menu_line(it, lang))}" for it in items[:15]]
            if len(items) > 15:
                lines.append(f"… +{len(items) - 15}")
    return "\n".join(lines)


def footer_line(shown, lang="en", origin="") -> str:
    """One quiet line: where distances are measured from (data credits live in /about)."""
    words = FOOTER_TEXT.get(lang, FOOTER_TEXT["en"])
    parts = []
    if origin:
        parts.append(words["from"].format(where=words["me"] if origin == "me" else html.escape(origin, quote=False)))
    return f"<i>{' · '.join(parts)}</i>" if parts else ""


def format_telegram(results, lang="en", start=0, max_items=5, origin="", with_menu=False) -> str:
    """Compact Telegram HTML list: numbered places + one footer line. Map links are the buttons below the message."""
    if results is None or len(results) == 0:
        return html.escape(no_match(lang, results), quote=False)
    now = datetime.now(TZ)
    shown = results.iloc[start:start + max_items]
    keys = results.attrs.get("budget_keys") or dish_keys(results.attrs.get("query_text", ""))
    cards = [place_card(i, r, lang, now.hour + now.minute / 60, with_menu, keys)
             for i, r in enumerate(shown.itertuples(), start + 1)]
    footer = footer_line(shown, lang, origin)
    return "\n\n".join(cards + ([footer] if footer else []))


HELP_EN = (
    "Klean Nham – Cambodian food search bot\n"
    "Send a dish name, e.g. 'curry noodle', 'kuy teav open now', 'bbq under $5'.\n"
    "Add 'near me' (I ask for your location) or 'near <place>', e.g. 'pizza near me', 'coffee near CADT'.\n"
    "Name a khan (district) of Phnom Penh, e.g. 'pizza in BKK1', 'coffee in Toul Kork'.\n"
    "Every result shows its distance, price, rating, map link, Facebook page or website, and data source when known. You can also send a food photo.\n"
    "Then just keep chatting: 'is the first one open now?', 'how far is number 2?', 'any cheaper ones?', 'pizza instead'.\n"
    "/new – start a new conversation · /setlocation <place> – tell me where you are · /model – choose the AI model · "
    "/voice – voice settings · /language – English or Khmer · /privacy – how your data is used · "
    "/deleteme – forget my location\n"
    "Or send a voice message (Khmer or English), then choose a text or a voice answer.\n"
    "Place data: © OpenStreetMap contributors (ODbL); data from Meta, via the Overture Maps Foundation (CDLA Permissive 2.0)"
)
HELP_KH = (
    "ឃ្លានញ៉ាំ (Klean Nham) – បូតស្វែងរកម្ហូបខ្មែរ\n"
    "សូមផ្ញើឈ្មោះម្ហូប ឧ. 'នំបញ្ចុក', 'គុយទាវ ថោក'។\n"
    "សរសេរ 'ជិតខ្ញុំ' ឬ 'near <ទីកន្លែង>' ដើម្បីដឹងចម្ងាយ ឬផ្ញើ រូបម្ហូប។\n"
    "ដាក់ឈ្មោះខណ្ឌក្នុងភ្នំពេញ ឧ. 'កាហ្វេ នៅទួលគោក'។\n"
    "បន្ទាប់មកសួរបន្តបាន ឧ. 'ហាងទីមួយបើកឥឡូវទេ?'\n"
    "/new – ការសន្ទនាថ្មី · /setlocation – ប្រាប់ទីតាំង · /voice – សំឡេង · /language – ភាសាខ្មែរ ឬអង់គ្លេស · "
    "/privacy – ទិន្នន័យរបស់អ្នក · /deleteme – លុបទីតាំង"
)
HELP_TEXT = HELP_EN + "\n\n" + HELP_KH
PRIVACY_TEXT = (
    "No account needed. "
    "Your location stays in memory until /deleteme or a bot restart. Uploaded photos are deleted after processing. A place name after 'near' (e.g. CADT) is sent to OpenStreetMap's "
    "map search to find its coordinates; your own coordinates are never sent there. Distances (not coordinates) can "
    "be part of the question sent to the AI model that writes the short summary. A voice message is sent to Google "
    "(Gemini) to be turned into text, and is not stored.\n\n"
    "មិនចាំបាច់មានគណនីទេ។ ទីតាំង និងរូបថតរបស់អ្នក ប្រើតែដើម្បីឆ្លើយតបប៉ុណ្ណោះ ហើយមិនត្រូវបានរក្សាទុកទេ។ "
)
RATE_LIMIT_TEXT = {"en": "Too many requests – please wait a minute.",
                   "kh": "សំណើច្រើនពេក។ សូមរង់ចាំមួយនាទី។"}

# ---------- language: /language sets English or Khmer for everything; Auto (default) = the language of each message ----------

UI = {   # the bot's own words, in both languages
    "en": {"know": "What would you like to know?", "recipe": "How to make it", "time": "Cooking time",
           "other_guesses": "Other possible dishes", "where": "Where to eat it",
           "more": "More results", "no_more": "No more results.", "more_first": "Tell me what you would like to eat first, for example “kuy teav in Toul Kork”. Then say “more” and I show the next places.", "share": "Share my location",
           "ask_loc": "Where are you? Tap the closest landmark below, or just type a place (e.g. CADT, Toul Kork, "
                      "Aeon Mall 1). It is kept in memory only, for this chat.",
           "share_loc": "On a phone you can also share your exact location with the button below (not on a computer).",
           "full_recipe": "Full recipe on {source}",
           "home_recipe": "Typical Cambodian home recipe: every family makes it a little differently, times are approximate.",
           "new": "New conversation. What would you like to eat?",
           "loc_got": "Location received (kept in memory only, /deleteme forgets it).",
           "searching": " Searching…", "send_dish": " Now send a dish name.",
           "spot": "Your location is now near {name} (kept in memory only, /deleteme forgets it).",
           "try": " Now try: pizza near me", "from": "OK, from {place}. Searching…",
           "not_found": "I couldn't find “{place}” on the map. Tap a landmark above, or try its full name.",
           "no_map": "I could not find “{place}” on the map, so there are no distances. Try the full name, or say "
                     "'near me'.",
           "photo_off": "Photo search is not set up yet. Please type the dish name instead."},
    "kh": {"know": "តើអ្នកចង់ដឹងអ្វី?", "recipe": "របៀបធ្វើ", "time": "រយៈពេលចម្អិន", "where": "ញ៉ាំនៅណា",
           "other_guesses": "ម្ហូបផ្សេងទៀតដែលអាចជាទៅរួច", "more": "លទ្ធផលបន្ថែម",
           "no_more": "មិនមានលទ្ធផលទៀតទេ។", "more_first": "សូមប្រាប់ខ្ញុំជាមុនសិនថាចង់ញ៉ាំអ្វី ឧ. “គុយទាវ ទួលគោក” រួចនិយាយថា “បន្ថែម” ខ្ញុំនឹងបង្ហាញកន្លែងបន្ទាប់។", "share": "ចែករំលែកទីតាំងរបស់ខ្ញុំ",
           "ask_loc": "តើអ្នកនៅឯណា? សូមជ្រើសរើសទីតាំងខាងក្រោម ឬវាយឈ្មោះទីកន្លែង (ឧ. CADT, ទួលគោក)។ "
                      "វារក្សាទុកតែក្នុងអង្គចងចាំ សម្រាប់ការសន្ទនានេះ។",
           "share_loc": "នៅលើទូរស័ព្ទ អ្នកក៏អាចចែករំលែកទីតាំងពិតប្រាកដ ដោយចុចប៊ូតុងខាងក្រោម (មិនមែនលើកុំព្យូទ័រ)។",
           "full_recipe": "រូបមន្តពេញនៅ {source}",
           "home_recipe": "រូបមន្តធ្វើតាមផ្ទះបែបខ្មែរ៖ គ្រួសារនីមួយៗធ្វើខុសគ្នាបន្តិច ហើយពេលវេលាគ្រាន់តែប្រហាក់ប្រហែល។",
           "new": "ការសន្ទនាថ្មី។ តើអ្នកចង់ញ៉ាំអ្វី?",
           "loc_got": "បានទទួលទីតាំង (រក្សាទុកតែក្នុងអង្គចងចាំ /deleteme លុបវាចោល)។",
           "searching": " កំពុងស្វែងរក…", "send_dish": " សូមផ្ញើឈ្មោះម្ហូប។",
           "spot": "ទីតាំងរបស់អ្នកឥឡូវនៅជិត {name} (រក្សាទុកតែក្នុងអង្គចងចាំ /deleteme លុបវាចោល)។",
           "try": " សាកល្បង៖ ភីហ្សា ជិតខ្ញុំ", "from": "យល់ព្រម ពី {place}។ កំពុងស្វែងរក…",
           "not_found": "ខ្ញុំរកមិនឃើញ “{place}” លើផែនទីទេ។ សូមចុចទីតាំងខាងលើ ឬសាកឈ្មោះពេញ។",
           "no_map": "ខ្ញុំរកមិនឃើញ “{place}” លើផែនទីទេ ដូច្នេះគ្មានចម្ងាយទេ។ សាកឈ្មោះពេញ ឬនិយាយ 'ជិតខ្ញុំ'។",
           "photo_off": "ការស្វែងរកតាមរូបថតមិនទាន់ដំណើរការទេ។ សូមវាយឈ្មោះម្ហូបជំនួសវិញ។"},
}
LANG_LABELS = {"auto": "Auto / ស្វ័យប្រវត្តិ", "en": "English", "kh": "ខ្មែរ"}
LANG_WORDS = {"auto": "auto", "en": "en", "eng": "en", "english": "en", "អង់គ្លេស": "en", "kh": "kh", "km": "kh",
              "khmer": "kh", "ខ្មែរ": "kh", "ស្វ័យប្រវត្តិ": "auto"}
LANG_ASK = "Language / ភាសា\nWhich language should I use? / តើខ្ញុំគួរប្រើភាសាអ្វី?"
LANG_SET = {"auto": "Auto: I answer in the language you write in.\nស្វ័យប្រវត្តិ៖ ខ្ញុំឆ្លើយតាមភាសាដែលអ្នកសរសេរ។",
            "en": "English: I will answer in English, even when you write in Khmer.",
            "kh": "ខ្មែរ៖ ខ្ញុំនឹងឆ្លើយជាភាសាខ្មែរ ទោះបីអ្នកសរសេរជាភាសាអង់គ្លេសក៏ដោយ។"}


def chosen_lang(context):
    """'en' or 'kh' when the user picked one with /language, else None (Auto)."""
    lang = context.user_data.get("lang")
    return lang if lang in ("en", "kh") else None


def reply_lang(context, text="") -> str:
    """The language of the next answer: the chosen one, else the message's, else the language of the last answer."""
    return chosen_lang(context) or (detect_lang(text) if text else context.user_data.get("last_lang") or "en")


def ui(context, key, lang=None, **kw) -> str:
    """One of the bot's own texts: in `lang`, else the chosen language; in Auto mode both, English first."""
    lang = lang or chosen_lang(context)
    if lang:
        return UI[lang][key].format(**kw)
    return UI["en"][key].format(**kw) + "\n" + UI["kh"][key].format(**kw)


def follows_language(handler):
    """While a handler runs, every answer it builds uses the language the user chose with /language (see
    search.ANSWER_LANG; Auto = no choice: each message's own language)."""
    @functools.wraps(handler)
    async def run(update, context):
        token = search_module.ANSWER_LANG.set(chosen_lang(context))
        try:
            return await handler(update, context)
        finally:
            search_module.ANSWER_LANG.reset(token)
    return run


STATS = Counter()           # in-memory counters for /stats (no message text, no ids)
_seen_users = set()
_user_hits = defaultdict(deque)


def allow_request(user_id, now=None) -> bool:
    """Sliding-window rate limit: RATE_LIMIT_PER_MIN requests per user per 60 s."""
    now = time.monotonic() if now is None else now
    hits = _user_hits[user_id]
    while hits and now - hits[0] > 60:
        hits.popleft()
    if len(hits) >= RATE_LIMIT_PER_MIN:
        return False
    hits.append(now)
    return True


async def _guard(update, kind) -> bool:
    """Count the request and enforce the rate limit."""
    uid = update.effective_user.id
    _seen_users.add(uid)
    STATS[kind] += 1
    if not allow_request(uid):
        STATS["rate_limited"] += 1
        lang = search_module.ANSWER_LANG.get()
        await update.effective_message.reply_text(RATE_LIMIT_TEXT[lang] if lang else " / ".join(RATE_LIMIT_TEXT.values()))
        return False
    return True


def map_buttons(numbered):
    """[(number, row), ...] -> Google Maps buttons, numbered like the list, two per row."""
    short = lambda name: name if len(name) <= 20 else name[:19].rstrip() + "…"
    buttons = [InlineKeyboardButton(f"{n}. {short(str(r.name))}", url=maps_url(r.lat, r.lng, r.name, getattr(r, "city", ""))) for n, r in numbered]
    return [buttons[k:k + 2] for k in range(0, len(buttons), 2)]


def results_keyboard(results, start=0, max_items=5, lang="en"):
    """A Google Maps button per shown place (numbered like the list, two per row) + 'More results'."""
    rows = map_buttons(list(enumerate(results.iloc[start:start + max_items].itertuples(), start + 1)))
    if len(results) > start + max_items:
        rows.append([InlineKeyboardButton(UI[lang]["more"], callback_data="more")])
    return InlineKeyboardMarkup(rows) if rows else None


NEAR_SPOTS = [   # (button label, lat, lng): well-known landmarks, so "near me" also works where sharing a location does not
    ("Independence Monument", 11.5564, 104.9282), ("Royal Palace", 11.5638, 104.9301),
    ("Wat Phnom", 11.5761, 104.9232), ("Central Market", 11.5696, 104.9211),
    ("Russian Market", 11.5405, 104.9147), ("Olympic Stadium", 11.5584, 104.9122),
    ("AEON Mall 1", 11.5481, 104.9326), ("AEON Mall Sen Sok", 11.6002, 104.8854),
    ("ITC", 11.5706, 104.8980), ("CADT", 11.6537, 104.9117),
]


def spots_keyboard():
    """Ten landmark buttons, two per row. Tapping one sets 'where I am' (see spot_callback)."""
    buttons = [InlineKeyboardButton(name, callback_data=f"spot:{i}") for i, (name, _, _) in enumerate(NEAR_SPOTS)]
    return InlineKeyboardMarkup([buttons[i:i + 2] for i in range(0, len(buttons), 2)])


def location_keyboard(context=None):
    """A one-tap 'share my location' button (works in the phone apps)."""
    label = UI[chosen_lang(context) or "en"]["share"] if context is not None else UI["en"]["share"]
    return ReplyKeyboardMarkup([[KeyboardButton(label, request_location=True)]],
                               resize_keyboard=True, one_time_keyboard=True)


def webapp_ready() -> bool:
    return WEBAPP_URL.startswith("https://")     # Telegram opens Mini Apps over HTTPS only


def webapp_keyboard():
    if not webapp_ready():
        return None
    return InlineKeyboardMarkup([[InlineKeyboardButton("Open the app / បើកកម្មវិធី", web_app=WebAppInfo(url=WEBAPP_URL))]])


@follows_language
async def start_cmd(update, context):
    lang = chosen_lang(context)
    text = HELP_EN if lang == "en" else HELP_KH if lang == "kh" else HELP_TEXT
    await update.message.reply_text(text, reply_markup=webapp_keyboard())


async def app_cmd(update, context):
    if not webapp_ready():
        await update.message.reply_text("The app is not online yet. Send a dish name here instead.")
        return
    await update.message.reply_text("Search with the app: / ស្វែងរកតាមកម្មវិធី៖", reply_markup=webapp_keyboard())


BOT_PROFILE = {   # (keys are Telegram language codes: "km" is the ISO code for Khmer) what Telegram shows on the bot's profile and in an empty chat (set at every start; cheap and idempotent)
    None: {"description": "Klean Nham: Find food in Phnom Penh. Send a dish, a place or a time, in English or Khmer, e.g. “kuy teav”, "
                          "“coffee near me”, “pizza in Toul Kork”, “coffee in BKK1”. Answers come only from our list of places, so nothing "
                          "is made up.",
           "short": "Klean Nham: Find food in Phnom Penh, in English or Khmer. Answers only from real places.",
           "commands": [("start", "How to use the bot"), ("new", "Start a new conversation"), ("model", "Choose the AI model"),
                        ("voice", "Voice: who reads, text or voice"), ("language", "Language: English or Khmer"),
                        ("setlocation", "Tell me where you are"),

                        ("privacy", "How your data is used"), ("deleteme", "Forget my location")]},
    "km": {"description": "ឃ្លានញ៉ាំ (Klean Nham)៖ ស្វែងរកម្ហូបក្នុងរាជធានីភ្នំពេញ។ ផ្ញើឈ្មោះម្ហូប ទីកន្លែង ឬម៉ោង ជាភាសាខ្មែរ ឬអង់គ្លេស ឧ. “គុយទាវ” "
                          "“កាហ្វេ ជិតខ្ញុំ”។ ចម្លើយមកពីបញ្ជីហាងពិតប្រាកដរបស់យើងតែប៉ុណ្ណោះ។",
           "short": "ឃ្លានញ៉ាំ (Klean Nham)៖ ស្វែងរកម្ហូបក្នុងរាជធានីភ្នំពេញ ជាភាសាខ្មែរ ឬអង់គ្លេស។",
           "commands": [("start", "របៀបប្រើបូត"), ("new", "ចាប់ផ្តើមការសន្ទនាថ្មី"), ("model", "ជ្រើសរើសម៉ូដែល AI"),
                        ("voice", "សំឡេង៖ ស្រី/ប្រុស អក្សរ ឬសំឡេង"), ("language", "ភាសា៖ ខ្មែរ ឬអង់គ្លេស"),
                        ("setlocation", "ប្រាប់ទីតាំងរបស់អ្នក"),

                        ("privacy", "របៀបប្រើទិន្នន័យរបស់អ្នក"), ("deleteme", "លុបទីតាំងរបស់ខ្ញុំ")]},
}


def bot_commands(lang) -> list:
    """The / menu in English (lang None or 'en') or Khmer ('km' or 'kh')."""
    khmer = lang in ("km", "kh")
    p = BOT_PROFILE["km" if khmer else None]
    return list(p["commands"]) + ([("app", "បើកកម្មវិធី" if khmer else "Open the app")] if webapp_ready() else [])


async def setup_bot(app):
    """Bot profile text, the / command menu, and the 'Open app' button (when WEBAPP_URL is an https:// address)."""
    bot = app.bot
    for lang, p in BOT_PROFILE.items():
        commands = bot_commands(lang)
        try:
            await bot.set_my_commands([BotCommand(c, d) for c, d in commands], language_code=lang)
            await bot.set_my_description(p["description"], language_code=lang)
            await bot.set_my_short_description(p["short"], language_code=lang)
        except Exception as e:
            log.warning("could not set the bot profile (%s)", safe_error(e))
    if webapp_ready():
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp("Open app", WebAppInfo(url=WEBAPP_URL)))
        except Exception as e:
            log.warning("could not set the menu button (%s)", safe_error(e))


def models_keyboard(current):
    """One button per model from LLM_MODELS + 'No AI'; the current choice has a ✓."""
    choices = [(m["id"], m["label"]) for m in MODELS] + [(NO_LLM, NO_LLM_LABEL)]
    return InlineKeyboardMarkup([[InlineKeyboardButton(("✓ " if mid == current else "") + label, callback_data=f"model:{i}")]
                                 for i, (mid, label) in enumerate(choices)])


def current_model(context):
    return context.user_data.get("model") or DEFAULT_MODEL_ID


async def model_cmd(update, context):
    await update.message.reply_text(
        "Which AI model should write the short answer? Every answer still comes only from the places I find. "
        "If a model is busy, another one from the list answers.\nជ្រើសរើសម៉ូដែល AI៖",
        reply_markup=models_keyboard(current_model(context)))


async def model_callback(update, context):
    q = update.callback_query
    choices = [m["id"] for m in MODELS] + [NO_LLM]
    try:
        chosen = choices[int(q.data.split(":", 1)[1])]
    except (ValueError, IndexError):
        await q.answer()
        return
    context.user_data["model"] = chosen                      # memory only, per user
    label = MODELS_BY_ID[chosen]["label"] if chosen in MODELS_BY_ID else NO_LLM_LABEL
    await q.answer(f"✓ {label}")
    try:
        await q.edit_message_reply_markup(reply_markup=models_keyboard(chosen))
    except Exception:
        pass                                                  # "message is not modified" when tapping the same model


async def privacy_cmd(update, context):
    await update.message.reply_text(PRIVACY_TEXT)


async def deleteme_cmd(update, context):
    await clear_pending_voice(context)
    context.user_data.clear()                # location + last results
    await update.message.reply_text("Your saved location was deleted. / ទីតាំងរបស់អ្នកត្រូវបានលុប។")


@follows_language
async def setlocation_cmd(update, context):
    place = " ".join(context.args or []).strip()[:60]
    if not place:
        await update.message.reply_text("Type /setlocation and where you are, e.g. /setlocation CADT or /setlocation Aeon Mall Sen Sok, "
                                        "or tap a landmark.\nឧទាហរណ៍៖ /setlocation CADT", reply_markup=spots_keyboard())
        return
    if not await _guard(update, "locations"):
        return
    spot = await asyncio.to_thread(geocode_place, place)
    if not spot:
        await update.message.reply_text(f"I could not find “{place}” on the map. Try the full name, or share your location.")
        return
    context.user_data["location"] = spot                       # memory only
    pending = context.user_data.pop("pending_query", None)
    await update.message.reply_text(f"Your location is now {place} (kept in memory only, /deleteme forgets it)."
                                    + (" Searching…" if pending else " Now try: pizza near me"),
                                    reply_markup=ReplyKeyboardRemove())
    if pending:
        await run_query(update.message, context, pending, spot)


async def stats_cmd(update, context):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("Admins only.")
        return
    lines = [f"{k}: {v}" for k, v in sorted(STATS.items())] + [f"unique users: {len(_seen_users)}"]
    await update.message.reply_text("Bot stats (since start)\n" + "\n".join(lines))


async def send_results(message, context, results, lang, intro="", warning="", origin="", with_menu=False):
    """intro = the LLM summary; warning = a problem worth reading first; origin = where distances are measured from."""
    context.user_data.update(last_results=results, last_lang=lang, offset=0, last_origin=origin)
    head = "\n\n".join(x for x in (intro, warning) if x)
    text = (head + "\n\n" if head else "") + format_telegram(results, lang, origin=origin, with_menu=with_menu)
    if len(text) > TG_MAX_CHARS:
        text = text[:TG_MAX_CHARS].rsplit("\n", 1)[0] + "\n…"
    if hasattr(message, "say"):                  # a voice answer: the short sentence and the first names are read out
        await message.say(re.sub(r"<[^>]+>", "", intro) or search_lead(results, lang) if len(results) else "",
                          [str(r.name) for r in results.head(3).itertuples()] if len(results) else ())
    await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=results_keyboard(results, lang=lang),
                             link_preview_options=LinkPreviewOptions(is_disabled=True))


async def run_query(message, context, query, user_loc=None, rewritten=False):
    """Search, have the AI answer from the places found (RAG) and reply. Used for text queries and for 'near me' after a location share.
    rewritten = the query was built from the conversation ('any cheaper ones?' -> 'cheap pizza near me'): say so."""
    lang = detect_lang(query)
    _, flt = parse_query_filters(query)
    near, origin, warning = flt.get("near"), "", ""
    if near and near != "me":                # "pizza near CADT": look the place up on OpenStreetMap
        spot = await asyncio.to_thread(geocode_place, near, flt.get("city"))
        i = query.lower().rfind(near.lower())
        typed = query[i:i + len(near)] if i >= 0 else near.title()     # the user's spelling: "CADT", not "Cadt"
        if spot:
            user_loc, origin = spot, typed
        else:
            user_loc = None
            warning = ui(context, "no_map", lang, place=html.escape(typed, quote=False))
    elif user_loc:
        origin = "me"
    # multi-query + HyDE (the plan usually wrote the wordings already), and a second try when nothing is found
    expansion = await asyncio.to_thread(expand_search, query, context.user_data.get("model"))
    results = await asyncio.to_thread(search_with_retry, query, 15, user_loc, expansion.get("variants"),
                                      expansion.get("hyde"))
    unchecked = unverified_note(results, lang)               # "under $5" when the data has no prices for these places
    if unchecked:
        warning = "\n".join(x for x in (warning, f"{html.escape(unchecked, quote=False)}") if x)
    llm_query = query
    if near and not user_loc:                        # no place to measure from: do not ask the AI about distances
        llm_query = parse_query_filters(query)[0] or query
    gen = await asyncio.to_thread(search_answer, llm_query, results, context.user_data.get("model"), lang,
                                  origin or None)
    lead = gen["text"] if len(results) else ""       # nothing found: the reply below says so
    intro = html.escape(lead, quote=False) if gen["provider"] == "facts" else llm_to_telegram_html(lead)
    if rewritten:
        intro = f"<i>{html.escape(query, quote=False)}</i>" + (f"\n\n{intro}" if intro else "")
    # a named place and "menu" / "what does it have": its dishes under the card
    with_menu = bool(results.attrs.get("filters", {}).get("named_place")) and "menu" in asked_fields(query)
    await send_results(message, context, results, lang, intro, warning, origin, with_menu)
    context.user_data["last_query"] = query
    remember(context, "assistant", lead + " Places shown: " + places_summary(results.head(5)))


# ---------- conversation memory (per chat, in memory only; /new or /deleteme clears it) ----------

def remember(context, role, text):
    """Adds a message to this chat's short history (the last HISTORY_TURNS exchanges)."""
    history = context.user_data.setdefault("history", [])
    history.append({"role": role, "text": " ".join(str(text).split())[:500]})
    del history[:-HISTORY_TURNS * 2]


def places_summary(rows, start=1) -> str:
    return "; ".join(f"{n}. {r.name} ({', '.join(x for x in (r.dish_en, r.area) if x)})"
                     for n, r in enumerate(rows.itertuples(), start))


def shown_places(context):
    """The places the user has seen, numbered as shown (the first 5, plus any 'More results'), or None."""
    results = context.user_data.get("last_results")
    if results is None or len(results) == 0:
        return None
    return results.iloc[:min(context.user_data.get("offset", 0) + 5, CONTEXT_PLACES)]


CONVERSATION_KEYS = ("history", "last_results", "last_query", "offset", "last_origin", "pending_query", "dish", "last_lang")


@follows_language
async def new_cmd(update, context):
    await clear_pending_voice(context)
    for key in CONVERSATION_KEYS:
        context.user_data.pop(key, None)                     # keeps the location and the chosen model
    await update.message.reply_text(ui(context, "new"))


class Speaker:
    """Wraps a Telegram message for a voice answer: the first plain reply goes out as a voice note (its text as the
    caption); a reply with cards or buttons is sent as text, with the short sentence spoken before it. Anything the
    wrapper does not know is passed to the message."""
    def __init__(self, message, context):
        self._m, self._gender, self._said = message, voice.valid_gender(context.user_data.get("voice_gender")), False

    def __getattr__(self, name):
        return getattr(self._m, name)

    async def _voice(self, text, caption=None, parse_mode=None):
        """Sends `text` as a voice note; True when it worked (no voice available -> the text is sent as usual)."""
        await self._m.reply_chat_action(ChatAction.RECORD_VOICE)
        audio = await asyncio.to_thread(voice.speak, text, None, self._gender)
        if not audio:
            return None
        note = io.BytesIO(audio)
        note.name = "answer.mp3"
        return await self._m.reply_voice(note, caption=caption, parse_mode=parse_mode if caption else None)

    async def say(self, text, names=()):
        """The short sentence of a list of places, spoken once, before the cards."""
        if not self._said and (spoken := voice.spoken_summary(text, names)):
            self._said = True
            await self._voice(spoken)

    async def reply_text(self, text, **kw):
        if self._said:
            return await self._m.reply_text(text, **kw)
        self._said = True
        plain = voice.spoken_summary(text)
        if not plain:
            return await self._m.reply_text(text, **kw)
        if kw.get("reply_markup") is None and len(text) <= 1000:       # a plain answer: voice, text as its caption
            sent = await self._voice(plain, caption=text, parse_mode=kw.get("parse_mode"))
            return sent or await self._m.reply_text(text, **kw)
        await self._voice(plain)
        return await self._m.reply_text(text, **kw)


@follows_language
async def text_handler(update, context):
    if not await _guard(update, "text_queries"):
        return
    await handle_text(update.message, context, update.message.text.strip()[:200])


async def handle_text(message, context, query, speak=False):
    """A typed question, or a spoken one after it was turned into text (speak=True: the answer is read aloud)."""
    if speak and voice.available():
        message = Speaker(message, context)
    log.info("text query (lang=%s, %d chars)", detect_lang(query), len(query))   # never log text together with ids
    if context.user_data.get("pending_query") and await answer_where(message, context, query):
        return                                   # "CADT" typed after "Where are you?": the search runs from there
    await context.bot.send_chat_action(message.chat_id, ChatAction.TYPING)
    history = list(context.user_data.get("history", []))
    shown, model = shown_places(context), context.user_data.get("model")
    focus, named = context.user_data.get("dish"), dishes.find_dish(query)
    if is_more_request(query):                   # "more", "continue", "next": the next places, as the button does
        remember(context, "user", query)
        await send_more(message, context)
        return
    if dishes.recipe_intent(query, has_dish=bool(named or focus)):      # "how do I make it?", "how long?"
        remember(context, "user", query)
        await send_recipe_answer(message, context, query, named or focus)
        return
    about = dishes.about_intent(query) or dishes.about_focus(query, focus)
    if about:                                     # "do u know amok?", "what is this?" after a photo: the dish
        remember(context, "user", query)
        lang = detect_lang(query)
        await send_dish(message, context, dishes.dish_json(about), lead=dishes.about_answer(about, lang, query), lang=lang)
        return
    query = dishes.resolve_reference(query, focus)    # "where can I eat it?" after a photo of pizza
    plan = await asyncio.to_thread(plan_turn, query, history, shown, model, context.user_data.get("last_query"))
    remember(context, "user", query)

    if plan["action"] == "chat":
        out = await asyncio.to_thread(chat_reply, query, history, model)
        await message.reply_text(llm_to_telegram_html(out["text"]), parse_mode=ParseMode.HTML)
        remember(context, "assistant", out["text"])
        return

    if plan["action"] == "followup" and shown is not None:     # about the places already shown: no new search
        origin = context.user_data.get("last_origin")
        landmark = followup_origin(query)
        spot = await asyncio.to_thread(geocode_place, landmark) if landmark else None
        if spot:                                               # "which one is closest to Independence Monument?"
            shown = shown.assign(distance_km=haversine_km(spot[0], spot[1], shown["lat"], shown["lng"]))
            shown.attrs["origin"] = landmark
        elif origin and origin != "me":
            shown.attrs["origin"] = origin                     # "how far is 2?" after "... near CADT": from CADT
        out = await asyncio.to_thread(answer_followup, query, history, shown, plan["places"], model)
        text = llm_to_telegram_html(out["text"])               # AI sentence, or a list / table built from the data
        rows = list(shown.itertuples())                         # (a pandas Series' .name is its index, not the place)
        numbered = [(n, rows[n - 1]) for n in out["numbers"][:6]]
        await message.reply_text(text, parse_mode=ParseMode.HTML,
                                 reply_markup=InlineKeyboardMarkup(map_buttons(numbered)),
                                        link_preview_options=LinkPreviewOptions(is_disabled=True))
        remember(context, "assistant", out["text"])
        return

    search_query = plan["query"] or query
    _, flt = parse_query_filters(search_query)
    if flt.get("near") == "me" and not context.user_data.get("location"):
        context.user_data["pending_query"] = search_query          # answered as soon as the location arrives
        await message.reply_text(ui(context, "ask_loc"), reply_markup=spots_keyboard())
        await message.reply_text(ui(context, "share_loc"), reply_markup=location_keyboard(context))
        return
    await run_query(message, context, search_query, context.user_data.get("location"),
                    rewritten=search_query.strip().lower() != query.strip().lower())


async def answer_where(message, context, text) -> bool:
    """After "Where are you?", a typed place ("CADT", "Toul Kork", "near Aeon Mall") is the answer: look it up and
    run the waiting search from there. False when the message is something else (a new question, a dish)."""
    place = re.sub(r"^\s*(?:(?:i'?m|i am|we'?re|we are|now|at|in|near|around|from|ខ្ញុំ|នៅ|ជិត)\s*)+", "", text,
                   flags=re.I).strip(" .!?។")
    if not place or len(place) > 40 or "?" in text or parse_query_filters(text)[1].get("near") == "me":
        return False
    words = re.findall(r"[a-z0-9]+", place.lower())
    food = set(search_module.FOOD_VOCAB or [])
    if dishes.find_dish(place) or (words and all(w in food for w in words)):
        return False                             # "pizza", "kuy teav": a new question, not where the user is
    spot = await asyncio.to_thread(geocode_place, place, None)
    if not spot:
        await message.reply_text(ui(context, "not_found", place=place))
        return True
    pending = context.user_data.pop("pending_query")
    log.info("location typed after the question (found on the map)")
    query = re.sub(r"\b(near[\s.,]*me|nearby|around me|close to me)\b|ជិតខ្ញុំ|នៅជិតខ្ញុំ", f"near {place}", pending,
                   flags=re.I)
    await message.reply_text(ui(context, "from", place=place), reply_markup=ReplyKeyboardRemove())
    await context.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    await run_query(message, context, query if query != pending else f"{pending} near {place}", None)
    return True


@follows_language
async def spot_callback(update, context):
    q = update.callback_query
    await q.answer()
    try:
        name, lat, lng = NEAR_SPOTS[int(q.data.split(":", 1)[1])]
    except (ValueError, IndexError):
        return
    if not await _guard(update, "locations"):
        return
    context.user_data["location"] = (lat, lng)                    # memory only
    pending = context.user_data.pop("pending_query", None)
    lang = chosen_lang(context)
    said = lambda l: UI[l]["spot"].format(name=name) + UI[l]["searching" if pending else "try"]
    await q.message.reply_text(said(lang) if lang else said("en") + "\n" + said("kh"), reply_markup=ReplyKeyboardRemove())
    if pending:
        await run_query(q.message, context, pending, (lat, lng))


@follows_language
async def more_callback(update, context):
    q = update.callback_query
    await q.answer()
    await send_more(q.message, context)


async def send_more(message, context):
    """The next 5 places of the last list: the "More results" button, or "more" / "continue" / "next" typed."""
    results, lang = context.user_data.get("last_results"), context.user_data.get("last_lang", "en")
    if results is None:                          # nothing searched yet: not a search for the word "continue"
        await message.reply_text(ui(context, "more_first"))
        return
    offset = context.user_data.get("offset", 0) + 5
    if offset >= len(results):
        await message.reply_text(ui(context, "no_more"))
        return
    context.user_data["offset"] = offset
    await message.reply_text(format_telegram(results, lang, start=offset, origin=context.user_data.get("last_origin", "")),
                               parse_mode=ParseMode.HTML,
                               reply_markup=results_keyboard(results, start=offset, lang=lang),
                               link_preview_options=LinkPreviewOptions(is_disabled=True))
    remember(context, "assistant", "More places shown: " + places_summary(results.iloc[offset:offset + 5], offset + 1))


@follows_language
async def location_handler(update, context):
    if update.edited_message is not None:        # a live location that moves: Telegram sends each new point as an edit
        if update.edited_message.location:
            context.user_data["location"] = (update.edited_message.location.latitude,
                                             update.edited_message.location.longitude)
        return                                   # no reply, no rate limit: just keep the newest point
    if not await _guard(update, "locations"):
        return
    log.info("location received (pending search: %s)", bool(context.user_data.get("pending_query")))
    loc = update.message.location
    context.user_data["location"] = (loc.latitude, loc.longitude)   # memory only
    pending = context.user_data.pop("pending_query", None)
    lang = chosen_lang(context)
    said = lambda l: UI[l]["loc_got"] + UI[l]["searching" if pending else "send_dish"]
    await update.message.reply_text(said(lang) if lang else said("en") + "\n" + said("kh"), reply_markup=ReplyKeyboardRemove())
    if pending:
        await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
        await run_query(update.message, context, pending, context.user_data["location"])


@follows_language
async def photo_handler(update, context):
    if not await _guard(update, "photo_queries"):
        return
    if not dishes.available():
        await update.message.reply_text(UI[reply_lang(context)]["photo_off"])
        return
    await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
    if update.message.photo:
        tg_file = await update.message.photo[-1].get_file()
    elif update.message.document and (update.message.document.mime_type or "").startswith("image/"):
        tg_file = await update.message.document.get_file()
    else:
        return
    fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        await tg_file.download_to_drive(tmp_path)
        seen = await asyncio.to_thread(dishes.recognise, tmp_path, 3)
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    if seen.get("not_food"):
        context.user_data.pop("dish", None)
        await update.message.reply_text(dishes.not_food_text(seen["not_food"], reply_lang(context, update.message.caption or "")))
        return
    guesses = seen["guesses"]
    best = guesses[0]
    dish = dishes.dish_json(best["id"], best["confidence"], guesses[1:])
    caption = (update.message.caption or "").strip()[:200]
    about = bool(caption) and dishes.question_kind(caption) == "about"     # "what is this called?"
    await send_dish(update.message, context, dish, with_buttons=not caption or about, lang=reply_lang(context, caption))
    if caption and not about and not dish.get("low"):   # "how do I make this?", "where can I eat this near me?"
        await answer_about_dish(update.message, context, caption, dish["id"])


TG_MAX_CHARS = 4000          # Telegram allows 4096 characters per message


async def send_dish(message, context, dish, with_buttons=True, lead=None, lang=None):
    """The recognised dish: what it is, and buttons for what people ask next (recipe, cooking time,
    places to eat it, other guesses). Nothing else is fetched until it is asked for."""
    lang = lang or reply_lang(context)
    t = UI[lang]
    context.user_data["last_lang"] = lang                # the buttons under this card answer in its language
    if not dish.get("low"):
        context.user_data["dish"] = dish["id"]           # a too-unsure guess is not what "how do I make it?" refers to
    # lead: a text question's answer ("Yes, I know Amok! ..."), which already says what the dish is
    lines = [llm_to_telegram_html(lead or dishes.photo_lead(dish, lang))]
    buttons = []
    if dish.get("low"):
        context.user_data.pop("dish", None)
    else:
        about = "" if lead else dishes.about_text(dish["id"], lang)
        if about:
            lines.append(html.escape(about, quote=False))
        if with_buttons:
            lines.append(t["know"])
            if dish["id"] in dishes.RECIPES:
                buttons.append([InlineKeyboardButton(t["recipe"], callback_data=f"recipe:{dish['id']}"),
                                InlineKeyboardButton(t["time"], callback_data=f"time:{dish['id']}")])
            buttons.append([InlineKeyboardButton(t["where"], callback_data=f"where:{dish['id']}")])
    confidence = dish.get("confidence")
    others = [a for a in dish["alternatives"] if confidence is not None and
              (confidence < 0.9 or a["confidence"] >= 0.05)]
    if others:
        guesses = " · ".join(f"{html.escape(a['name'], quote=False)} ({min(99, round(a['confidence'] * 100))}%)"
                             for a in others)
        lines.append(f"{t['other_guesses']}\n{guesses}")
    await message.reply_text("\n\n".join(lines), parse_mode=ParseMode.HTML,
                             reply_markup=InlineKeyboardMarkup(buttons) if buttons else None)
    if not dish.get("low"):
        remember(context, "assistant", lead or f"This photo looks like {dish['name']}.")


async def answer_about_dish(message, context, question, dish_id):
    """A question about the dish in focus (a photo's caption): the recipe answer, or the places that serve it."""
    if dishes.question_kind(question) == "recipe":
        await send_recipe_answer(message, context, question, dish_id)
        return
    query = dishes.resolve_reference(question, dish_id)
    if not dishes.find_dish(query) and dishes.search_words(dish_id).lower() not in query.lower():
        query = f"{dishes.search_words(dish_id)} {question}"
    remember(context, "user", question)
    if parse_query_filters(query)[1].get("near") == "me" and not context.user_data.get("location"):
        context.user_data["pending_query"] = query                  # answered as soon as the location arrives
        await message.reply_text(ui(context, "ask_loc"), reply_markup=spots_keyboard())
        await message.reply_text(ui(context, "share_loc"), reply_markup=location_keyboard(context))
        return
    await run_query(message, context, query, context.user_data.get("location"), rewritten=True)


async def send_recipe_answer(message, context, question, dish_id, lang=None):
    """lang: a button's language (the card's); else the chosen language, else the question's (QA 10 Nov: a Khmer
    recipe question was answered in English)."""
    lang = lang or reply_lang(context, question)
    context.user_data["last_lang"] = lang
    out = await asyncio.to_thread(dishes.recipe_answer, question, dish_id, lang, context.user_data.get("model"), True)
    text = llm_to_telegram_html(out["text"])
    r = dishes.recipe_json(dish_id)
    if len(text) > TG_MAX_CHARS:
        text = text[:TG_MAX_CHARS].rsplit("\n", 1)[0] + "\n…"
    if r and r["source_url"] and out["focus"] in ("steps", "ingredients"):
        text += f'\n\n<a href="{html.escape(r["source_url"])}">{UI[lang]["full_recipe"].format(source=html.escape(r["source"]))}</a>'
    elif r and out["focus"] in ("steps", "ingredients"):
        text += f"\n\n<i>{UI[lang]['home_recipe']}</i>"
    await message.reply_text(text, parse_mode=ParseMode.HTML, link_preview_options=LinkPreviewOptions(is_disabled=True))
    context.user_data["dish"] = dish_id
    remember(context, "assistant", out["text"])


@follows_language
async def dish_callback(update, context):
    """Buttons under a recognised dish: recipe:<id> / ingr:<id> / time:<id> (answers from the recipe),
    where:<id> (places that serve it)."""
    q = update.callback_query
    await q.answer()
    action, _, dish_id = q.data.partition(":")
    if dish_id not in dishes.DISHES or not await _guard(update, "dish_buttons"):
        return
    if action == "where":
        context.user_data["dish"] = dish_id
        await run_query(q.message, context, dishes.search_words(dish_id), context.user_data.get("location"))
    else:
        question = {"ingr": "ingredients", "time": "how long does it take"}.get(action, "how to make it")
        await send_recipe_answer(q.message, context, question, dish_id, lang=reply_lang(context))


# ---------- voice: a spoken question -> text, then the user chooses a text or a voice answer ----------

VOICE_TEXT = {
    "en": {"off": "Voice is not available right now. Please type your question.",
           "long": f"That voice message is too long. Please keep it to {MAX_VOICE_SECONDS} seconds or less.",
           "big": f"Please send an audio file of {MAX_VOICE_MB} MB or less.",
           "unclear": "I couldn't hear that. Please try again, or type your question.",
           "choose": "How should I answer?", "text": "Reply as text", "voice": "Reply as voice",
           "heard_btn": "What I heard", "heard": "I heard: “{text}”",
           "gone": "Send the voice message again, please.",
           "pick": "Voice settings / ការកំណត់សំឡេង\n\nWho reads the answers, and how should I answer a voice "
                   "message?\nអ្នកណាអានចម្លើយ ហើយតើខ្ញុំគួរឆ្លើយសារសំឡេងបែបណា?"},
    "kh": {"off": "សំឡេងមិនទាន់អាចប្រើបានឥឡូវនេះទេ។ សូមវាយសំណួររបស់អ្នក។",
           "long": f"សារសំឡេងនេះវែងពេក។ សូមកុំឱ្យលើស {MAX_VOICE_SECONDS} វិនាទី។",
           "big": f"សូមផ្ញើឯកសារសំឡេងដែលមានទំហំមិនលើស {MAX_VOICE_MB} MB។",
           "unclear": "ខ្ញុំស្តាប់មិនបានទេ។ សូមព្យាយាមម្តងទៀត ឬវាយសំណួររបស់អ្នក។",
           "choose": "តើអ្នកចង់ឱ្យខ្ញុំឆ្លើយបែបណា?", "text": "ឆ្លើយជាអក្សរ", "voice": "ឆ្លើយជាសំឡេង",
           "heard_btn": "អ្វីដែលខ្ញុំបានឮ", "heard": "ខ្ញុំបានឮ៖ “{text}”",
           "gone": "សូមផ្ញើសារសំឡេងម្តងទៀត។"},
}
REPLY_MODES = ("ask", "voice", "text")      # how a voice message is answered: ask each time, or always voice / text


class Recorder:
    """Stands in for the Telegram message while the user is still choosing "text or voice": the answer is worked out
    at once, but its replies are only noted, and sent (spoken or not) after the tap. Anything else is the message's."""
    def __init__(self, message):
        self._m, self.replies = message, []

    def __getattr__(self, name):
        return getattr(self._m, name)

    async def reply_text(self, text, **kw):
        self.replies.append(("text", text, kw))
        return type("Noted", (), {"message_id": None})()

    async def say(self, text, names=()):
        self.replies.append(("say", text, names))

    def spoken(self) -> str:
        """What a voice answer would read aloud first (see Speaker), so the voice can be made in advance."""
        for kind, text, extra in self.replies:
            return voice.spoken_summary(text, extra if kind == "say" else ())
        return ""

    async def send_to(self, message):
        for kind, text, extra in self.replies:
            if kind == "say":
                if hasattr(message, "say"):
                    await message.say(text, extra)
            else:
                await message.reply_text(text, **extra)


def reply_mode(context) -> str:
    mode = context.user_data.get("voice_reply")
    return mode if mode in REPLY_MODES else "ask"


async def clear_pending_voice(context):
    """Drop every outstanding button and stop any unfinished answer before resetting the chat."""
    pending = context.user_data.pop("voice_pending", {})
    tasks = [item.task for item in pending.values()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


class PendingVoice:
    """Prepare an answer with private conversation state. Only a selected reply updates the chat."""
    SETTINGS = ("lang", "model", "location", "voice_gender")

    def __init__(self, message, context, text):
        self.text, self.bot = text, context.bot
        data = context.user_data
        self.original = {k: data[k] for k in CONVERSATION_KEYS + self.SETTINGS if k in data}
        # remember() appends to history in place, so isolate both the snapshot and the working list.
        self.original["history"] = list(data.get("history", []))
        self.user_data = dict(self.original, history=self.original["history"].copy())
        self.task = asyncio.create_task(self.prepare(message))

    async def prepare(self, message):
        rec = Recorder(message)
        try:
            await handle_text(rec, self, self.text)
            spoken = rec.spoken()
            if spoken:
                gender = voice.valid_gender(self.user_data.get("voice_gender"))
                await asyncio.to_thread(voice.speak, spoken, None, gender)
            return rec
        except Exception as e:
            log.warning("answering ahead failed (%s)", safe_error(e))
            return None

    def is_current(self, data):
        # Compare result frames by identity because pandas equality is element-wise.
        return (self.original["history"] == data.get("history", [])
                and self.original.get("last_results") is data.get("last_results")
                and all(self.original.get(k) == data.get(k) for k in CONVERSATION_KEYS + self.SETTINGS
                        if k not in ("history", "last_results")))

    def commit(self, data):
        for field in CONVERSATION_KEYS:
            if field in self.user_data:
                data[field] = self.user_data[field]
            else:
                data.pop(field, None)


@follows_language
async def voice_handler(update, context):
    """A voice note or audio file: transcribe it (Khmer or English) behind the scenes. The words are not shown (the
    user's own voice note is the question; "What I heard" shows them). Then, as set with /voice: ask "text or voice?"
    (the answer is already being found meanwhile), or answer at once as text or as voice."""
    errors = VOICE_TEXT[reply_lang(context)]
    if not voice.available():
        await update.message.reply_text(errors["off"])
        return
    if not await _guard(update, "voice_queries"):
        return
    clip = update.message.voice or update.message.audio
    if not clip:
        return
    if (clip.duration or 0) > MAX_VOICE_SECONDS:
        await update.message.reply_text(errors["long"])
        return
    if (clip.file_size or 0) > MAX_VOICE_MB * 1024 * 1024:
        await update.message.reply_text(errors["big"])
        return
    await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
    try:
        audio = bytes(await (await clip.get_file()).download_as_bytearray())     # in memory only, never saved or logged
        text = await asyncio.to_thread(voice.transcribe, audio, clip.mime_type or "audio/ogg")
    except Exception as e:
        log.warning("voice message failed (%s)", safe_error(e))
        text = ""
    text = text.strip()[:200]
    if not text:
        await update.message.reply_text(errors["unclear"])
        return
    t = VOICE_TEXT[detect_lang(text)]
    mode = reply_mode(context)
    if mode != "ask":
        await handle_text(update.message, context, text, speak=mode == "voice")
        return
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(t["text"], callback_data="vreply:text"),
                                      InlineKeyboardButton(t["voice"], callback_data="vreply:voice")],
                                     [InlineKeyboardButton(t["heard_btn"], callback_data="vreply:heard")]])
    prompt = await update.message.reply_text(t["choose"], reply_markup=keyboard, do_quote=True)
    # The callback belongs to this exact bot prompt. Telegram message IDs are local to a chat.
    pending = context.user_data.setdefault("voice_pending", {})
    if len(pending) >= HISTORY_TURNS:
        pending.pop(next(iter(pending))).task.cancel()
    pending[(update.effective_chat.id, prompt.message_id)] = PendingVoice(update.message, context, text)


@follows_language
async def voice_callback(update, context):
    """vreply:text / vreply:voice: send the answer (found meanwhile) as text, or read it aloud. vreply:heard: show
    the words the bot heard, in the same message, keeping the two buttons."""
    q = update.callback_query
    prompts = context.user_data.get("voice_pending", {})
    key = (q.message.chat_id, q.message.message_id) if q.message else None
    pending = prompts.get(key)
    if not pending or q.data not in ("vreply:heard", "vreply:voice", "vreply:text"):
        await q.answer(VOICE_TEXT[reply_lang(context)]["gone"], show_alert=True)
        return
    t = VOICE_TEXT[detect_lang(pending.text)]
    if q.data == "vreply:heard":
        await q.answer()
        try:
            await q.edit_message_text(f"{t['heard'].format(text=pending.text)}\n\n{t['choose']}",
                                      reply_markup=InlineKeyboardMarkup(q.message.reply_markup.inline_keyboard[:1]))
        except Exception:
            pass
        return
    if not await _guard(update, "text_queries"):
        await q.answer()
        return
    prompts.pop(key)
    await q.answer()
    try:
        await q.edit_message_reply_markup(reply_markup=None)     # the choice is made
    except Exception:
        pass
    speak = q.data == "vreply:voice"
    rec = None
    if pending.is_current(context.user_data):
        await context.bot.send_chat_action(q.message.chat_id, ChatAction.RECORD_VOICE if speak else ChatAction.TYPING)
        rec = await pending.task
    else:
        pending.task.cancel()
    if rec is None:  # The conversation changed or preparation failed. Answer against the current chat.
        await handle_text(q.message, context, pending.text, speak=speak)
        return
    pending.commit(context.user_data)
    await rec.send_to(Speaker(q.message, context) if speak and voice.available() else q.message)


def voices_keyboard(gender, mode):
    tick = lambda on, label: ("✓ " if on else "") + label
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(tick(g == gender, label), callback_data=f"vgender:{g}")
         for g, label in (("female", "Female / ស្រី"), ("male", "Male / ប្រុស"))],
        [InlineKeyboardButton(tick(m == mode, label), callback_data=f"vmode:{m}")
         for m, label in (("ask", "Ask / សួរ"), ("voice", "Voice / សំឡេង"), ("text", "Text / អក្សរ"))],
    ])


async def voice_cmd(update, context):
    await update.message.reply_text(VOICE_TEXT["en"]["pick"], reply_markup=voices_keyboard(
        voice.valid_gender(context.user_data.get("voice_gender")), reply_mode(context)))


async def voice_gender_callback(update, context):
    """vgender:female|male (who reads the answers) and vmode:ask|voice|text (how a voice message is answered)."""
    q = update.callback_query
    kind, _, value = q.data.partition(":")
    if kind == "vgender":
        context.user_data["voice_gender"] = voice.valid_gender(value)   # memory only, per user (like /model)
    elif value in REPLY_MODES:
        context.user_data["voice_reply"] = value
    await q.answer("✓")
    try:
        await q.edit_message_reply_markup(reply_markup=voices_keyboard(
            voice.valid_gender(context.user_data.get("voice_gender")), reply_mode(context)))
    except Exception:
        pass


def language_keyboard(current):
    mark = lambda k: ("✓ " if k == current else "") + LANG_LABELS[k]
    return InlineKeyboardMarkup([[InlineKeyboardButton(mark("auto"), callback_data="lang:auto")],
                                 [InlineKeyboardButton(mark("en"), callback_data="lang:en"),
                                  InlineKeyboardButton(mark("kh"), callback_data="lang:kh")]])


async def set_language(context, chat_id, choice):
    """Remembers the choice (memory only, like /voice and /model) and shows this chat's / menu in that language
    (Auto: Telegram's own, from the phone's language)."""
    if choice == "auto":
        context.user_data.pop("lang", None)
    else:
        context.user_data["lang"] = choice
    try:
        scope = BotCommandScopeChat(chat_id)
        if choice == "auto":
            await context.bot.delete_my_commands(scope=scope)
        else:
            await context.bot.set_my_commands([BotCommand(c, d) for c, d in bot_commands(choice)], scope=scope)
    except Exception as e:
        log.warning("could not set the chat's command menu (%s)", safe_error(e))


async def language_cmd(update, context):
    """/language: three buttons (Auto, English, ខ្មែរ). '/language kh' or '/language english' sets it at once."""
    choice = LANG_WORDS.get(" ".join(context.args or []).strip().lower())
    if choice:
        await set_language(context, update.effective_chat.id, choice)
        await update.message.reply_text(LANG_SET[choice])
        return
    await update.message.reply_text(LANG_ASK, reply_markup=language_keyboard(context.user_data.get("lang", "auto")))


async def language_callback(update, context):
    q = update.callback_query
    choice = q.data.partition(":")[2]
    if choice not in LANG_LABELS:
        return
    await q.answer()
    await set_language(context, update.effective_chat.id, choice)
    try:
        await q.edit_message_text(LANG_SET[choice], reply_markup=language_keyboard(choice))
    except Exception:                                  # the same choice tapped again: Telegram refuses an unchanged edit
        pass


async def error_handler(update, context):
    log.error("bot error: %s", safe_error(context.error))


def build_bot_app(token):
    # generous timeouts: the default 5 seconds is too tight on a slow or unstable connection
    app = (Application.builder().token(token).connect_timeout(15).read_timeout(25).write_timeout(25)
           .pool_timeout(15).get_updates_connect_timeout(15).get_updates_read_timeout(35)
           .post_init(setup_bot).build())
    app.add_handler(CommandHandler(["start", "help"], start_cmd))
    app.add_handler(CommandHandler("app", app_cmd))
    app.add_handler(CommandHandler("model", model_cmd))
    app.add_handler(CommandHandler("new", new_cmd))
    app.add_handler(CallbackQueryHandler(model_callback, pattern="^model:"))
    app.add_handler(CommandHandler("privacy", privacy_cmd))
    app.add_handler(CommandHandler("deleteme", deleteme_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("setlocation", setlocation_cmd))
    app.add_handler(CallbackQueryHandler(more_callback, pattern="^more$"))
    app.add_handler(CallbackQueryHandler(spot_callback, pattern="^spot:"))
    app.add_handler(CallbackQueryHandler(dish_callback, pattern="^(recipe|ingr|time|where):"))
    app.add_handler(MessageHandler(tg_filters.LOCATION, location_handler))
    app.add_handler(MessageHandler(tg_filters.PHOTO | tg_filters.Document.IMAGE, photo_handler))
    app.add_handler(MessageHandler(tg_filters.VOICE | tg_filters.AUDIO, voice_handler))
    app.add_handler(CallbackQueryHandler(voice_callback, pattern="^vreply:"))
    app.add_handler(CommandHandler("voice", voice_cmd))
    app.add_handler(CommandHandler(["language", "lang"], language_cmd))
    app.add_handler(CallbackQueryHandler(language_callback, pattern="^lang:"))
    app.add_handler(CallbackQueryHandler(voice_gender_callback, pattern="^(vgender|vmode):"))
    app.add_handler(MessageHandler(tg_filters.TEXT & ~tg_filters.COMMAND, text_handler))
    app.add_error_handler(error_handler)
    return app
