"""
CLIP image vectors of the Khmer dish photos and a sample of Food-101, saved once for kfold_khmer.py and cluster_khmer.py.

CLIP (the app's ViT-B-32) never trained on these photos, unlike the live dish model, so a photo it is tested on is
really unseen. Saved: data/khfood/combined/meta/clip_features.npz (data/khfood is not in git), with per photo
  entry  "dish/name" (Khmer) or "food101/<dish>/<id>"
  dish   its label
  kind   kh          a Khmer photo of train, val, test or the held-out new photos
         kh_bad      a Khmer photo whose label was found wrong by eye (excluded.txt, test_label_errors.txt)
         f101_train  Food-101 official TRAIN photos, --food101-train per dish: always trained on
         f101_eval   Food-101 official TEST photos, --food101-eval per dish: always scored, never trained on
  vec    the unit-length CLIP vector

    venv/bin/python scripts/photos/clip_features.py [--food101-train 100 --food101-eval 25]
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SPLIT = ROOT / "results" / "food_classification" / "khmer_split"
COMBINED = ROOT / "data" / "khfood" / "combined"
FOOD101 = ROOT / "data" / "food101" / "food-101"
CACHE = COMBINED / "meta" / "clip_features.npz"
VAL_PER_CLASS = 50           # train_classifier.py keeps the first 50 Food-101 train photos of a dish for validation

sys.path.insert(0, str(Path(__file__).resolve().parent))
from split_khfood import listed   # noqa: E402


def khmer_photos():
    """-> [(entry, kind)]: every Khmer photo of the split lists, the known-wrong ones marked kh_bad."""
    from train_khmer_finetune import NOT_FOOD
    good = set()
    for name in ("train", "val", "test", "fresh_test"):
        good |= listed(SPLIT / f"{name}.txt")
    bad = listed(SPLIT / "excluded.txt") | listed(SPLIT / "test_label_errors.txt")
    out = [(e, "kh_bad" if e in bad else "kh") for e in sorted(good | bad) if e not in NOT_FOOD]
    return [(e, k) for e, k in out if (COMBINED / "images" / f"{e}.jpg").exists()]


def food101_photos(n_train, n_eval):
    """-> [(entry, kind)]: a fixed sample of Food-101 (never the photos train_classifier.py validates on)."""
    out = []
    for split, kind, start, n in (("train", "f101_train", VAL_PER_CLASS, n_train), ("test", "f101_eval", 0, n_eval)):
        meta = json.load(open(FOOD101 / "meta" / f"{split}.json"))
        for dish in sorted(meta):
            out += [(f"food101/{i}", kind) for i in sorted(meta[dish])[start:start + n]]
    return out


def path_of(entry):
    if entry.startswith("food101/"):
        return FOOD101 / "images" / f"{entry[len('food101/'):]}.jpg"
    return COMBINED / "images" / f"{entry}.jpg"


def dish_of(entry):
    return entry.split("/")[-2]


def load(path=CACHE):
    """-> dict of numpy arrays: entry, dish, kind, vec."""
    with np.load(path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--food101-train", type=int, default=100)
    ap.add_argument("--food101-eval", type=int, default=25)
    ap.add_argument("--batch", type=int, default=64)
    a = ap.parse_args()

    import torch
    from PIL import Image
    sys.path.insert(0, str(ROOT))
    from backend.food_search.search import DEVICE, load_clip

    photos = khmer_photos() + food101_photos(a.food101_train, a.food101_eval)
    model, preprocess, _ = load_clip()

    def prepared(entry):
        with Image.open(path_of(entry)) as im:
            return preprocess(im.convert("RGB"))

    vecs = []
    with ThreadPoolExecutor(6) as pool, torch.no_grad():
        for i in range(0, len(photos), a.batch):
            ims = list(pool.map(prepared, [e for e, _ in photos[i:i + a.batch]]))
            v = model.encode_image(torch.stack(ims).to(DEVICE)).float()
            vecs.append((v / v.norm(dim=-1, keepdim=True)).cpu().numpy())
            if i // a.batch % 20 == 0:
                print(f"{i + len(ims)}/{len(photos)}", flush=True)
    entries = [e for e, _ in photos]
    np.savez(CACHE, entry=np.array(entries), dish=np.array([dish_of(e) for e in entries]),
             kind=np.array([k for _, k in photos]), vec=np.concatenate(vecs).astype(np.float32))
    kinds = {k: sum(1 for _, x in photos if x == k) for k in ("kh", "kh_bad", "f101_train", "f101_eval")}
    print(f"saved {CACHE.relative_to(ROOT)}: {kinds}")


if __name__ == "__main__":
    main()
