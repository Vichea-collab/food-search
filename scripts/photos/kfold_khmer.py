"""
5-fold cross-validation of the Khmer dishes: how sure is each dish's score?

The test split has only 6 to 16 photos per Khmer dish, so one photo moves a dish's F1 by up to 0.15. Here every Khmer
photo is tested exactly once, across 5 folds, and each dish gets a mean F1 with its spread over the folds. The same
classifier is also scored on the usual single split (train.txt -> test.txt), to show how far one split can be off.

  model     logistic regression on CLIP vectors (scripts/photos/clip_features.py). CLIP never trained on these photos;
            the live EfficientNet did, so its own features cannot be cross-validated. The scores here say which
            dishes are hard to tell apart and how stable their numbers are, not the live model's exact score.
  training  the other 4 folds of Khmer photos + Food-101 TRAIN photos (always), class-balanced like train_classifier.py
  testing   the fold's Khmer photos + Food-101 TEST photos (always), so pho can still be mistaken for kuy teav
  C         chosen inside each fold's training photos (an inner split), never with the fold being tested
  groups    near-copies (CLIP cosine >= --dup-sim) stay in one fold; photos known to be wrongly labelled are left out

    venv/bin/python scripts/photos/kfold_khmer.py
Writes results/food_classification/kfold/: per_dish.csv, folds.csv, confusions.csv, summary.json, f1_spread.png
"""
import argparse
import csv
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "food_classification" / "kfold"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from clip_features import SPLIT, load   # noqa: E402
from split_khfood import groups_of, listed   # noqa: E402

C_GRID = (0.003, 0.01, 0.03, 0.1)


