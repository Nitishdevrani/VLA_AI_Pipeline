# 20261212_0304_vlm4b_probe: Ultralytics VLM-4B zero-shot grape detection

Goal: try Ultralytics' hosted zero-shot detector (vlm-4b; vlm-2b as the fast variant) on our
simulator camera frames and compare it with the organizers' YOLO (`frasky_detection/config/weights.pt`).

## What VLM1 is (from Ultralytics' pages, 12 Dec 2026)
- Hosted only: `POST https://api.ultralytics.com/v1/predict`, Bearer API key. No downloadable weights.
- Text prompts as classes (1-200), one image per request (<= 4.5 MB). Free "for a limited time", 300 req/min.
- Returns boxes and class names only, **no confidence score**.
- Vendor numbers: mAP50 0.435 (2B) / 0.460 (4B), median 0.31 s / 0.39 s per image.

## Test set
62 frames on anvme (`$HEAVY/experiments/20261212_0304_vlm4b_probe/split`):
30 random monitoring photos from job 66846433, each split into `_close` (APPROACH view) and
`_sign` (sign view), plus two spray-probe frames.

## YOLO baseline (done)
`yolo_probe.py`, conf 0.25, in the sim container: 1-7 boxes per frame, outputs in `yolo/`.
It misses small far panels at row ends (e.g. 148_sign).

## VLM-4B (waiting for an API key)
`vlm_probe.py --images split --out vlm4b --model vlm-4b --classes "grape cluster"` from the login node
(compute nodes have no internet).

## Limits that matter for the challenge
- Needs internet at run time, so it cannot run inside the Leonardo sim job or an offline robot.
- No confidence, so the tracker's `confidence_min` gate cannot be used as is.
- Best fit: an offline check or auto-labelling tool, not the live detector.
