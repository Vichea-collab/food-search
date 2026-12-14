"""
Score dish-photo checkpoints: temperature and confidence thresholds from the VALIDATION photos, results on the TEST photos.

    venv/bin/python scripts/photos/evaluate_classifier.py models/food101_efficientnet_b0.v3.pt \\
        --compare models/food101_efficientnet_b0.pt [--write]

Writes to results/food_classification/phase2/: summary.json, per_dish.csv (precision, recall, F1 of all 134 dishes),
confusion_khmer.png, and the compared model's per_dish_compare.csv. --write stores the temperature and the test scores
in the checkpoint, where the app and its demo page read them.

The compared (older) model picked its epoch on these test photos and has trained on photos that are in val now, so
its numbers are flattering; only its test column is shown.
"""
import argparse
import csv
import json
from pathlib import Path

import torch
import torch.nn as nn
import torchvision

from split_khfood import listed
from train_classifier import food101_train_val, mean_recall, predict
from train_khmer_finetune import COMBINED_DIR, DEVICE, ROOT, build_transforms, food101_list, khmer_list, loader_for

OUT = ROOT / "results" / "food_classification" / "phase2"


def fit_temperature(logits, targets):
    """One number that divides the logits so that 'N% sure' is right about N% of the time (Guo et al., 2017)."""
    log_t = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.1, max_iter=100)

    def closure():
        opt.zero_grad()
        loss = nn.functional.cross_entropy(logits / log_t.exp(), targets)
        loss.backward()
        return loss

    opt.step(closure)
    return log_t.exp().item()


def calibration_error(probs, targets, bins=15):
    """Expected calibration error: the average gap between how sure the model says it is and how often it is right."""
    conf, pred = probs.max(1)
    right = (pred == targets).float()
    index = (conf * bins).long().clamp(max=bins - 1)
    return sum((index == b).float().mean().item() * abs(right[index == b].mean().item() - conf[index == b].mean().item())
               for b in range(bins) if (index == b).any())


def threshold_for(probs, targets, precision):
    """The lowest confidence at which the accepted guesses are right at least `precision` of the time."""
    conf, pred = probs.max(1)
    right = pred == targets
    for step in range(20, 96):
        accepted = conf >= step / 100
        if accepted.any() and right[accepted].float().mean().item() >= precision:
            return step / 100
    return 0.95


def at_threshold(probs, targets, threshold):
    conf, pred = probs.max(1)
    accepted = conf >= threshold
    return {"threshold": threshold, "answered": round(accepted.float().mean().item(), 4),
            "right_when_answered": round((pred[accepted] == targets[accepted]).float().mean().item(), 4) if accepted.any() else None}


def scores(logits, targets):
    top = logits.topk(5, 1).indices.eq(targets.view(-1, 1))
    return {"top1": round(top[:, 0].float().mean().item(), 4), "top3": round(top[:, :3].any(1).float().mean().item(), 4),
            "top5": round(top.any(1).float().mean().item(), 4), "photos": len(targets)}


def per_dish(logits, targets, classes):
    pred, rows = logits.argmax(1), []
    for i, dish in enumerate(classes):
        support, guessed = int((targets == i).sum()), int((pred == i).sum())
        hit = int(((targets == i) & (pred == i)).sum())
        precision, recall = hit / guessed if guessed else 0.0, hit / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        rows.append({"dish": dish, "photos": support, "correct": hit, "precision": round(precision, 4),
                     "recall": round(recall, 4), "f1": round(f1, 4)})
    return rows


