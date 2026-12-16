"""
K-Means on the CLIP vectors of each Khmer dish: find photos that are probably labelled wrong.

The 407 test photos were checked by eye (test_label_errors.txt) and so were the photos in excluded.txt, but most of
the ~2,900 train / val photos were not. For every dish:
  1. K-Means with k = 2..8, k chosen by the silhouette score (the elbow curve is plotted too)
  2. each photo gets two signs of a wrong label:
       far       how far it is from the centre of its own cluster, against the other photos of the dish (robust z)
       other     how much closer it is to the centre of another dish (Food-101 dishes included) than to its own
  3. suspicion = the average of the two, as percentiles over all Khmer photos
The photos already known to be wrong are kept in, to measure how well the suspicion finds wrong labels (ROC AUC, and
how many of them are among the most suspicious). The list of new suspects leaves them out: those are for an eye check.

Drawings are the exception: the drawings of a dish form a cluster of their own, so no single one looks unusual. They
are found by cluster instead: a cluster that is mostly known-wrong photos is listed with its unchecked members.

    venv/bin/python scripts/photos/cluster_khmer.py [--top 80]
Writes results/food_classification/clusters/: suspects.csv, cluster_review.csv, per_dish_k.csv,
known_bad_check.json, elbow_silhouette.png, suspects_sheet.jpg, cluster_sheet.jpg
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "food_classification" / "clusters"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from clip_features import load, path_of   # noqa: E402

K_RANGE = range(2, 9)
PLOT_DISHES = ("kh_kuy_teav", "kh_bok_lhong", "kh_borbor", "kh_bai_sach_chrouk")


def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def robust_z(x):
    """-> (x - median) / (1.4826 * MAD): how unusual each value is, not pulled by the outliers themselves."""
    mad = np.median(np.abs(x - np.median(x))) * 1.4826
    return (x - np.median(x)) / (mad if mad > 1e-9 else 1e-9)


def percentile(x):
    """-> rank of each value in 0..1 (ties share the mean rank)."""
    from scipy.stats import rankdata
    return (rankdata(x) - 1) / max(len(x) - 1, 1)


def cluster_dish(V, seed):
    """-> (labels, centres, k, {k: (inertia, silhouette)}) for one dish's unit vectors."""
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    curve, fits = {}, {}
    for k in K_RANGE:
        if k > len(V) // 6:
            break
        km = KMeans(k, n_init=10, random_state=seed).fit(V)
        curve[k] = (float(km.inertia_), float(silhouette_score(V, km.labels_, metric="cosine")))
        fits[k] = km
    if not fits:
        return np.zeros(len(V), dtype=int), unit(V.mean(0, keepdims=True)), 1, curve
    k = max(curve, key=lambda c: curve[c][1])
    return fits[k].labels_, unit(fits[k].cluster_centers_), k, curve


def far_scores(V, labels, centres):
    """-> robust z of each photo's cosine distance to its own cluster centre, within the dish."""
    return robust_z(1 - np.sum(V * centres[labels], axis=1))


def other_dish_margin(V, own_sum, n_own, other_centres):
    """-> (margin, best other index): cos to the closest other dish centre minus cos to its own (leave-one-out)."""
    own = unit(own_sum[None, :] - V) if n_own > 1 else unit(own_sum[None, :].repeat(len(V), 0))
    to_own = np.sum(V * own, axis=1)
    to_other = V @ other_centres.T
    best = to_other.argmax(1)
    return to_other[np.arange(len(V)), best] - to_own, best


def known_reasons():
    """-> {dish/name: why} of the photos found wrong by eye (excluded.txt, test_label_errors.txt)."""
    from clip_features import SPLIT
    out = {}
    for name in ("excluded.txt", "test_label_errors.txt"):
        for line in (SPLIT / name).read_text().splitlines():
            if line and not line.startswith("#") and "\t" in line:
                e, why = line.split("\t", 1)
                out[e] = why
    return out


def review_clusters(dish, cluster_of, bad, entry, min_known, min_share):
    """Clusters where at least min_known photos and min_share of all are known-wrong: the rest of such a cluster is
    probably wrong the same way (drawings, people). -> (rows per cluster, [(unchecked entry, why)] to look at)."""
    rows, to_look = [], []
    for x in sorted(set(dish)):
        m = dish == x
        for c in np.unique(cluster_of[m]):
            members = m & (cluster_of == c)
            known = int((members & bad).sum())
            if known < min_known or known / members.sum() < min_share:
                continue
            unchecked = sorted(entry[members & ~bad])
            rows.append({"dish": x, "cluster": int(c), "photos": int(members.sum()), "known_wrong": known,
                         "share_known_wrong": round(known / members.sum(), 3), "unchecked": len(unchecked),
                         "unchecked_photos": " ".join(unchecked)})
            to_look += [(e, f"cluster {known}/{int(members.sum())} known wrong", known / members.sum())
                        for e in unchecked]
    rows.sort(key=lambda r: -r["share_known_wrong"])                  # the clearest clusters first
    return rows, [(e, why) for e, why, _ in sorted(to_look, key=lambda t: -t[2])]


