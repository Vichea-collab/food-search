"""Fill missing Phnom Penh menus and add source opening-hours schedules.

Pass a Phnom Penh Overpass JSON export with --osm. The Foodpanda scraper's local
cache is read as a snapshot. Preview to --out, or use --apply after reviewing
the counts. Only the canonical place CSV is replaced on --apply, with a backup.
"""

import argparse
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from food_search.hours import has_hours, parse_schedule  # noqa: E402
from food_search.search import canonical_place  # noqa: E402
from scripts.clean.apply_platform_details import DETAILS, MAIN, metres, name_keys  # noqa: E402

OSM_CACHE = ROOT / "data/raw/osm_phnom_penh.json"
DAYS = {day[:2].lower(): day[:2] for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")}
WEEKDAYS = tuple(DAYS.values())
CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d|24:00")
MATCH_DISTANCE_M = 60


def foodpanda_hours(specs) -> str:
    """Translate every published weekday and window, keeping split and overnight service."""
    by_day = defaultdict(set)
    for spec in specs or []:
        opens, closes = spec.get("opens") or "", spec.get("closes") or ""
        days = [DAYS.get(str(day).rsplit("/", 1)[-1][:2].lower()) for day in spec.get("days", [])]
        if (not days or None in days or not CLOCK.fullmatch(opens) or not CLOCK.fullmatch(closes)
                or opens == "24:00" or opens == closes):
            return ""
        for day in days:
            if closes > opens:
                by_day[day].add(f"{opens}-{closes}")
            else:
                by_day[day].add(f"{opens}-24:00")
                if closes != "00:00":
                    following = WEEKDAYS[(WEEKDAYS.index(day) + 1) % len(WEEKDAYS)]
                    by_day[following].add(f"00:00-{closes}")
    grouped = defaultdict(list)
    for day in WEEKDAYS:
        if day in by_day:
            grouped[tuple(sorted(by_day[day]))].append(day)
    return "; ".join(f"{','.join(days)} {','.join(windows)}" for windows, days in grouped.items())


def foodpanda_sources():
    records = {}
    with DETAILS.open(encoding="utf-8") as cache:
        for line in cache:
            try:
                raw = json.loads(line)
            except ValueError:
                continue  # The scraper may still be appending the last line.
            if raw.get("gone") or not raw.get("id") or canonical_place(raw.get("city") or "")[1] != "Phnom Penh":
                continue
            url = raw.get("url") or ""
            parsed = urlsplit(url)
            if (parsed.scheme != "https" or parsed.hostname != "www.foodpanda.com.kh"
                    or not re.match(r"^/(?:[a-z]{2}/)?restaurant/", parsed.path) or "pandasend" in parsed.path.lower()):
                continue
            items = [{"name_en": item["name"], "description": item.get("description", ""),
                      "price_usd": item.get("price_usd"), "category": item.get("category", "")}
                     for item in raw.get("menu") or [] if item.get("name") and not item.get("sold_out")]
            records[raw["id"]] = dict(id=raw["id"], url=url, names=name_keys(raw.get("name")),
                                      lat=raw.get("lat"), lng=raw.get("lng"), menu=items,
                                      menu_url=url if items else "", hours=foodpanda_hours(raw.get("hours")))
    return list(records.values())


def osm_sources(path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    elements = payload if isinstance(payload, list) else payload["elements"]
    records = {}
    for element in elements:
        tags = element.get("tags", {})
        hours = re.sub(r'"[^"\n]*"', "", tags.get("opening_hours", "")).strip()
        menu_url = tags.get("website:menu", "")
        # A public menu link is distinct from a QR ordering session for one table.
        parsed = urlsplit(menu_url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc or parsed.query:
            menu_url = ""
        if not hours and not menu_url:
            continue
        kind, identifier = element["type"], element["id"]
        if kind not in {"node", "way", "relation"}:
            continue
        coords = element.get("center", element)
        record_id = f"osm-{kind[0]}{identifier}"
        names = set().union(*(name_keys(tags.get(key)) for key in ("name", "name:en", "name:km")))
        records[record_id] = dict(id=record_id, url=f"https://www.openstreetmap.org/{kind}/{identifier}",
                                  lat=coords.get("lat"), lng=coords.get("lon"), names=names, menu=[],
                                  menu_url=menu_url, hours=hours)
    return list(records.values())


def match_sources(rows, records):
    by_id = {record["id"]: record for record in records}
    by_url = {record["url"].rstrip("/"): record for record in records}
    by_name = defaultdict(set)
    for record in records:
        for name in record["names"]:
            by_name[name].add(record["id"])
    exact_ids = set()
    nearby = defaultdict(list)
    for row in rows:
        if record := by_id.get(row["id"]) or by_url.get(row["source_url"].rstrip("/")):
            exact_ids.add(record["id"])
            yield row, record
            continue
        if not row["lat"] or not row["lng"]:
            continue
        candidates = set().union(*(by_name[name] for name in name_keys(row["name"])))
        close = [by_id[key] for key in candidates if by_id[key]["lat"] is not None and by_id[key]["lng"] is not None
                 and metres(float(row["lat"]), float(row["lng"]), by_id[key]["lat"], by_id[key]["lng"]) <= MATCH_DISTANCE_M]
        if len(close) == 1:
            nearby[close[0]["id"]].append(row)
    for key, matches in nearby.items():
        if len(matches) == 1 and key not in exact_ids:
            yield matches[0], by_id[key]


def enrich(rows, records, menu_source):
    for row, record in match_sources(rows, records):
        if not row["menu"] and record["menu"]:
            row["menu"] = json.dumps(record["menu"], ensure_ascii=False)
            row["menu_source"] = menu_source
        if not row["menu_source_url"] and record["menu_url"]:
            row["menu_source_url"] = record["menu_url"]
        if not row["opening_hours"] and (schedule := parse_schedule(record["hours"])) is not None:
            row["opening_hours"] = str(schedule)
            row["hours_source_url"] = record["url"]


def official_hours(rows, path):
    """Apply reviewed branch-specific schedules keyed by the app's existing place IDs."""
    reviewed = {item["id"]: item for item in json.loads(path.read_text(encoding="utf-8"))}
    for row in rows:
        if item := reviewed.get(row["id"]):
            if not row["opening_hours"] and (schedule := parse_schedule(item["hours"])) is not None:
                row["opening_hours"] = str(schedule)
                row["hours_source_url"] = item["url"]


def counts(rows):
    def count_hours(row):
        if row["opening_hours"]:
            return has_hours(row)
        return all(pd.notna(pd.to_numeric(row[column], errors="coerce")) for column in ("open_hour", "close_hour"))

    return (sum(bool(r["menu"]) for r in rows), sum(count_hours(r) for r in rows),
            sum(bool(r["opening_hours"]) for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osm", type=Path, default=OSM_CACHE)
    parser.add_argument("--verified-hours", type=Path, help="reviewed JSON records with place id, hours and source url")
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--out", type=Path)
    output.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    frame = pd.read_csv(MAIN, dtype=str, keep_default_na=False)
    for column in ("opening_hours", "hours_source_url", "menu_source_url"):
        if column not in frame:
            frame[column] = ""
    rows = frame.to_dict("records")
    places = [r for r in rows if canonical_place(r["area"])[1] == "Phnom Penh" and "pandasend" not in r["source_url"].lower()]
    print(f"Places with menus / hours / full schedules before: {counts(places)}")
    enrich(places, foodpanda_sources(), "foodpanda")
    print(f"After Foodpanda: {counts(places)}")
    enrich(places, osm_sources(args.osm), "openstreetmap")
    print(f"After OpenStreetMap: {counts(places)}")
    if args.verified_hours:
        official_hours(places, args.verified_hours)
        print(f"After official branch pages: {counts(places)}")
    result = pd.DataFrame(rows, columns=frame.columns)
    if not args.apply:
        if args.out.resolve() == MAIN.resolve():
            parser.error("Use --apply to replace the canonical place dataset with a backup.")
        result.to_csv(args.out, index=False)
        return
    backup_dir = ROOT / ".backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"restaurants_before_enrichment_{stamp}.csv"
    with NamedTemporaryFile(dir=MAIN.parent, suffix=".csv", delete=False) as temp:
        pending = Path(temp.name)
    try:
        result.to_csv(pending, index=False)
        shutil.copy2(MAIN, backup)
        shutil.copymode(MAIN, pending)
        pending.replace(MAIN)
    finally:
        pending.unlink(missing_ok=True)
    print(f"Saved {MAIN.relative_to(ROOT)}. Backup: {backup.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
