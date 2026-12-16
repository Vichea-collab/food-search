"""K-fold cross-validation (scripts/photos/kfold_khmer.py) and K-Means label check (scripts/photos/cluster_khmer.py)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "photos"))
from cluster_khmer import cluster_dish, far_scores, other_dish_margin, review_clusters, robust_z, unit   # noqa: E402
from kfold_khmer import make_folds, near_copy_groups, wilson   # noqa: E402

RNG = np.random.default_rng(0)


def test_every_photo_is_tested_in_exactly_one_fold_and_near_copies_stay_together():
    y = np.array(["a"] * 30 + ["b"] * 30)
    groups = np.arange(60)
    groups[[1, 2, 3]] = 1                                    # three near-copies
    fold = make_folds(y, groups, 5, seed=1)
    assert set(fold) == set(range(5)) and len(fold) == 60
    assert len(set(fold[[1, 2, 3]])) == 1
    for i in range(5):                                        # stratified: both dishes in every fold
        assert set(y[fold == i]) == {"a", "b"}


def test_near_copies_are_grouped_through_each_other():
    v = unit(np.array([[1, 0, 0], [0.99, 0.14, 0], [0.97, 0.28, 0], [0, 0, 1.0]]))
    g = near_copy_groups(v, 0.985)
    assert g[0] == g[1] == g[2] != g[3]                      # 0~1 and 1~2 link 0 and 2, though 0 and 2 are < 0.985


def test_wilson_interval_is_wide_for_few_photos():
    low10, high10 = wilson(8, 10)
    low250, high250 = wilson(200, 250)
    assert low10 < 0.8 < high10 and low250 < 0.8 < high250
    assert (high10 - low10) > 4 * (high250 - low250)


def test_robust_z_flags_the_outlier_only():
    z = robust_z(np.array([0.10, 0.11, 0.09, 0.10, 0.12, 0.60]))
    assert z[-1] > 5 and np.all(np.abs(z[:-1]) < 3)


def test_a_photo_of_another_dish_is_far_and_closer_to_that_dish():
    a_centre, b_centre = unit(RNG.normal(size=32)), unit(RNG.normal(size=32))
    V = unit(a_centre + 0.15 * RNG.normal(size=(40, 32)))
    V[-1] = unit(b_centre + 0.15 * RNG.normal(size=32))      # labelled "a", looks like "b"
    labels, centres, k, _ = cluster_dish(V, seed=0)
    far = far_scores(V, labels, centres)
    margin, best = other_dish_margin(V, V.sum(0), len(V), b_centre[None, :])
    assert margin[-1] > 0 and np.all(margin[:-1] < 0)
    assert far[-1] == far.max() or labels[-1] not in labels[:-1]  # far from its cluster, or alone in its own


def test_a_cluster_mostly_known_wrong_lists_its_unchecked_members():
    dish = np.array(["a"] * 10)
    cluster = np.array([0] * 6 + [1] * 4)                    # cluster 1: 3 known drawings + 1 unchecked photo
    bad = np.array([False] * 6 + [True, True, True, False])
    entry = np.array([f"a/{i}" for i in range(10)])
    rows, to_look = review_clusters(dish, cluster, bad, entry, min_known=3, min_share=0.25)
    assert [r["cluster"] for r in rows] == [1] and [e for e, _ in to_look] == ["a/9"]
