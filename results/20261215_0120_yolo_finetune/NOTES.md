# 20261215_0120_yolo_finetune

- Description: Fine-tune the grape detector on the organizers' dataset (grouped split, offline + online augmentation), compare organizers' init vs COCO init, test on logged sim frames
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261215_0120_yolo_finetune` (runs/, eval/, train logs, previews)
- Started: 2026-12-15 01:20
- Why: the mapping diagnosis (`results/20261212_1417_map_diag`) found all 25 lost grapes are lost at detection,
  20 of them small, faint bunches on the far row sides (0.8-1.0 m).
- Facts found:
  - Organizers' detector (`frasky_detection/config/weights.pt`, sha256 `e232f651…68ed70c2`): **YOLOv8m**, 25.9 M
    params, ultralytics 8.0.104, 2023-07-06, from `yolov8m.pt`, 300 epochs, data `dataset_sam_names.yaml`,
    imgsz 640, SGD lr0 0.01, mosaic 0.8, **scale 0.2** (weak zoom: little training on small bunches), degrees 15.
    Plain `torch.load` fails (old `ultralytics.yolo` module path): read it with `ultralytics.nn.tasks.torch_safe_load`.
  - Dataset: 10,905 images but only ~1,800 distinct photos. `grapevine` (10,009) = 910 photos x 11 shipped
    versions (original + angle±15, flip, blur, noise, scale, translate, multiply, 2 random combinations).
    A random split would leak copies of a photo into val; the split here is by photo.
- Config / command:
  - Env: `envs/yolo` (`scripts/cluster/setup_yolo_env.sh`, job 1125): ultralytics 8.4.174 (= simulator container),
    torch 2.13.0+cu129, albumentations 2.0.8.
  - Dataset (`src/detector/build_dataset.py` -> `data/processed/grapes_yolo_v1`): 85/15 split by photo per subset
    (seed 0), val = un-augmented originals only; photos resized to 1280 px long side. Train extra copies per original:
    6 (AI4A, wgsid, wGrape), 1 (grapevine, already 10 shipped), 2 (grape-free); each = one geometric
    (zoom-in crop / rotate ±20 + shear / perspective) + flip + 2-4 photometric (brightness-contrast, gamma,
    hue-saturation, colour jitter, blur x4 kinds, sharpen / unsharp, Gaussian / ISO noise, JPEG, CLAHE, shadow,
    light fog, sun flare, downscale, grey). Plus 2 "far" copies per positive photo: 2x2 / 3x3 grid of this and other
    train photos (grape-free included), each cell keeping its labels -> bunches 2-3x smaller, no unlabelled grape.
    First far-view design (shrink + paste onto a grape-free photo) dropped after the preview: visible
    picture-in-picture seam. Previews: `preview_aug.jpg`, `preview_far.jpg`.
  - Training (`src/detector/train.py`, `scripts/cluster/yolo_train.sbatch`, job 1814, 2x A100): imgsz 640, 100 epochs,
    patience 25, batch 32, AdamW lr0 1e-3 cosine, warm-up 2, close_mosaic 10, online mosaic 1.0, mixup 0.1,
    scale 0.6, degrees 5, HSV moderate. Two runs: `init_org` (organizers' YOLOv8m) and `init_coco` (COCO YOLO11m).
  - Evaluation in the same job: val on held-out photos, and `src/eval/offline_recall.py` on the 1,878 logged sim
    frames (`20261212_1417_map_diag/outputs/run1_diag`), for both runs and the organizers' weights. offline_recall
    now also reports per-threshold false-positive boxes and the share of in-view frames each grape is boxed in.
  - Caveat: the organizers' model may have been trained on these photos, so its val score is not comparable;
    the sim-frame recall is the fair comparison. Baseline there (organizers' weights): 261/270 grapes boxed at
    conf >= 0.5 in some frame, 226 at >= 0.7.
- Run notes (job 1814, 2026-12-15 06:07-07:20, 1 h 13 min):
  - Dataset build 15 min (32 workers): train 17,172 images / 162,125 boxes, val 270 originals / 1,886 boxes.
  - Both runs early-stopped (patience 25): `init_org` best at epoch 15 of 40, `init_coco` best at epoch 21 of 46
    (about 65-70 s per epoch on one A100).
  - Path bug: `scripts/env.sh` exports `EXP=$HEAVY/experiments` and `DATA=$HEAVY/data`, which overrode the job's
    EXP and DATA defaults. The dataset was written to `data/` and the runs to `experiments/{runs,eval}`. Moved by hand
    to `data/processed/grapes_yolo_v1` and this experiment folder (`data.yaml` path rewritten; the old label caches
    kept as `*.cache.stale`; `runs/*/args.yaml` and `summary.json` still show the old paths). The sbatch now keeps
    the caller's EXP, refuses `experiments/` itself, and reads the dataset path from `YOLO_DATA`.
- Result / metrics:
  - Held-out real photos (270 originals, val split by photo):

    | model | P | R | mAP50 | mAP50-95 |
    |---|---|---|---|---|
    | organizers' weights | 0.874 | 0.760 | 0.829 | 0.542 |
    | init_org (fine-tuned) | 0.797 | 0.656 | 0.732 | 0.428 |
    | init_coco (fine-tuned) | 0.783 | 0.683 | 0.750 | 0.437 |

    The organizers' model scores highest here, but it was very likely trained on these same photos: fine-tuning it
    drops its val mAP50 to 0.67 after one epoch, and the independent COCO run levels off at the same 0.73-0.75.
    So 0.83 is probably memorised val photos, not a better detector. This table does not decide anything.
  - Logged simulator frames (`run1_diag`, 1,062 frames with predictions; the map keeps detections with conf > 0.7,
    so the 0.7 rows are the ones that matter):

    | conf | model | grapes boxed (>=1 frame) | >=3 frames | >=5 frames | mean share of in-view frames boxed | boxes on no visible grape |
    |---|---|---|---|---|---|---|
    | 0.5 | organizers | 261 | 235 | 215 | 0.568 | 63 (0.059 / frame) |
    | 0.5 | init_org | 266 | 266 | 264 | 0.729 | 110 (0.104 / frame) |
    | 0.5 | init_coco | 266 | 265 | 263 | 0.730 | 108 (0.102 / frame) |
    | **0.7** | organizers | 226 | 201 | 166 | 0.455 | 25 (0.024 / frame) |
    | **0.7** | **init_org** | **265** | **263** | **259** | **0.677** | 45 (0.042 / frame) |
    | **0.7** | init_coco | 264 | 263 | 256 | 0.676 | 48 (0.045 / frame) |

  - Grapes boxed in fewer than 3 frames at 0.7: organizers 69, init_org 7; init_org fixes 62 and loses none. The 7
    left are 45, 90, 120, 135, 180, 225, 270, all at row ends.
  - Eval files copied to `eval/`, training curves to `train_curves_init_{org,coco}.png`.
- Conclusion:
  - On the simulator frames, fine-tuning is a large gain where it counts (conf 0.7): 265 vs 226 grapes boxed, and
    each grape is boxed in about half again as many frames (0.68 vs 0.46). That covers the far-side losses from
    the mapping diagnosis.
  - Cost: about twice as many boxes that match no visible grape (45 vs 25 over 1,062 frames at 0.7). Some may be
    partly hidden real grapes the visibility check drops. Whether they become false map entries needs a sim run.
  - The two inits are equal. Pick **init_org** (`runs/init_org/weights/best.pt`): same YOLOv8m architecture as the
    shipped weights, so it is the safest drop-in for the container's detector.
  - Not yet checked: loading in the container (Python 3.8, torch 2.4.1), and a real MAP run with the new weights
    (expected near 265/270 mapped if the tracker keeps up; baseline 226 in `20261123_2105_cluster_map`, 245 in
    `20261212_1417_map_diag`).
