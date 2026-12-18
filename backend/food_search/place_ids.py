"""Google place IDs for our places, so a map link opens the real Google Maps listing (photos, reviews, hours).

A plain link can only *search* Google by name, which fails when our name differs from Google's. A place ID
points at the exact listing. IDs are looked up once (Google Places API, "Text Search" with only the ID and
location requested), checked to be within MAX_DISTANCE_M of our coordinates, and cached in data/place_ids.json.
Without GOOGLE_MAPS_API_KEY nothing here calls Google and the callers fall back to a plain search link.
"""
import json
import logging
import math
import threading
from urllib.parse import quote

import requests

from .config import DATA_DIR, GOOGLE_MAPS_API_KEY

log = logging.getLogger("food_search.place_ids")

CACHE_FILE = DATA_DIR / "place_ids.json"
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
BIAS_RADIUS_M = 150          # Google is asked to prefer results this close to our coordinates
MAX_DISTANCE_M = 150         # a result further away than this is a different place: ignored
TIMEOUT_S = 4

_lock = threading.Lock()
_cache = None                # key -> place id, or "" for "Google has no matching place" (not asked again)


def enabled() -> bool:
    return bool(GOOGLE_MAPS_API_KEY)


def _key(name, lat, lng) -> str:
    return f"{str(name).strip().lower()}|{float(lat):.5f}|{float(lng):.5f}"


def _load() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _metres(lat1, lng1, lat2, lng2) -> float:
    dy = (lat2 - lat1) * 111_320
    dx = (lng2 - lng1) * 111_320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _ask_google(name, lat, lng):
    """The place id of the listing called `name` closest to (lat, lng), or "" if there is none close enough."""
    resp = requests.post(
        SEARCH_URL, timeout=TIMEOUT_S,
        headers={"X-Goog-Api-Key": GOOGLE_MAPS_API_KEY, "X-Goog-FieldMask": "places.id,places.location"},
        json={"textQuery": name, "maxResultCount": 5,
              "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": float(BIAS_RADIUS_M)}}})
    resp.raise_for_status()
    best, best_d = "", MAX_DISTANCE_M
    for p in resp.json().get("places", []):
        loc = p.get("location") or {}
        if "latitude" not in loc or not p.get("id"):
            continue
        d = _metres(lat, lng, loc["latitude"], loc["longitude"])
        if d <= best_d:
            best, best_d = p["id"], d
    return best


def place_id(name, lat, lng):
    """Cached lookup. Returns the Google place id, or None (no key, no match, or Google unreachable)."""
    if not enabled() or not str(name or "").strip():
        return None
    key = _key(name, lat, lng)
    with _lock:
        cache = _load()
        if key in cache:
            return cache[key] or None
    try:
        found = _ask_google(str(name).strip(), float(lat), float(lng))
    except (requests.RequestException, ValueError) as exc:
        log.warning("place id lookup failed for %r: %s", name, exc)
        return None                      # not cached: try again next time
    with _lock:
        cache = _load()
        cache[key] = found
        try:
            CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log.warning("could not save %s: %s", CACHE_FILE, exc)
    return found or None


def place_link(name, pid) -> str:
    """Official Google Maps URL that opens the listing with this place id."""
    return f"https://www.google.com/maps/search/?api=1&query={quote(str(name), safe='')}&query_place_id={pid}"
