from datetime import datetime

from food_search.config import TZ
from food_search.hours import has_hours, late_status, open_status
from scripts.clean.enrich_verified_places import foodpanda_hours


def test_weekly_hours_keep_split_service_and_overnight_opening():
    row = {"opening_hours": foodpanda_hours([
        {"days": ["Friday"], "opens": "10:00", "closes": "14:00"},
        {"days": ["Friday"], "opens": "18:00", "closes": "01:00"},
        {"days": ["Saturday"], "opens": "11:00", "closes": "20:00"},
    ])}
    assert has_hours(row)
    assert open_status(row, datetime(2026, 12, 18, 15, tzinfo=TZ)) is False
    assert open_status(row, datetime(2026, 12, 19, 0, tzinfo=TZ)) is True
    assert open_status(row, datetime(2026, 12, 20, 12, tzinfo=TZ)) is False
    assert late_status(row, datetime(2026, 12, 18, 20, tzinfo=TZ)) is True
    assert late_status(row, datetime(2026, 12, 19, 20, tzinfo=TZ)) is False


def test_legacy_hours_and_unverifiable_schedules():
    now = datetime(2026, 12, 18, 15, tzinfo=TZ)
    assert open_status({"open_hour": 7.0, "close_hour": 20.0}, now) is True
    row = {"opening_hours": "Mo-Su 07:00-20:00; PH off", "open_hour": 7.0, "close_hour": 20.0}
    assert has_hours(row)
    assert open_status(row, now) is None
    assert late_status(row, now) is None
    assert foodpanda_hours([{"days": [], "opens": "07:00", "closes": "20:00"}]) == ""
