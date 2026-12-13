"""
Train EfficientNet-B0 on Food-101 + the Khmer dishes (134 classes) with three separate sets of photos.

  train  Food-101's official training photos (without the val ones) + data/khfood/combined/meta/split_train.txt
  val    50 Food-101 training photos per dish (held out) + split_val.txt: the only photos that pick the epoch
  test   Food-101's official test photos + split_test.txt: not opened here (scripts/photos/evaluate_classifier.py)

It starts from ImageNet weights, not from an earlier food checkpoint: those were trained on photos that are in val now.
Every epoch draws the same number of photos per dish (class-balanced sampling), Food-101 and Khmer alike.

    venv/bin/python scripts/photos/split_khfood.py
    venv/bin/python scripts/photos/train_classifier.py --out models/food101_efficientnet_b0.v3.pt
"""
import argparse
import json
import logging
import random
import time
from collections import defaultdict
from pathlib import Path

import torch
import torch.nn as nn
import torchvision
import torchvision.transforms as T

from train_khmer_finetune import (CLASSES_PATH, DEVICE, FOOD101_DIR, IMG_SIZE, LIVE_PATH, MEAN, MODELS_DIR, RESIZE, STD,
                                  build_transforms, khmer_list, loader_for)

log = logging.getLogger("train_classifier")
VAL_PER_CLASS = 50          # Food-101 training photos per dish held out for validation


def food101_train_val(val_per_class=VAL_PER_CLASS):
    """-> ({dish: [paths]} to train on, [(path, dish)] for val): a fixed cut of Food-101's official TRAIN list."""
    meta = json.load(open(FOOD101_DIR / "meta" / "train.json"))
    train, val = {}, []
    for dish, items in sorted(meta.items()):
        items = sorted(items)
        random.Random(f"val:{dish}").shuffle(items)
        val += [(FOOD101_DIR / "images" / f"{i}.jpg", dish) for i in items[:val_per_class]]
        train[dish] = [FOOD101_DIR / "images" / f"{i}.jpg" for i in items[val_per_class:]]
    return train, val


def balanced_epoch(pools, per_class, rng):
    """per_class photos of every dish: a fresh sample; a dish with fewer photos is gone through again."""
    out = []
    for dish, paths in sorted(pools.items()):
        picked = []
        while len(picked) < per_class:
            picked += rng.sample(paths, min(len(paths), per_class - len(picked)))
        out += [(p, dish) for p in picked]
    return out


@torch.no_grad()
def predict(model, loader):
    model.eval()
    logits, targets = [], []
    for imgs, t in loader:
        logits.append(model(imgs.to(DEVICE)).float().cpu())
        targets.append(t)
    return torch.cat(logits), torch.cat(targets)


def mean_recall(logits, targets):
    """Every dish counts the same, however many photos it has."""
    right = logits.argmax(1) == targets
    return sum(right[targets == c].float().mean().item() for c in targets.unique()) / len(targets.unique())


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=MODELS_DIR / "food101_efficientnet_b0.v3.pt")
    p.add_argument("--epochs", type=int, default=14)
    p.add_argument("--per-class", type=int, default=200, help="photos of every dish in one epoch")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()
    if a.out.resolve() == LIVE_PATH.resolve():
        p.error("--out must not be the live model; evaluate first, then copy it over")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", force=True)

    rng = random.Random(a.seed)
    torch.manual_seed(a.seed)
    classes = [c["id"] for c in json.load(open(CLASSES_PATH, encoding="utf-8"))]
    class_to_idx = {c: i for i, c in enumerate(classes)}
    pools, f_val = food101_train_val()
    khmer = defaultdict(list)
    for path, dish in khmer_list("split_train"):
        khmer[dish].append(path)
    pools.update(khmer)
    k_val = khmer_list("split_val")
    assert set(pools) == set(classes), f"no training photos for {set(classes) - set(pools)}"

    model = torchvision.models.efficientnet_b0(weights=torchvision.models.EfficientNet_B0_Weights.IMAGENET1K_V1)
    model.classifier[1] = nn.Linear(model.classifier[1].in_features, len(classes))
    model.to(DEVICE)
    train_tf = T.Compose([T.RandomResizedCrop(IMG_SIZE, scale=(0.5, 1.0)), T.RandomHorizontalFlip(),
                          T.RandAugment(num_ops=2, magnitude=7), T.ToTensor(), T.Normalize(mean=MEAN, std=STD)])
    eval_tf = build_transforms()[1]
    f_loader = loader_for(f_val, class_to_idx, eval_tf, False, a.workers)
    k_loader = loader_for(k_val, class_to_idx, eval_tf, False, a.workers)

    steps = (a.per_class * len(classes) + 47) // 48
    criterion = nn.CrossEntropyLoss(label_smoothing=0.1)
    optimizer = torch.optim.AdamW([{"params": model.features.parameters(), "lr": 3e-4},
                                   {"params": model.classifier.parameters(), "lr": 1e-3}], weight_decay=1e-2)
    scheduler = torch.optim.lr_scheduler.OneCycleLR(optimizer, max_lr=[3e-4, 1e-3], total_steps=a.epochs * steps,
                                                    pct_start=0.15)
    log.info("Device %s | %d dishes | %d photos per epoch | val: %d Food-101, %d Khmer", DEVICE, len(classes),
             a.per_class * len(classes), len(f_val), len(k_val))

    best, history = None, []
    for epoch in range(1, a.epochs + 1):
        model.train()
        loader = loader_for(balanced_epoch(pools, a.per_class, rng), class_to_idx, train_tf, True, a.workers)
        t0, loss_sum, n = time.time(), 0.0, 0
        for imgs, targets in loader:
            imgs, targets = imgs.to(DEVICE), targets.to(DEVICE)
            optimizer.zero_grad()
            loss = criterion(model(imgs), targets)
            loss.backward()
            optimizer.step()
            scheduler.step()
            loss_sum += loss.item() * len(targets)
            n += len(targets)
        del loader
        f_logits, f_targets = predict(model, f_loader)
        k_logits, k_targets = predict(model, k_loader)
        f1 = (f_logits.argmax(1) == f_targets).float().mean().item()
        k1 = mean_recall(k_logits, k_targets)
        score = (f1 + k1) / 2
        history.append({"epoch": epoch, "loss": loss_sum / n, "val_food101_top1": f1, "val_khmer_mean_recall": k1})
        log.info("Epoch %d/%d %.0fs | loss %.3f | val Food-101 %.1f%% | val Khmer (per dish) %.1f%%", epoch, a.epochs,
                 time.time() - t0, loss_sum / n, f1 * 100, k1 * 100)
        if best is None or score > best[0]:
            best = (score, epoch, {k: v.cpu().clone() for k, v in model.state_dict().items()})
            torch.save({"arch": "efficientnet_b0", "state_dict": best[2], "classes": classes, "img_size": IMG_SIZE,
                        "resize": RESIZE, "mean": MEAN, "std": STD, "quick_run": False,
                        "run": f"Food-101 + Khmer from ImageNet, {a.per_class} photos/dish/epoch, best val epoch {epoch}",
                        "base": "imagenet", "history": history, "trained": time.strftime("%Y-%m-%d")}, a.out)
    log.info("Best validation epoch %d saved to %s", best[1], a.out)


if __name__ == "__main__":
    main()