def wilson(k, n, z=1.96):
    """-> (low, high) 95% interval of a proportion k/n."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (mid - half) / (1 + z * z / n), (mid + half) / (1 + z * z / n)


def near_copy_groups(vec, threshold):
    """-> one group number per row; rows with cosine >= threshold (directly or through others) share one."""
    sim = np.triu(vec @ vec.T, k=1)
    return np.array(groups_of(len(vec), np.argwhere(sim >= threshold).tolist()))


def make_folds(y, groups, k, seed):
    """-> fold number (0..k-1) per row: stratified by dish, a group never split across folds."""
    from sklearn.model_selection import StratifiedGroupKFold
    fold = np.empty(len(y), dtype=int)
    for i, (_, test) in enumerate(StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(y, y, groups)):
        fold[test] = i
    return fold


def fit(X, y, C):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=3000, class_weight="balanced")).fit(X, y)


def khmer_scores(y_true, y_pred, dishes):
    """-> {dish: (precision, recall, f1, photos)}; predictions of any dish count, so Food-101 guesses are wrong."""
    from sklearn.metrics import precision_recall_fscore_support
    p, r, f, n = precision_recall_fscore_support(y_true, y_pred, labels=dishes, zero_division=0)
    return {d: (p[i], r[i], f[i], int(n[i])) for i, d in enumerate(dishes)}


def macro_f1(y_true, y_pred, dishes):
    return float(np.mean([s[2] for s in khmer_scores(y_true, y_pred, dishes).values()]))


def pick_C(X_kh, y_kh, g_kh, X_f, y_f, dishes, seed):
    """C with the best Khmer macro F1 on one inner split of these (training) photos only."""
    inner = make_folds(y_kh, g_kh, 4, seed) == 0
    X_tr, y_tr = np.vstack([X_kh[~inner], X_f]), np.concatenate([y_kh[~inner], y_f])
    scores = {C: macro_f1(y_kh[inner], fit(X_tr, y_tr, C).predict(X_kh[inner]), dishes) for C in C_GRID}
    return max(scores, key=scores.get), scores


def plot(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = sorted(rows, key=lambda r: r["f1_kfold_mean"])
    names = [r["dish"].removeprefix("kh_").replace("_", " ") for r in rows]
    yy = np.arange(len(rows))
    fig, ax = plt.subplots(figsize=(8, 0.28 * len(rows) + 1.4), dpi=150)
    for i, r in enumerate(rows):
        ax.plot([r["f1_fold_min"], r["f1_fold_max"]], [i, i], color="#c8c8c8", lw=2, solid_capstyle="round", zorder=1)
    ax.errorbar([r["f1_kfold_mean"] for r in rows], yy, xerr=[r["f1_kfold_std"] for r in rows], fmt="o",
                color="#257de0", ms=5, elinewidth=2, capsize=0, zorder=3, label="5-fold mean ± std (grey: fold min–max)")
    ax.scatter([r["f1_single_split"] for r in rows], yy, marker="D", s=26, color="#f47230", edgecolor="white",
               linewidth=1, zorder=4, label="single split (test.txt)")
    ax.set_yticks(yy, names, fontsize=8, color="#191919")
    ax.set_xlim(0, 1)
    ax.set_xlabel("F1 per Khmer dish (CLIP + logistic regression)", color="#666666")
    ax.grid(axis="x", color="#ececec", lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(left=False, colors="#666666")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=8, frameon=False, borderaxespad=0.2)
    ax.set_title("One test split vs 5 folds: how much a Khmer dish's F1 moves", fontsize=10, loc="left",
                 color="#191919", pad=22)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--dup-sim", type=float, default=0.90, help="near-copy threshold (split_khfood.py's --leak-sim)")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    t0 = time.time()

    d = load()
    kh, f_tr, f_ev = (d["kind"] == k for k in ("kh", "f101_train", "f101_eval"))
    X, y, entry = d["vec"], d["dish"], d["entry"]
    X_kh, y_kh, e_kh = X[kh], y[kh], entry[kh]
    dishes = sorted(set(y_kh))
    groups = near_copy_groups(X_kh, a.dup_sim)
    fold = make_folds(y_kh, groups, a.folds, a.seed)

    fold_rows, oof, chosen = [], np.empty(len(y_kh), dtype=object), {}
    for i in range(a.folds):
        test, train = fold == i, fold != i
        C, inner = pick_C(X_kh[train], y_kh[train], groups[train], X[f_tr], y[f_tr], dishes, a.seed)
        chosen[i] = {"C": C, "inner_macro_f1": {str(c): round(s, 4) for c, s in inner.items()}}
        model = fit(np.vstack([X_kh[train], X[f_tr]]), np.concatenate([y_kh[train], y[f_tr]]), C)
        oof[test] = model.predict(X_kh[test])
        y_true = np.concatenate([y_kh[test], y[f_ev]])
        y_pred = np.concatenate([oof[test], model.predict(X[f_ev])])
        for dish, (p, r, f, n) in khmer_scores(y_true, y_pred, dishes).items():
            fold_rows.append({"fold": i, "dish": dish, "photos": n, "precision": round(p, 4), "recall": round(r, 4),
                              "f1": round(f, 4)})
        print(f"fold {i}: C={C} Khmer macro F1 {np.mean([r['f1'] for r in fold_rows if r['fold'] == i]):.3f} "
              f"({time.time() - t0:.0f}s)", flush=True)

    # the same classifier on the usual single split: C picked on val.txt, scored on test.txt
    in_list = lambda name: np.isin(e_kh, sorted(listed(SPLIT / f"{name}.txt")))   # noqa: E731
    s_tr, s_val, s_te = in_list("train"), in_list("val"), in_list("test")
    X_s, y_s = np.vstack([X_kh[s_tr], X[f_tr]]), np.concatenate([y_kh[s_tr], y[f_tr]])
    val_scores = {C: macro_f1(y_kh[s_val], fit(X_s, y_s, C).predict(X_kh[s_val]), dishes) for C in C_GRID}
    C_single = max(val_scores, key=val_scores.get)
    single_model = fit(X_s, y_s, C_single)
    single = khmer_scores(np.concatenate([y_kh[s_te], y[f_ev]]),
                          np.concatenate([single_model.predict(X_kh[s_te]), single_model.predict(X[f_ev])]), dishes)

    rows = []
    for dish in dishes:
        f1s = [r["f1"] for r in fold_rows if r["dish"] == dish]
        mine = y_kh == dish
        right = int((oof[mine] == dish).sum())
        low, high = wilson(right, int(mine.sum()))
        rows.append({"dish": dish, "photos": int(mine.sum()), "f1_kfold_mean": round(float(np.mean(f1s)), 4),
                     "f1_kfold_std": round(float(np.std(f1s)), 4), "f1_fold_min": min(f1s), "f1_fold_max": max(f1s),
                     "recall_all_folds": round(right / mine.sum(), 4), "recall_95_low": round(low, 4),
                     "recall_95_high": round(high, 4), "test_photos_single": single[dish][3],
                     "f1_single_split": round(single[dish][2], 4),
                     "single_minus_kfold": round(single[dish][2] - float(np.mean(f1s)), 4)})
    confusions = Counter((t, p) for t, p in zip(y_kh, oof) if t != p)

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "per_dish.csv", "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: r["f1_kfold_mean"]))
    with open(OUT / "folds.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fold_rows[0].keys())
        w.writeheader()
        w.writerows(fold_rows)
    with open(OUT / "confusions.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dish", "predicted_as", "photos", "share_of_dish"])
        for (t, p), n in confusions.most_common():
            w.writerow([t, p, n, round(n / int((y_kh == t).sum()), 4)])
    fold_macro = [float(np.mean([r["f1"] for r in fold_rows if r["fold"] == i])) for i in range(a.folds)]
    summary = {
        "features": "CLIP ViT-B-32 laion2b_s34b_b79k (scripts/photos/clip_features.py)",
        "classifier": "StandardScaler + LogisticRegression(class_weight=balanced)",
        "khmer_photos": int(len(y_kh)), "khmer_dishes": len(dishes), "near_copy_groups": int(len(set(groups))),
        "food101_train_photos": int(f_tr.sum()), "food101_eval_photos": int(f_ev.sum()),
        "left_out_wrong_labels": int((d["kind"] == "kh_bad").sum()),
        "kfold": {"folds": a.folds, "khmer_macro_f1_mean": round(float(np.mean(fold_macro)), 4),
                  "khmer_macro_f1_std": round(float(np.std(fold_macro)), 4),
                  "khmer_macro_f1_per_fold": [round(m, 4) for m in fold_macro],
                  "khmer_top1_all_folds": round(float((oof == y_kh).mean()), 4), "C_per_fold": chosen},
        "single_split": {"C": C_single, "val_macro_f1": {str(c): round(s, 4) for c, s in val_scores.items()},
                         "test_photos": int(s_te.sum()),
                         "khmer_macro_f1": round(float(np.mean([s[2] for s in single.values()])), 4)},
        "dishes_single_split_off_by_more_than_0.15": sorted(r["dish"] for r in rows
                                                             if abs(r["single_minus_kfold"]) > 0.15),
        "seconds": round(time.time() - t0),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    plot(rows, OUT / "f1_spread.png")
    print(json.dumps({k: summary[k] for k in ("kfold", "single_split")}, indent=2))


if __name__ == "__main__":
    main()
