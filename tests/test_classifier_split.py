"""The train/validation split of the Khmer photos (scripts/photos/split_khfood.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "photos"))
from split_khfood import groups_of, split_groups   # noqa: E402

ENTRIES = [f"{dish}/{i:03d}" for dish in ("kh_a", "kh_b") for i in range(40)]


def test_every_photo_is_on_exactly_one_side():
    train, val = split_groups(ENTRIES, list(range(80)), 0.2, seed=1)
    assert sorted(train + val) == sorted(ENTRIES) and not set(train) & set(val)


def test_each_dish_gives_its_share_to_validation():
    _, val = split_groups(ENTRIES, list(range(80)), 0.2, seed=1)
    assert [sum(e.startswith(d) for e in val) for d in ("kh_a", "kh_b")] == [8, 8]


def test_near_copies_stay_together():
    groups = groups_of(80, [(0, 1), (1, 2), (50, 51)])
    assert groups[0] == groups[1] == groups[2] != groups[3]
    for seed in range(20):
        _, val = split_groups(ENTRIES, groups, 0.2, seed)
        assert len({e in val for e in ENTRIES[:3]}) == 1
        assert (ENTRIES[50] in val) == (ENTRIES[51] in val)


def test_same_seed_same_split():
    assert split_groups(ENTRIES, list(range(80)), 0.2, 3) == split_groups(ENTRIES, list(range(80)), 0.2, 3)
