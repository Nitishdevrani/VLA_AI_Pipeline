#!/usr/bin/env python3
"""Sign-number lookup sheet: one tile per simulator number sign, with the map entry that sits on it.
Evaluation tool only: the ground truth must never go into a submission.

Each row side is a block of 45 tiles in sign order (3 lines of 15). A tile shows the sign number
large and our map entry number under it ("map 358"); red tile = no map entry on that sign. Spray-test
grapes (--spray, spray_check.py JSONs) get a blue (all hits) or orange (a miss) frame. Map entries on
no grape are listed at the bottom. Also writes a CSV: map id -> sign.

    python3 src/eval/sign_map.py --map results/.../mapping.json --out sign_map.png --csv sign_table.csv \
        [--spray a.json,b.json]
"""
import argparse
import csv
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from score_mapping import match  # noqa: E402

GT = os.path.join(HERE, "..", "..", "docs", "source", "simulator", "grapes_ground_truth.json")
FONT = "/usr/share/fonts/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"
TW, TH, GAP = 92, 64, 6        # tile size and gap
PER_LINE = 15
MARGIN = 28
GREEN, RED, GREY = (40, 130, 60), (200, 50, 50), (120, 120, 120)
BLUE, ORANGE = (30, 90, 220), (235, 120, 0)


def font(size, bold=False):
    try:
        return ImageFont.truetype(FONT_B if bold else FONT, size)
    except OSError:
        return ImageFont.load_default()


def centred(dr, cx, y, text, f, fill):
    dr.text((cx - dr.textlength(text, font=f) / 2, y), text, font=f, fill=fill)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--gt", default=GT)
    ap.add_argument("--spray", help="spray_check.py output(s), comma-separated, to mark tested grapes")
    ap.add_argument("--out", required=True)
    ap.add_argument("--csv")
    a = ap.parse_args()
    entries = json.load(open(a.map))
    gtl = json.load(open(a.gt))
    sprayed = {}
    for f in (a.spray.split(",") if a.spray else []):
        for o in json.load(open(f)):
            if "nozzle" in o:
                sprayed.setdefault(o["id"], []).append(o["nozzle"]["hits_target"])

    by_sign, phantoms, rows = {}, [], []
    for e in entries:
        gid, d, _ = match(e, gtl)
        rows.append((e["id"], gid, d))
        if gid is None:
            phantoms.append(e["id"])
        else:
            by_sign.setdefault(gid, []).append(e["id"])

    block_h = 46 + 3 * (TH + GAP)
    W = 2 * MARGIN + PER_LINE * (TW + GAP)
    H = 150 + 6 * (block_h + 22) + 90
    img = Image.new("RGB", (W, H), (252, 252, 250))
    dr = ImageDraw.Draw(img)
    f_title, f_sub, f_blk = font(28, True), font(15), font(19, True)
    f_num, f_map, f_small = font(24, True), font(14), font(14)

    found = len(by_sign)
    dr.text((MARGIN, 20), "Sign number  →  our map number", font=f_title, fill=(20, 20, 20))
    dr.text((MARGIN, 62), "Each tile is one grape. Big number = the sign in the simulator. "
            "Small text = the number our map gave that grape.", font=f_sub, fill=(60, 60, 60))
    dr.text((MARGIN, 84), "Example: to spray sign 11, send the robot to map 358. \"map 390+391\" = two map entries on one grape.   "
            "%d of 270 signs found." % found, font=f_sub, fill=(60, 60, 60))
    lx = MARGIN
    for col, text in ((GREEN, "found"), (RED, "missed by mapping"), (BLUE, "spray test: hit"),
                      (ORANGE, "spray test: missed at least once")):
        dr.rectangle([lx, 114, lx + 18, 132], outline=col, width=4 if col in (BLUE, ORANGE) else 0,
                     fill=None if col in (BLUE, ORANGE) else col)
        dr.text((lx + 26, 114), text, font=f_sub, fill=(40, 40, 40))
        lx += 60 + int(dr.textlength(text, font=f_sub))

    y = 150
    for k in range(6):
        ids = list(range(k * 45 + 1, k * 45 + 46))
        n = sum(1 for i in ids if i in by_sign)
        dr.text((MARGIN, y), "Row side %d:  signs %d–%d" % (k + 1, ids[0], ids[-1]), font=f_blk,
                fill=(20, 20, 20))
        t = "%d of 45 found" % n
        dr.text((MARGIN + 330, y + 2), t, font=f_sub, fill=GREEN if n == 45 else RED)
        for j, i in enumerate(ids):
            tx = MARGIN + (j % PER_LINE) * (TW + GAP)
            ty = y + 40 + (j // PER_LINE) * (TH + GAP)
            maps = by_sign.get(i, [])
            fill = (235, 245, 236) if maps else (250, 225, 222)
            dr.rectangle([tx, ty, tx + TW, ty + TH], fill=fill, outline=GREEN if maps else RED, width=2)
            centred(dr, tx + TW / 2, ty + 5, str(i), f_num, (20, 20, 20) if maps else RED)
            sub = ("map " + "+".join(str(m) for m in maps)) if maps else "missed"
            if len(maps) > 2:
                sub = "map %d (+%d)" % (maps[0], len(maps) - 1)
            fs = f_map
            for size in (14, 12, 11, 10):  # shrink to fit when 2-3 entries share a sign
                fs = font(size)
                if dr.textlength(sub, font=fs) <= TW - 6:
                    break
            centred(dr, tx + TW / 2, ty + 38, sub, fs, (40, 40, 40) if maps else RED)
            tested = [h for m in maps for h in sprayed.get(m, [])]
            if tested:
                dr.rectangle([tx - 3, ty - 3, tx + TW + 3, ty + TH + 3], outline=BLUE if all(tested) else ORANGE,
                             width=5)
        y += block_h + 22
    dr.text((MARGIN, y + 4), "Map entries that sit on no grape (mostly row ends): %s"
            % ", ".join(str(p) for p in sorted(phantoms)), font=f_small, fill=(90, 90, 90))
    multi = ["sign %d = map %s" % (i, " + ".join(str(m) for m in by_sign[i])) for i in sorted(by_sign)
             if len(by_sign[i]) > 2]
    if multi:
        dr.text((MARGIN, y + 48), "More than two map entries on one sign: " + "; ".join(multi),
                font=f_small, fill=(90, 90, 90))
    dr.text((MARGIN, y + 26), "Positions compared with the simulator's sign positions (evaluation only). "
            "Our map numbers come from the detector, in the order it first saw each bunch.",
            font=f_small, fill=(90, 90, 90))
    img.save(a.out)
    print("wrote %s (%dx%d), %d signs found, %d phantoms" % (a.out, W, H, found, len(phantoms)))

    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sign", "map_id", "offset_m", "spray_test"])
            for i in range(1, 271):
                for m in by_sign.get(i, [None]):
                    d = next((r[2] for r in rows if r[0] == m), None)
                    st = sprayed.get(m)
                    w.writerow([i, m if m is not None else "missed", "%.3f" % d if d is not None else "",
                                "" if st is None else "/".join("hit" if h else "miss" for h in st)])
            for m in sorted(phantoms):
                w.writerow(["none", m, "", ""])
        print("wrote %s" % a.csv)


if __name__ == "__main__":
    main()
