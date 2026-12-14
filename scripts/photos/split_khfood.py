"""
Split the Khmer dish photos into train, validation and test, for scripts/photos/train_classifier.py.

  test   data/khfood/combined/meta/test_plus.txt, unchanged: the same photos earlier models were scored on. It is used
         once, to report the final score. Nothing is chosen with it.
  val    about 17% of the other photos of every dish (15% of all photos): picks the epoch, the temperature and the
         confidence thresholds.
  train  the rest.

Near-copies would make the scores look better than they are, so photos whose CLIP vectors are >= --dup-sim alike
stay on the same side, and a train/val photo that is a near-copy of a test photo (>= --leak-sim: flipped and cropped
copies score 0.92-0.94) is left out. So are the photos found to be wrong by eye (khmer_split/excluded.txt).

    venv/bin/python scripts/photos/split_khfood.py [--extra verify_report_new.csv ...]

Writes split_train.txt, split_val.txt, split_test.txt to data/khfood/combined/meta and a copy to
results/food_classification/khmer_split/ (data/khfood is not in git).
"""
import argparse
import csv
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMBINED = ROOT / "data" / "khfood" / "combined"
META = COMBINED / "meta"
HARVESTED = ROOT / "data" / "khfood" / "harvested"
COPY_DIR = ROOT / "results" / "food_classification" / "khmer_split"


def groups_of(n, pairs):
    """Union-find over n items: -> one group number per item; items linked by a pair share it."""
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in pairs:
        parent[find(i)] = find(j)
    return [find(i) for i in range(n)]


def split_groups(entries, groups, fraction, seed):
    """-> (train, val). Entries are "dish/name"; a whole group goes to one side; every dish gets ~fraction in val."""
    members = defaultdict(list)
    for entry, group in zip(entries, groups):
        members[group].append(entry)
    by_dish = defaultdict(list)
    for group in members.values():
        by_dish[group[0].split("/")[0]].append(sorted(group))
    rng, train, val = random.Random(seed), [], []
    for dish in sorted(by_dish):
        found = sorted(by_dish[dish])
        rng.shuffle(found)
        want = round(sum(map(len, found)) * fraction)
        taken = 0
        for group in found:
            if taken + len(group) <= want:
                val += group
                taken += len(group)
            else:
                train += group
    return sorted(train), sorted(val)


def listed(path):
    """The dish/name entries of an audit list (one per line, a reason after a tab, # for comments)."""
    if not path.exists():
        return set()
    return {line.split("\t")[0] for line in path.read_text().splitlines() if line and not line.startswith("#")}


def read(name):
    return [line.strip() for line in open(META / f"{name}.txt") if line.strip()]


def path_of(entry):
    return COMBINED / "images" / f"{entry}.jpg"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extra", type=Path, nargs="*", default=[], help="verify reports of new harvests: KEEP rows are added")
    ap.add_argument("--fraction", type=float, default=0.17, help="share of the non-test photos that goes to val")
    ap.add_argument("--dup-sim", type=float, default=0.95)
    ap.add_argument("--leak-sim", type=float, default=0.90)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()

    import torch
    from PIL import Image
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(ROOT))
    from backend.food_search.search import DEVICE, load_clip
    from train_khmer_finetune import NOT_FOOD

    pool = set(read("train_plus2"))
    classes = {e.split("/")[0] for e in read("test_plus")}
    for report in a.extra:
        for r in csv.DictReader(open(report, encoding="utf-8")):
            src = HARVESTED / r["file"]
            if r["decision"] != "KEEP" or r["dish_id"] not in classes or not src.exists():
                continue
            entry = f"{r['dish_id']}/{Path(r['file']).stem}"
            if not path_of(entry).exists():
                shutil.copy2(src, path_of(entry))
            pool.add(entry)
    test = [e for e in read("test_plus") if e not in NOT_FOOD and path_of(e).exists()]
    # newer photos held out as a second test set (an audit list, like excluded.txt): never trained or validated on
    fresh = sorted(e for e in listed(COPY_DIR / "fresh_test.txt") if path_of(e).exists())
    pool = sorted(e for e in pool - set(test) - set(fresh) - NOT_FOOD if path_of(e).exists())

    model, preprocess, _ = load_clip()

    @torch.no_grad()
    def embed(entries):
        out = []
        for i in range(0, len(entries), 48):
            ims = []
            for e in entries[i:i + 48]:
                with Image.open(path_of(e)) as im:
                    ims.append(preprocess(im.convert("RGB")))
            v = model.encode_image(torch.stack(ims).to(DEVICE)).float()
            out.append((v / v.norm(dim=-1, keepdim=True)).cpu())
        return torch.cat(out)

    pv, tv = embed(pool), embed(test + fresh)
    closest_test = dict(zip(pool, (pv @ tv.T).max(1).values.tolist()))
    sim = (pv @ pv.T).triu(diagonal=1)
    groups = groups_of(len(pool), (sim >= a.dup_sim).nonzero().tolist())
    train, val = split_groups(pool, groups, a.fraction, a.seed)
    # removed after splitting, so that finding one more bad photo does not move every other photo to another side
    wrong = listed(COPY_DIR / "excluded.txt")
    leaked = {e for e, s in closest_test.items() if s >= a.leak_sim}
    train, val = ([e for e in side if e not in wrong and e not in leaked] for side in (train, val))

    COPY_DIR.mkdir(parents=True, exist_ok=True)
    for name, entries in (("train", train), ("val", val), ("test", sorted(test)), ("fresh_test", fresh)):
        text = "\n".join(entries) + "\n"
        (META / f"split_{name}.txt").write_text(text)
        if name != "fresh_test":                 # the list in results/ is the hand-kept original, comments included
            (COPY_DIR / f"{name}.txt").write_text(text)
    print(f"train {len(train)} | val {len(val)} | test {len(test)} | held-out new photos {len(fresh)} | left out as near-copies of a test photo: "
          f"{len(leaked)} | left out as wrong by eye: {len(wrong)} | largest near-copy group {max(groups.count(g) for g in set(groups))}")


if __name__ == "__main__":
    main()
