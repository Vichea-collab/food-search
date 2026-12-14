"""
Grad-CAM (Selvaraju et al., 2017): which parts of a photo the dish model looked at for its guess.

    venv/bin/python scripts/photos/gradcam.py models/food101_efficientnet_b0.pt            # Khmer test photos
    venv/bin/python scripts/photos/gradcam.py models/food101_efficientnet_b0.pt a.jpg b.jpg

Without photos it takes, for each of the weak dishes, one Khmer test photo the model gets right and one it gets wrong.
Writes results/food_classification/phase2/gradcam.png: the photo, and the same photo with the heat map.
"""
import argparse
from pathlib import Path

import torch
from PIL import Image

from evaluate_classifier import OUT, load
from train_khmer_finetune import DEVICE, build_transforms, khmer_list

WEAK = ["kh_kuy_teav", "kh_nhoam_svay", "kh_sach_ko_ang", "kh_chha_kdao", "kh_bok_lhong", "kh_borbor"]


def grad_cam(net, x, target=None):
    """-> (heat map 0..1 at the input's size, the guessed class, its probability). x: [1, 3, h, w]."""
    features = net.features(x)
    features.retain_grad()
    logits = net.classifier(torch.flatten(net.avgpool(features), 1))
    guess = int(logits.argmax(1))
    net.zero_grad()
    logits[0, guess if target is None else target].backward()
    weights = features.grad.mean(dim=(2, 3), keepdim=True)
    heat = (weights * features).sum(1, keepdim=True).relu()
    heat = torch.nn.functional.interpolate(heat, size=x.shape[2:], mode="bilinear", align_corners=False)[0, 0]
    heat = (heat - heat.min()) / (heat.max() - heat.min() + 1e-8)
    return heat.detach().cpu(), guess, logits.detach().softmax(1)[0, guess].item()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("photos", type=Path, nargs="*")
    ap.add_argument("--out", type=Path, default=OUT / "gradcam.png")
    a = ap.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    net, ckpt = load(a.checkpoint)
    classes, transform = ckpt["classes"], build_transforms()[1]
    for p in net.parameters():
        p.requires_grad_(True)

    def explain(path):
        with Image.open(path) as im:
            img = im.convert("RGB")
        x = transform(img).unsqueeze(0).to(DEVICE)
        heat, guess, prob = grad_cam(net, x)
        shown = (x[0].detach().cpu() * torch.tensor(ckpt["std"]).view(3, 1, 1)
                 + torch.tensor(ckpt["mean"]).view(3, 1, 1)).clamp(0, 1).permute(1, 2, 0)
        return shown, heat, classes[guess], prob

    rows = []
    if a.photos:
        rows = [(None, *explain(p)) for p in a.photos]
    else:
        test = khmer_list("split_test")
        for dish in WEAK:
            found = {}
            for path, true in test:
                if true != dish or len(found) == 2:
                    continue
                result = explain(path)
                found.setdefault(result[2] == dish, (true, *result))
            rows += [found[k] for k in (True, False) if k in found]

    fig, axes = plt.subplots(len(rows), 2, figsize=(6, 3 * len(rows)), squeeze=False)
    for (true, shown, heat, guess, prob), (left, right) in zip(rows, axes):
        name = lambda d: d.removeprefix("kh_").replace("_", " ")
        left.imshow(shown)
        left.set_title(f"true: {name(true)}" if true else "photo", fontsize=9)
        right.imshow(shown)
        right.imshow(heat, cmap="jet", alpha=0.45)
        right.set_title(f"guess: {name(guess)} ({prob:.0%})", fontsize=9, color="black" if true in (None, guess) else "red")
        left.axis("off")
        right.axis("off")
    fig.tight_layout()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, dpi=120)
    print(f"wrote {a.out} ({len(rows)} photos)")


if __name__ == "__main__":
    main()
