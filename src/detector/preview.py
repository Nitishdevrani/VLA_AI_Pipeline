#!/usr/bin/env python3
"""Contact sheet of a built YOLO set with its boxes drawn, to check the augmentation by eye.

    python3 preview.py --data $HEAVY/data/processed/grapes_yolo_v1 --out sheet.jpg [--n 24] [--kind aug|far|orig|all]
"""
import argparse
import os
import random

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--split", default="train")
    ap.add_argument("--kind", default="all", choices=["all", "orig", "aug", "far"])
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--cols", type=int, default=6)
    ap.add_argument("--tile", type=int, default=320)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    d = os.path.join(a.data, "images", a.split)
    names = sorted(os.listdir(d))
    pick = {"orig": lambda n: "__aug" not in n and "__far" not in n, "aug": lambda n: "__aug" in n,
            "far": lambda n: "__far" in n, "all": lambda n: True}[a.kind]
    names = [n for n in names if pick(n)]
    random.Random(a.seed).shuffle(names)
    tiles = []
    for n in names[:a.n]:
        im = cv2.imread(os.path.join(d, n))
        h, w = im.shape[:2]
        lp = os.path.join(a.data, "labels", a.split, os.path.splitext(n)[0] + ".txt")
        for line in open(lp) if os.path.exists(lp) else []:
            _, cx, cy, bw, bh = map(float, line.split())
            p1 = (int((cx - bw / 2) * w), int((cy - bh / 2) * h))
            p2 = (int((cx + bw / 2) * w), int((cy + bh / 2) * h))
            cv2.rectangle(im, p1, p2, (0, 255, 255), max(2, w // 300))
        s = a.tile / max(h, w)
        im = cv2.resize(im, (int(w * s), int(h * s)))
        t = np.zeros((a.tile, a.tile, 3), np.uint8)
        t[:im.shape[0], :im.shape[1]] = im
        cv2.putText(t, n[:40], (4, a.tile - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1)
        tiles.append(t)
    while len(tiles) % a.cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + a.cols]) for i in range(0, len(tiles), a.cols)]
    cv2.imwrite(a.out, np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print("wrote", a.out, len(tiles), "tiles")


if __name__ == "__main__":
    main()
