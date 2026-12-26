#!/usr/bin/env python3
"""Build the YOLO training set from the organizers' Grapes_Dataset: grouped split + offline augmentation.

Why grouped: the grapevine subset (10,009 images) is only 910 photos, each saved 11 times with a prefix
(angle15_, flip_, blurrandom_, scalerandom_, ...). A random split would put copies of one photo in both
train and val and make val scores meaningless. Here every photo and all its copies go to the same split,
and val keeps only the un-augmented original, so it measures real generalisation.

Train set = every train image as shipped (the grapevine copies included), large photos resized to a
1280 px long side, plus K augmented copies per original photo, made with albumentations (boxes kept in
step). Two kinds of copy:
  - "view": one geometric change (zoom-in crop, rotation / shear, perspective) and 2-4 photometric ones
    (brightness / contrast / gamma, saturation / hue, blur of several kinds, sharpen, noise, JPEG, CLAHE,
    shadow, fog, sun flare, low resolution, grey).
  - "far": a 2x2 or 3x3 grid of this photo and other train photos (grape-free ones included), each cell
    keeping its labels, then photometric changes: bunches 2-3x smaller, like the far row sides in the
    simulator, with no unlabelled grape and no pasted-on-background seam.
Online augmentation (mosaic, scale, HSV, flips) is added by ultralytics at training time on top.

    python3 build_dataset.py --src $HEAVY/data/raw/Grapes_Dataset --out $HEAVY/data/processed/grapes_yolo_v1 \
        [--val-frac 0.15] [--seed 0] [--k-field 6] [--k-grapevine 1] [--k-far 2] [--workers 16]
The source is never modified. Writes data.yaml, split.json (which photo went where) and stats.json.
"""
import argparse
import collections
import json
import os
import random
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

cv2.setNumThreads(1)  # one process per CPU already; OpenCV's own thread pool per process only thrashes

SUBSETS = ["grapevine", "AI4A", "wgsid", "wGrape", "wGrape/without_Bunches"]
FIELD = {"AI4A", "wgsid", "wGrape"}  # field-view photos with several, smaller bunches (closest to the robot view)
NEG = "wGrape/without_Bunches"
GV_PREFIX = re.compile(r"^(angle-?15_|randomcombination\d_|scalerandom_|blurrandom_|flip_|multiplyrandom_|"
                       r"noiserandom_|translaterandom_)")
MAX_SIDE = 1280
MIN_BOX_PX = 4  # drop boxes smaller than this (in the written image) after augmentation