def roc_auc(score, positive):
    from sklearn.metrics import roc_auc_score
    return round(float(roc_auc_score(positive, score)), 4)


def plot_curves(curves, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    dishes = [d for d in PLOT_DISHES if d in curves and curves[d]]
    fig, axes = plt.subplots(2, len(dishes), figsize=(2.6 * len(dishes), 4.6), dpi=150, squeeze=False)
    for j, dish in enumerate(dishes):
        ks = sorted(curves[dish])
        best = max(ks, key=lambda k: curves[dish][k][1])
        for row, (idx, name) in enumerate(((0, "inertia (elbow)"), (1, "silhouette"))):
            ax = axes[row][j]
            vals = [curves[dish][k][idx] for k in ks]
            ax.plot(ks, vals, color="#257de0", lw=2, marker="o", ms=4)
            ax.scatter([best], [curves[dish][best][idx]], s=70, facecolor="none", edgecolor="#191919", lw=1.2, zorder=4)
            ax.grid(color="#ececec", lw=0.8)
            ax.set_axisbelow(True)
            for s in ("top", "right"):
                ax.spines[s].set_visible(False)
            ax.tick_params(colors="#666666", labelsize=7)
            if j == 0:
                ax.set_ylabel(name, fontsize=8, color="#666666")
            if row == 0:
                ax.set_title(dish.removeprefix("kh_").replace("_", " "), fontsize=9, color="#191919")
            else:
                ax.set_xlabel("k", fontsize=8, color="#666666")
    fig.suptitle("K-Means per dish: elbow and silhouette (circled: chosen k, best silhouette)", fontsize=9,
                 x=0.01, ha="left", color="#191919")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def contact_sheet(rows, path, cols=8, size=160):
    from PIL import Image, ImageDraw
    rows = rows[:cols * 6]
    label_h = 30
    sheet_rows = max(1, (len(rows) + cols - 1) // cols)
    sheet = Image.new("RGB", (cols * size, sheet_rows * (size + label_h)), "white")
    draw = ImageDraw.Draw(sheet)
    if not rows:
        draw.text((8, 8), "No photos to review.", fill="#191919")
    for i, r in enumerate(rows):
        x, y = (i % cols) * size, (i // cols) * (size + label_h)
        with Image.open(path_of(r["entry"])) as im:
            im = im.convert("RGB")
            im.thumbnail((size - 6, size - 6))
            sheet.paste(im, (x + (size - im.width) // 2, y + (size - im.height) // 2))
        draw.text((x + 4, y + size), f"{i + 1}. {r['entry'].removeprefix('kh_')}"[:26], fill="#191919")
        caption = r.get("caption") or f"like {r['looks_like'].removeprefix('kh_')}"
        draw.text((x + 4, y + size + 13), caption[:26], fill="#666666")
    sheet.save(path, quality=88)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top", type=int, default=80, help="how many new suspects to list")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--min-known", type=int, default=3, help="cluster review: at least this many known-wrong photos")
    ap.add_argument("--min-share", type=float, default=0.25, help="cluster review: and at least this share of it")
    a = ap.parse_args()
    if a.top < 0:
        ap.error("--top must be zero or greater")

    d = load()
    is_kh = np.isin(d["kind"], ["kh", "kh_bad"])
    V_all, dish_all = d["vec"], d["dish"]
    V, dish, entry, bad = V_all[is_kh], dish_all[is_kh], d["entry"][is_kh], d["kind"][is_kh] == "kh_bad"
    kh_dishes = sorted(set(dish))
    ref = is_kh | (d["kind"] == "f101_train")                       # dish centres: Khmer + Food-101 train photos
    all_dishes = sorted(set(dish_all[ref]))
    sums = {x: V_all[ref & (dish_all == x)].sum(0) for x in all_dishes}
    counts = {x: int((ref & (dish_all == x)).sum()) for x in all_dishes}

    far, margin, looks, k_of, size_of, curves, k_rows = (np.zeros(len(V)), np.zeros(len(V)), np.empty(len(V), object),
                                                         np.zeros(len(V), int), np.zeros(len(V), int), {}, [])
    cluster_of = np.zeros(len(V), int)
    for x in kh_dishes:
        m = dish == x
        labels, centres, k, curve = cluster_dish(V[m], a.seed)
        curves[x], cluster_of[m] = curve, labels
        far[m] = far_scores(V[m], labels, centres)
        others = [o for o in all_dishes if o != x]
        mg, best = other_dish_margin(V[m], sums[x], counts[x], unit(np.stack([sums[o] for o in others])))
        margin[m], looks[m] = mg, np.array(others)[best]
        sizes = np.bincount(labels)
        k_of[m], size_of[m] = k, sizes[labels]
        k_rows.append({"dish": x, "photos": int(m.sum()), "known_wrong": int(bad[m].sum()), "k": k,
                       "silhouette": round(curve[k][1], 4) if k in curve else "",
                       "cluster_sizes": " ".join(map(str, sorted(sizes, reverse=True)))})
    suspicion = (percentile(far) + percentile(margin)) / 2

    order = np.argsort(-suspicion)
    top_n = lambda n: int(bad[order[:n]].sum())   # noqa: E731
    reason = known_reasons()
    drawing = np.array(["drawing" in reason.get(e, "").lower() for e in entry])
    rest = ~drawing                                  # good photos + known-wrong ones that are not drawings
    check = {
        "khmer_photos": int(len(V)), "known_wrong_labels": int(bad.sum()), "of_which_drawings": int(drawing.sum()),
        "roc_auc": {"far_from_own_cluster": roc_auc(far, bad), "closer_to_other_dish": roc_auc(margin, bad),
                    "suspicion": roc_auc(suspicion, bad)},
        "roc_auc_without_drawings": {"far_from_own_cluster": roc_auc(far[rest], bad[rest]),
                                     "closer_to_other_dish": roc_auc(margin[rest], bad[rest]),
                                     "suspicion": roc_auc(suspicion[rest], bad[rest])},
        "known_wrong_among_most_suspicious": {f"top_{n}": top_n(n) for n in (50, 100, 200, 400)},
        "share_known_wrong_if_random": round(float(bad.mean()), 4),
        "note": "AUC 0.5 = no better than chance, 1.0 = every known-wrong photo ranked above every other one. "
                "Drawings of a dish form a cluster of their own, so they are not far from their cluster's centre: "
                "they are found by cluster (cluster_review.csv), not by the score of one photo.",
    }
    review, to_look = review_clusters(dish, cluster_of, bad, entry, a.min_known, a.min_share)
    suspects = []
    for i in order[~bad[order]][:a.top]:
        why = []
        if margin[i] > 0:
            why.append(f"closer to {looks[i]}")
        if far[i] > 3:
            why.append("far from its group")
        if size_of[i] <= max(2, round(0.05 * (dish == dish[i]).sum())):
            why.append(f"in a cluster of {size_of[i]}")
        suspects.append({"rank": len(suspects) + 1, "entry": entry[i], "dish": dish[i],
                         "suspicion": round(float(suspicion[i]), 4), "looks_like": looks[i],
                         "margin": round(float(margin[i]), 4), "far_z": round(float(far[i]), 2),
                         "cluster_size": int(size_of[i]), "k": int(k_of[i]), "why": "; ".join(why)})

    OUT.mkdir(parents=True, exist_ok=True)
    reports = (
        ("suspects", suspects, ("rank", "entry", "dish", "suspicion", "looks_like", "margin", "far_z",
                                "cluster_size", "k", "why")),
        ("per_dish_k", k_rows, ("dish", "photos", "known_wrong", "k", "silhouette", "cluster_sizes")),
        ("cluster_review", review, ("dish", "cluster", "photos", "known_wrong", "share_known_wrong",
                                    "unchecked", "unchecked_photos")),
    )
    for name, rows, fields in reports:
        with open(OUT / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fields)
            w.writeheader()
            w.writerows(rows)
    (OUT / "known_bad_check.json").write_text(json.dumps(check, indent=2) + "\n")
    plot_curves(curves, OUT / "elbow_silhouette.png")
    contact_sheet(suspects, OUT / "suspects_sheet.jpg")
    contact_sheet([{"entry": e, "caption": why} for e, why in to_look], OUT / "cluster_sheet.jpg")
    print(json.dumps(check, indent=2))
    print(f"{len(suspects)} new suspects -> {(OUT / 'suspects.csv').relative_to(ROOT)}; {len(to_look)} unchecked "
          f"photos in {len(review)} clusters full of known-wrong ones -> cluster_review.csv")


if __name__ == "__main__":
    main()