def confusion_plot(logits, targets, classes, path):
    """Khmer test photos: rows = the true dish, columns = the guess ('Food-101' gathers the international dishes)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    khmer = [i for i, c in enumerate(classes) if c.startswith("kh_")]
    column = {c: n for n, c in enumerate(khmer)}
    matrix = torch.zeros(len(khmer), len(khmer) + 1)
    for t, g in zip(targets.tolist(), logits.argmax(1).tolist()):
        if t in column:
            matrix[column[t], column.get(g, len(khmer))] += 1
    share = matrix / matrix.sum(1, keepdim=True).clamp(min=1)
    names = [classes[i][3:].replace("_", " ") for i in khmer]
    fig, ax = plt.subplots(figsize=(13, 12))
    ax.imshow(share.numpy(), cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(len(khmer) + 1), names + ["Food-101"], rotation=90, fontsize=8)
    ax.set_yticks(range(len(khmer)), names, fontsize=8)
    ax.set_xlabel("guessed")
    ax.set_ylabel("true dish")
    for r, c in (matrix > 0).nonzero().tolist():
        ax.text(c, r, int(matrix[r, c]), ha="center", va="center", fontsize=7,
                color="white" if share[r, c] > 0.5 else "black")
    ax.set_title("Khmer test photos: confusion matrix")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def load(path):
    ckpt = torch.load(path, map_location="cpu", weights_only=True)
    net = torchvision.models.efficientnet_b0(weights=None)
    net.classifier[1] = nn.Linear(net.classifier[1].in_features, len(ckpt["classes"]))
    net.load_state_dict(ckpt["state_dict"])
    return net.to(DEVICE).eval(), ckpt


def run(path, sets):
    """-> (ckpt, {set name: (logits, targets)})"""
    net, ckpt = load(path)
    index = {c: i for i, c in enumerate(ckpt["classes"])}
    transform = build_transforms()[1]
    return ckpt, {name: predict(net, loader_for(samples, index, transform, False, 6)) for name, samples in sets.items()}


def checked_mask(samples):
    """True for the Khmer test photos whose label survived the check by eye (khmer_split/test_label_errors.txt)."""
    wrong = listed(ROOT / "results/food_classification/khmer_split/test_label_errors.txt")
    return torch.tensor([f"{dish}/{path.stem}" not in wrong for path, dish in samples])


def test_report(out, temperature, classes, checked):
    """Scores of one model on the two test sets, with its own temperature. `checked`: the mask of checked_mask."""
    k_logits, k_targets = out["khmer_test"]
    f_logits, f_targets = out["food101_test"]
    logits, targets = torch.cat([f_logits, k_logits]), torch.cat([f_targets, k_targets])
    rows = per_dish(logits, targets, classes)
    khmer_rows = [r for r in rows if r["dish"].startswith("kh_")]
    fresh = {}
    if "khmer_fresh" in out:                        # newer photos held out from training (khmer_split/fresh_test.txt)
        logits_new, targets_new = out["khmer_fresh"]
        fresh = {"khmer_fresh": scores(logits_new, targets_new) | {"correct_per_dish": {
            r["dish"]: f"{r['correct']}/{r['photos']}" for r in per_dish(logits_new, targets_new, classes) if r["photos"]}}}
    return fresh | {"khmer": scores(k_logits, k_targets) | {"mean_recall": round(mean_recall(k_logits, k_targets), 4)},
            "khmer_checked_labels": scores(k_logits[checked], k_targets[checked])
            | {"mean_recall": round(mean_recall(k_logits[checked], k_targets[checked]), 4)},
            "food101": scores(f_logits, f_targets),
            "macro_f1_all": round(sum(r["f1"] for r in rows) / len(rows), 4),
            "macro_f1_khmer": round(sum(r["f1"] for r in khmer_rows) / len(khmer_rows), 4),
            "calibration_error_khmer": round(calibration_error((k_logits / temperature).softmax(1), k_targets), 4),
            "calibration_error_food101": round(calibration_error((f_logits / temperature).softmax(1), f_targets), 4)}, rows


def write_rows(rows, path):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("--compare", type=Path, help="an older checkpoint, scored on the same test photos")
    ap.add_argument("--write", action="store_true", help="store temperature and test scores in the checkpoint")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    tests = {"khmer_test": khmer_list("split_test"), "food101_test": food101_list("test")}
    if (COMBINED_DIR / "meta/split_fresh_test.txt").exists():
        tests["khmer_fresh"] = khmer_list("split_fresh_test")
    ckpt, out = run(a.checkpoint, {"khmer_val": khmer_list("split_val"), "food101_val": food101_train_val()[1], **tests})
    val_logits = torch.cat([out["khmer_val"][0], out["food101_val"][0]])
    val_targets = torch.cat([out["khmer_val"][1], out["food101_val"][1]])
    temperature = fit_temperature(val_logits, val_targets)
    val_probs = (val_logits / temperature).softmax(1)
    sure, low = threshold_for(val_probs, val_targets, 0.90), threshold_for(val_probs, val_targets, 0.75)

    checked = checked_mask(tests["khmer_test"])
    report, rows = test_report(out, temperature, ckpt["classes"], checked)
    k_logits, k_targets = out["khmer_test"]
    probs = (k_logits / temperature).softmax(1)
    summary = {"checkpoint": str(a.checkpoint), "temperature": round(temperature, 4),
               "validation": {"calibration_error_before": round(calibration_error(val_logits.softmax(1), val_targets), 4),
                              "calibration_error_after": round(calibration_error(val_probs, val_targets), 4),
                              "sure_at": sure, "low_at": low},
               "test": report,
               "khmer_test_at_thresholds": {"sure": at_threshold(probs, k_targets, sure),
                                            "low": at_threshold(probs, k_targets, low)}}
    write_rows(rows, a.out / "per_dish.csv")
    confusion_plot(k_logits, k_targets, ckpt["classes"], a.out / "confusion_khmer.png")
    if a.compare:
        old_ckpt, old_out = run(a.compare, tests)
        old_report, old_rows = test_report(old_out, old_ckpt.get("temperature", 1.0), old_ckpt["classes"], checked)
        summary["compared_with"] = {"checkpoint": str(a.compare), "test": old_report}
        write_rows(old_rows, a.out / "per_dish_compare.csv")
    (a.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    if a.write:
        ckpt.update(temperature=temperature, test_top1=(report["food101"]["top1"] + report["khmer"]["top1"]) / 2,
                    test_top1_food101=report["food101"]["top1"], test_top5_food101=report["food101"]["top5"],
                    test_top1_khmer=report["khmer"]["top1"], test_top5_khmer=report["khmer"]["top5"],
                    food101_test_sample=250)
        torch.save(ckpt, a.checkpoint)
        print(f"wrote temperature and test scores into {a.checkpoint}")


if __name__ == "__main__":
    main()
