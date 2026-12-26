#!/usr/bin/env python3
"""Fine-tune a YOLO grape detector (ultralytics) on the set from build_dataset.py.

Settings chosen for this task (single class, many small far-away bunches, deployed at 640 px on a
640x480 robot camera):
  - imgsz 640, as deployed; scale 0.6 (online zoom in/out) and mosaic, which put many small bunches in
    each batch; mixup 0.1; close_mosaic 10 (last epochs on whole images, as at inference).
  - fine-tuning: AdamW, lr0 1e-3 with cosine decay and a short warm-up, so the starting weights are not
    wiped out in the first epochs; early stop after 25 epochs without val improvement.
  - offline copies already carry blur / sharpen / noise / colour changes, so online HSV stays moderate.

    python3 train.py --data DATA/data.yaml --model weights_organizers.pt --name init_org --project RUNS [--device 0]
"""
import argparse
import json
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--model", required=True, help="starting weights (.pt)")
    ap.add_argument("--project", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--patience", type=int, default=25)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--lr0", type=float, default=1e-3)
    ap.add_argument("--device", default="0")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    from ultralytics import YOLO
    if a.resume:
        model = YOLO(os.path.join(a.project, a.name, "weights", "last.pt"))
        model.train(resume=True)
        return
    model = YOLO(a.model)
    hyp = dict(
        data=a.data, epochs=a.epochs, patience=a.patience, batch=a.batch, imgsz=a.imgsz, device=a.device,
        workers=a.workers, seed=a.seed, project=a.project, name=a.name, exist_ok=True, plots=True,
        optimizer="AdamW", lr0=a.lr0, lrf=0.05, cos_lr=True, warmup_epochs=2, weight_decay=5e-4,
        single_cls=True, close_mosaic=10,
        mosaic=1.0, mixup=0.1, scale=0.6, translate=0.1, degrees=5.0, shear=2.0, perspective=0.0,
        fliplr=0.5, flipud=0.0, hsv_h=0.015, hsv_s=0.5, hsv_v=0.35,
    )
    results = model.train(**hyp)
    out = os.path.join(a.project, a.name)
    m = getattr(results, "results_dict", {}) or {}
    json.dump({"hyp": hyp, "init": a.model, "final_val": {k: float(v) for k, v in m.items()}},
              open(os.path.join(out, "summary.json"), "w"), indent=1)
    print("done:", out, m)


if __name__ == "__main__":
    main()
