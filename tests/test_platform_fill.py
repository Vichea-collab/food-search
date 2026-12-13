"""Fill-only merge of platform details (scripts/clean/apply_platform_details.py): adds facts, never removes or rewrites."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.clean.apply_platform_details import fill_only   # noqa: E402

EMPTY = {"id": "fp-a", "open_hour": "", "close_hour": "", "rating": "", "lat": "", "lng": "", "menu": "",
         "menu_source": "", "delivery": "", "dish_en": "", "description": "kept"}
NEW = {"id": "fp-a", "open_hour": "8.0", "close_hour": "21.0", "rating": "4.8", "lat": "11.5", "lng": "104.9",
       "menu": '[{"name_en": "Kuy teav"}]', "menu_source": "", "delivery": '[{"platform": "Grab"}]',
       "dish_en": "Noodles", "description": "rewritten"}


def test_empty_cells_are_filled_and_the_menu_says_where_it_is_from():
    row = fill_only(dict(EMPTY), NEW, reviews=20)
    for column in ("open_hour", "close_hour", "rating", "lat", "lng", "menu", "delivery", "dish_en"):
        assert row[column] == NEW[column]
    assert row["menu_source"] == "foodpanda" and row["description"] == "kept"


def test_nothing_already_there_is_changed_or_removed():
    old = {**EMPTY, "open_hour": "6.0", "close_hour": "14.0", "rating": "3.0", "menu": "[1]", "menu_source": "chain:x",
           "delivery": '[{"platform": "Foodpanda"}]', "lat": "1", "lng": "2", "dish_en": "Coffee"}
    assert fill_only(dict(old), {**NEW, "delivery": ""}, reviews=20) == old


def test_hours_and_coordinates_only_come_in_pairs():
    row = fill_only({**EMPTY, "open_hour": "6.0"}, NEW, reviews=20)
    assert (row["open_hour"], row["close_hour"]) == ("6.0", "")


def test_a_rating_needs_enough_reviews():
    assert fill_only(dict(EMPTY), NEW, reviews=4)["rating"] == ""
    assert fill_only(dict(EMPTY), NEW, reviews=5)["rating"] == "4.8"