def read_labels(path):
    boxes, cls = [], []
    if os.path.exists(path):
        for line in open(path):
            v = line.split()
            if len(v) != 5:
                continue
            c, cx, cy, w, h = int(float(v[0])), *map(float, v[1:])
            # clip to the image; some source boxes poke out by rounding
            x1, y1 = max(0.0, cx - w / 2), max(0.0, cy - h / 2)
            x2, y2 = min(1.0, cx + w / 2), min(1.0, cy + h / 2)
            if x2 - x1 > 1e-4 and y2 - y1 > 1e-4:
                boxes.append([(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1])
                cls.append(c)
    return boxes, cls


def write_labels(path, boxes, cls):
    with open(path, "w") as f:
        for b, c in zip(boxes, cls):
            f.write("%d %.6f %.6f %.6f %.6f\n" % (c, *b))


def load(path):
    im = cv2.imread(path, cv2.IMREAD_COLOR)
    if im is None:
        raise IOError("cannot read " + path)
    h, w = im.shape[:2]
    s = MAX_SIDE / max(h, w)
    if s < 1:
        im = cv2.resize(im, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    return im


def drop_tiny(im, boxes, cls):
    h, w = im.shape[:2]
    keep = [i for i, b in enumerate(boxes) if b[2] * w >= MIN_BOX_PX and b[3] * h >= MIN_BOX_PX]
    return [boxes[i] for i in keep], [cls[i] for i in keep]


def photometric(A, p_each=0.5):
    """2-4 colour / quality changes, each from a family a camera in a vineyard really produces."""
    return A.SomeOf([
        A.RandomBrightnessContrast(brightness_limit=0.3, contrast_limit=0.3, p=1),
        A.RandomGamma(gamma_limit=(70, 140), p=1),
        A.HueSaturationValue(hue_shift_limit=8, sat_shift_limit=40, val_shift_limit=25, p=1),
        A.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.5, hue=0.03, p=1),
        A.OneOf([A.GaussianBlur(blur_limit=(3, 7)), A.MotionBlur(blur_limit=(3, 9)),
                 A.Defocus(radius=(2, 4)), A.MedianBlur(blur_limit=5)], p=1),
        A.OneOf([A.Sharpen(alpha=(0.2, 0.5), lightness=(0.8, 1.2)), A.UnsharpMask(blur_limit=(3, 7))], p=1),
        A.OneOf([A.GaussNoise(std_range=(0.02, 0.08)), A.ISONoise(color_shift=(0.01, 0.05), intensity=(0.1, 0.5))], p=1),
        A.ImageCompression(quality_range=(35, 90), p=1),
        A.CLAHE(clip_limit=(1, 3), p=1),
        A.RandomShadow(shadow_roi=(0, 0.3, 1, 1), num_shadows_limit=(1, 2), p=1),
        A.RandomFog(fog_coef_range=(0.03, 0.12), p=1),
        A.RandomSunFlare(flare_roi=(0, 0, 1, 0.3), src_radius=70, num_flare_circles_range=(2, 5), p=1),
        A.Downscale(scale_range=(0.35, 0.7), p=1),
        A.ToGray(p=1),
    ], n=random.randint(2, 4), replace=False, p=1)


def view_pipeline(A, size):
    h, w = size
    geo = A.OneOf([
        A.RandomResizedCrop(size=(h, w), scale=(0.3, 0.9), ratio=(0.75, 1.33)),  # zoom in
        A.Affine(rotate=(-20, 20), shear=(-8, 8), scale=(0.8, 1.2), translate_percent=(-0.1, 0.1),
                 rotate_method="ellipse", border_mode=cv2.BORDER_CONSTANT, p=1),  # rotate / shear
        A.Perspective(scale=(0.03, 0.08), border_mode=cv2.BORDER_CONSTANT, p=1),  # camera tilt
    ], p=1)
    return A.Compose([geo, A.HorizontalFlip(p=0.5), photometric(A)],
                     bbox_params=A.BboxParams(format="yolo", label_fields=["cls"], min_visibility=0.35,
                                              clip=True))


def load_tile(path):
    """A photo for a grid cell: cells are <= 640 px, so large photos are decoded at 1/4 size (fast)."""
    big = "/grapevine/" not in path
    im = cv2.imread(path, cv2.IMREAD_REDUCED_COLOR_4 if big else cv2.IMREAD_COLOR)
    if im is None:
        raise IOError("cannot read " + path)
    return im


def crop_aspect(im, boxes, cls, aspect, rng, min_vis=0.35):
    """Random crop to the given w/h aspect; boxes clipped, dropped if less than min_vis stays inside."""
    h, w = im.shape[:2]
    nw, nh = (round(h * aspect), h) if w / h > aspect else (w, round(w / aspect))
    x0, y0 = rng.randint(0, w - nw), rng.randint(0, h - nh)
    ob, oc = [], []
    for b, c in zip(boxes, cls):
        x1, y1, x2, y2 = (b[0] - b[2] / 2) * w, (b[1] - b[3] / 2) * h, (b[0] + b[2] / 2) * w, (b[1] + b[3] / 2) * h
        cx1, cy1, cx2, cy2 = max(x1, x0), max(y1, y0), min(x2, x0 + nw), min(y2, y0 + nh)
        if cx2 <= cx1 or cy2 <= cy1 or (cx2 - cx1) * (cy2 - cy1) < min_vis * (x2 - x1) * (y2 - y1):
            continue
        ob.append([((cx1 + cx2) / 2 - x0) / nw, ((cy1 + cy2) / 2 - y0) / nh, (cx2 - cx1) / nw, (cy2 - cy1) / nh])
        oc.append(c)
    return im[y0:y0 + nh, x0:x0 + nw], ob, oc


def far_grid(im, boxes, cls, pool, rng):
    """A 2x2 or 3x3 grid: this photo in one cell, other train photos (some grape-free) in the rest.
    Every cell keeps its own labels, so no grape is unlabelled, and bunches come out 2-3x smaller."""
    H, W = im.shape[:2]
    n = rng.choice([2, 2, 3])
    cw, ch = W // n, H // n
    canvas = np.zeros((ch * n, cw * n, 3), np.uint8)
    ob, oc = [], []
    me = rng.randrange(n * n)
    for k in range(n * n):
        if k == me:
            t, tb, tc = im, boxes, cls
        else:
            p = rng.choice(pool)
            t = load_tile(p)
            tb, tc = read_labels(os.path.splitext(p)[0] + ".txt")
        t, tb, tc = crop_aspect(t, tb, tc, cw / ch, rng)
        t = cv2.resize(t, (cw, ch), interpolation=cv2.INTER_AREA)
        r, c = divmod(k, n)
        canvas[r * ch:(r + 1) * ch, c * cw:(c + 1) * cw] = t
        for b, cl in zip(tb, tc):
            ob.append([(c + b[0]) / n, (r + b[1]) / n, b[2] / n, b[3] / n])
            oc.append(cl)
    return canvas, ob, oc


POOL = []  # train photos for grid cells, set in each worker by _init


def _init(pool):
    POOL[:] = pool


def job(args):
    """Write one photo (as shipped) and its augmented copies. Returns (n_images, n_boxes)."""
    item, out_dir, split, k_view, k_far, seed = args
    import albumentations as A
    rng = random.Random(seed)
    random.seed(seed)
    np.random.seed(seed % (2 ** 32))
    img_dir, lbl_dir = os.path.join(out_dir, "images", split), os.path.join(out_dir, "labels", split)
    n_img = n_box = 0
    for src_img in item["files"]:
        im = load(src_img)
        boxes, cls = read_labels(os.path.splitext(src_img)[0] + ".txt")
        stem = item["tag"] + "__" + os.path.splitext(os.path.basename(src_img))[0]
        cv2.imwrite(os.path.join(img_dir, stem + ".jpg"), im, [cv2.IMWRITE_JPEG_QUALITY, 95])
        write_labels(os.path.join(lbl_dir, stem + ".txt"), boxes, cls)
        n_img, n_box = n_img + 1, n_box + len(boxes)
    if split != "train" or (k_view == 0 and k_far == 0):
        return n_img, n_box
    # copies are made from the un-augmented original only
    src_img = item["files"][0]
    im = load(src_img)
    boxes, cls = read_labels(os.path.splitext(src_img)[0] + ".txt")
    stem = item["tag"] + "__" + os.path.splitext(os.path.basename(src_img))[0]
    pipe = view_pipeline(A, im.shape[:2])
    for j in range(k_view):
        for _ in range(5):  # retry if the crop lost every box of a positive photo
            r = pipe(image=im, bboxes=boxes, cls=cls)
            if r["bboxes"] or not boxes:
                break
        ai = r["image"]
        ab, ac = drop_tiny(ai, [list(b) for b in r["bboxes"]], list(r["cls"]))
        name = "%s__aug%d" % (stem, j)
        cv2.imwrite(os.path.join(img_dir, name + ".jpg"), ai, [cv2.IMWRITE_JPEG_QUALITY, 92])
        write_labels(os.path.join(lbl_dir, name + ".txt"), ab, ac)
        n_img, n_box = n_img + 1, n_box + len(ab)
    photo = A.Compose([photometric(A)])
    for j in range(k_far):
        fi, fb, fc = far_grid(im, boxes, cls, POOL, rng)
        fi = photo(image=fi)["image"]
        fi_b, fi_c = drop_tiny(fi, fb, fc)
        name = "%s__far%d" % (stem, j)
        cv2.imwrite(os.path.join(img_dir, name + ".jpg"), fi, [cv2.IMWRITE_JPEG_QUALITY, 92])
        write_labels(os.path.join(lbl_dir, name + ".txt"), fi_b, fi_c)
        n_img, n_box = n_img + 1, n_box + len(fi_b)
    return n_img, n_box


def collect(src):
    """Photos grouped across their shipped copies: [{subset, key, files (original first), tag}]."""
    groups = collections.OrderedDict()
    for sub in SUBSETS:
        d = os.path.join(src, sub)
        for f in sorted(os.listdir(d)):
            if not f.lower().endswith(".jpg"):
                continue
            stem = os.path.splitext(f)[0]
            key = GV_PREFIX.sub("", stem) if sub == "grapevine" else stem
            g = groups.setdefault((sub, key), {"subset": sub, "key": key, "files": [],
                                              "tag": sub.replace("/", "-")})
            path = os.path.join(d, f)
            if sub == "grapevine" and GV_PREFIX.match(stem):
                g["files"].append(path)
            else:
                g["files"].insert(0, path)  # the original first
    out = list(groups.values())
    for g in out:
        g["has_original"] = not (g["subset"] == "grapevine" and GV_PREFIX.match(os.path.basename(g["files"][0])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--val-frac", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--k-field", type=int, default=6, help="view copies per field-view photo (AI4A, wgsid, wGrape)")
    ap.add_argument("--k-grapevine", type=int, default=1, help="view copies per grapevine photo (it ships 10 already)")
    ap.add_argument("--k-neg", type=int, default=2, help="view copies per grape-free photo")
    ap.add_argument("--k-far", type=int, default=2, help="far-view (grid) copies per positive photo")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--limit", type=int, default=0, help="only the first N photos of each subset (a quick preview)")
    a = ap.parse_args()

    groups = collect(a.src)
    rng = random.Random(a.seed)
    by_sub = collections.defaultdict(list)
    for g in groups:
        by_sub[g["subset"]].append(g)
    split = {}
    for sub, gs in by_sub.items():
        gs = sorted(gs, key=lambda g: g["key"])
        rng.shuffle(gs)
        n_val = round(len(gs) * a.val_frac)
        for i, g in enumerate(gs):
            split[(sub, g["key"])] = "val" if i < n_val and g["has_original"] else "train"
    # grid cells: the original of every train photo (grape-free ones included, as real negatives)
    pool = [g["files"][0] for g in groups if split[(g["subset"], g["key"])] == "train" and g["has_original"]]
    for s in ("train", "val"):
        os.makedirs(os.path.join(a.out, "images", s), exist_ok=True)
        os.makedirs(os.path.join(a.out, "labels", s), exist_ok=True)
    jobs = []
    if a.limit:  # a preview: the first N photos of each subset
        seen = collections.Counter()
        sel = [g for g in groups if seen.update([g["subset"]]) or seen[g["subset"]] <= a.limit]
    else:
        sel = groups
    for i, g in enumerate(sel):
        s = split[(g["subset"], g["key"])]
        item = dict(g)
        if s == "val":
            item["files"] = g["files"][:1]  # val: the original only, never a shipped augmented copy
        pos = g["subset"] != NEG
        k_view = a.k_field if g["subset"] in FIELD else a.k_grapevine if g["subset"] == "grapevine" else a.k_neg
        jobs.append((item, a.out, s, k_view, a.k_far if pos else 0, a.seed * 100003 + i))
    stats = collections.Counter()
    with ProcessPoolExecutor(a.workers, initializer=_init, initargs=(pool,)) as ex:
        for (item, _, s, *_), (ni, nb) in zip(jobs, ex.map(job, jobs, chunksize=4)):
            stats["%s_images" % s] += ni
            stats["%s_boxes" % s] += nb
            stats["%s_photos_%s" % (s, item["subset"])] += 1
    yaml = ("path: %s\ntrain: images/train\nval: images/val\nnames:\n  0: grape\n" % os.path.abspath(a.out))
    open(os.path.join(a.out, "data.yaml"), "w").write(yaml)
    json.dump({"%s/%s" % k: v for k, v in split.items()}, open(os.path.join(a.out, "split.json"), "w"), indent=0)
    json.dump(dict(stats, args=vars(a)), open(os.path.join(a.out, "stats.json"), "w"), indent=1)
    print(json.dumps(dict(stats), indent=1))


if __name__ == "__main__":
    sys.exit(main())
