"""The train/validation split of the Khmer photos (scripts/photos/split_khfood.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "photos"))
from split_khfood import groups_of, listed, split_groups   # noqa: E402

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


def test_held_out_new_photos_are_never_trained_on():
    split = Path(__file__).resolve().parents[1] / "results" / "food_classification" / "khmer_split"
    held = listed(split / "fresh_test.txt")
    assert held and not held & (listed(split / "train.txt") | listed(split / "val.txt"))


def test_held_out_photos_are_scored_apart_dish_by_dish():
    import torch
    from evaluate_classifier import test_report
    guess_kh_a = torch.tensor([[5.0, 0, 0, 0, 0]])
    pair = (guess_kh_a.repeat(2, 1), torch.tensor([0, 1]))              # one right, one wrong
    out = {"khmer_test": pair, "food101_test": pair, "khmer_fresh": (guess_kh_a.repeat(3, 1), torch.tensor([0, 0, 1]))}
    report, _ = test_report(out, 1.0, ["kh_a", "kh_b", "c", "d", "e"], torch.tensor([True, True]))
    assert report["khmer_fresh"]["photos"] == 3 and report["khmer_fresh"]["top1"] == round(2 / 3, 4)
    assert report["khmer_fresh"]["correct_per_dish"] == {"kh_a": "2/2", "kh_b": "0/1"}
