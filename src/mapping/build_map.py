#!/usr/bin/env python3
"""Second mapping stage: rebuild the grape map from the camera frames logged during MAP.

The organizers' estimator keeps one position per tracker id, uses a camera calibration that is ~0.2 m off in the
simulator, and numbers grapes in the order it saw them. Here every logged frame counts:
  1. the frames are straightened onto the plane of each row side and blended into one picture per side,
  2. the number signs are read on that picture (signs.py),
  3. detector boxes from all frames are projected onto the plane; each grape is the group of boxes at one sign,
     so its id is the number a person reads in the field; signs with too few sightings get a second look on the
     blended picture,
  4. boxes far from any sign that many frames agree on are kept with ids from 1001 up,
  5. the robot pose is where the robot stood when the camera was centred on the grape.
Inputs come from the robot only (raw map, frames, transforms). The simulator's ground truth is never read.

    python3 -m mapping.build_map --diag DIAG --raw test_mapping.json --weights W.pt --out mapping.json
    (--detections cache.json reuses or writes the detector boxes)
"""
import argparse
import json
import os
import statistics as st
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mapping import signs as S  # noqa: E402
from mapping.geometry import facing_side, pixel_to_plane, rot, row_planes, yaw_of  # noqa: E402

PPM = 400                       # picture scale, px per m
Z_TOP, Z_BOT = 1.38, 0.78       # m, height range of the picture (signs and bunches)
BLEND = 0.12                    # m, weight falls off with distance from the image centre column
MIN_CONF = 0.25                 # boxes used as votes
MIN_VOTES, MIN_PEAK = 3, 0.35   # a grape needs this many frames and this best confidence
FREE_VOTES, FREE_PEAK = 8, 0.7  # stricter for a grape without a sign
STANDOFF = 0.88                 # m from base to vines: the middle of the lane, arm in reach, whole sign in the photo
GRAPE_BAND = (1.18, 0.86)       # m, height range of the bunch pictures below the signs
HALF_GAP = 0.1125               # m, half the usual spacing
MIN_SIGNS = 5                   # a side with at least this many signs counts as signed
FIRST_FREE_ID = 1001
BASE = "robot_frasky/EE_3"


def load_frames(diag, cam):
    out = []
    for line in open(os.path.join(diag, "frames.jsonl")):
        f = json.loads(line)
        t = f["tf"]
        if cam in t and BASE in t and cam + "@latest" not in t:
            out.append({"file": f["file"], "cam": t[cam], "base": t[BASE]})
    return out


def keep_front(frames):
    """Drops frames that see a row side from behind (possible past the row ends): each side keeps the viewing
    direction from which most of its length was seen."""
    for y in {f["side"] for f in frames} - {None}:
        seen = {1: set(), -1: set()}
        for f in frames:
            if f["side"] == y:
                seen[1 if y > f["cam"][1] else -1].add(round(f["cam"][0] / 0.2))
        front = max(seen, key=lambda d: len(seen[d]))
        for f in frames:
            if f["side"] == y and (1 if y > f["cam"][1] else -1) != front:
                f["side"] = None


def mosaics(diag, frames, K, sides, x_range):
    x0, x1 = x_range
    W, H = int((x1 - x0) * PPM), int((Z_TOP - Z_BOT) * PPM)
    acc = {y: np.zeros((H, W, 3), np.float32) for y in sides}
    wt = {y: np.zeros((H, W), np.float32) for y in sides}
    for f in frames:
        y = f["side"]
        if y is None:
            continue
        img = cv2.imread(os.path.join(diag, "frames", f["file"]))
        if img is None:
            continue
        c, R = np.array(f["cam"][:3]), rot(f["cam"][3:])
        xa, xb = max(0, int((c[0] - .45 - x0) * PPM)), min(W, int((c[0] + .45 - x0) * PPM))
        if xb - xa < 10:
            continue
        # picture px -> plane point -> image px
        A = np.array([[1 / PPM, 0, x0 + xa / PPM], [0, 0, y], [0, -1 / PPM, Z_TOP], [0, 0, 1.0]])
        M = np.array(K) @ np.c_[R.T, -R.T @ c] @ A
        fl = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        warped = cv2.warpPerspective(img, M, (xb - xa, H), flags=fl)
        mask = cv2.warpPerspective(np.ones(img.shape[:2], np.float32), M, (xb - xa, H), flags=fl)
        dx = np.arange(xa, xb) / PPM + x0 - c[0]
        g = np.where(mask > 0.99, np.exp(-(dx / BLEND) ** 2) + 1e-6, 0).astype(np.float32)
        acc[y][:, xa:xb] += warped * g[..., None]
        wt[y][:, xa:xb] += g
    out = {}
    for y in sides:
        fw = [rot(f["cam"][3:])[0, 0] for f in frames if f["side"] == y]
        flip = bool(fw) and np.median(fw) < 0  # image right is -x on this side: mirror so numbers read normally
        im = (acc[y] / np.maximum(wt[y], 1e-9)[..., None]).clip(0, 255).astype(np.uint8)
        ok = wt[y] > 1e-4
        out[y] = (im[:, ::-1].copy() if flip else im, ok[:, ::-1].copy() if flip else ok, flip)
    return out


def detect(diag, frames, weights, imgsz=1280, batch=32):
    from ultralytics import YOLO
    model, out = YOLO(weights), {}
    files = [f["file"] for f in frames if f["side"] is not None]
    for i in range(0, len(files), batch):
        fs = files[i:i + batch]
        for f, r in zip(fs, model.predict([os.path.join(diag, "frames", x) for x in fs], conf=0.1, iou=0.6,
                                          imgsz=imgsz, verbose=False)):
            out[f] = [b + [c] for b, c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())]
    return out


def votes_for(frames, boxes, K, size):
    """side -> [(x, z, conf, frame index)] of boxes fully inside the image, projected on the row plane."""
    w, h = size
    out = {}
    for i, f in enumerate(frames):
        if f["side"] is None:
            continue
        for x1, y1, x2, y2, c in boxes.get(f["file"], []):
            if c < MIN_CONF or x1 < 3 or y1 < 3 or x2 > w - 3 or y2 > h - 3:
                continue
            p = pixel_to_plane(f["cam"], K, (x1 + x2) / 2, (y1 + y2) / 2, f["side"])
            if p and Z_BOT < p[1] < Z_TOP and abs(p[0] - f["cam"][0]) < 0.7:
                out.setdefault(f["side"], []).append((p[0], p[1], c, i))
    return out


def assign(votes, sign_x):
    """Votes per sign (nearest sign within half a spacing), and the votes near no sign."""
    groups, free = {k: [] for k in range(len(sign_x))}, []
    for v in votes:
        k = min(range(len(sign_x)), key=lambda i: abs(sign_x[i] - v[0])) if sign_x else None
        if k is not None and abs(sign_x[k] - v[0]) <= HALF_GAP:
            groups[k].append(v)
        else:
            free.append(v)
    return groups, free


def cluster(votes, gap=0.05):
    out = []
    for v in sorted(votes):
        if out and v[0] - out[-1][-1][0] < gap:
            out[-1].append(v)
        else:
            out.append([v])
    return out


def enough(vs, n, peak):
    return len({v[3] for v in vs}) >= n and max(v[2] for v in vs) >= peak


def second_look(im, px, model):
    """The detector on the straightened picture at a sign that too few frames showed a grape under (the robot drove
    past quickly). px: the sign's position in the picture. Returns (px, z, confidence) of the bunch there, or None."""
    half, zoom = int(0.35 * PPM), 3
    a, b = max(0, int(px) - half), min(im.shape[1], int(px) + half)
    crop = cv2.resize(im[:, a:b], None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    r = model.predict(crop, conf=MIN_PEAK, iou=0.6, imgsz=864, verbose=False)[0]
    best = None
    for (x1, y1, x2, y2), c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
        u, z = a + (x1 + x2) / 2 / zoom, Z_TOP - (y1 + y2) / 2 / zoom / PPM
        if abs(u - px) <= HALF_GAP * PPM and Z_BOT < z < Z_TOP and (best is None or c > best[2]):
            best = (u, z, c)
    return best


def robot_pose(x, side, frames):
    """Where to park for the grape at x: camera centred on it, squared up to the row, STANDOFF from the vines, on the
    side of the row the robot saw it from."""
    ref = [f for f in frames if f["side"] == side]
    along = float(np.median([f["cam"][0] - f["base"][0] for f in ref]))
    front = float(np.median([f["base"][1] for f in ref])) > side
    head = 0.0 if np.median([np.cos(yaw_of(f["base"][3:])) for f in ref]) > 0 else np.pi
    return {"position": {"x": x - along, "y": side + (STANDOFF if front else -STANDOFF), "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": float(np.sin(head / 2)), "w": float(np.cos(head / 2))}}


def rest_grasp(raw):
    gp = [e["grasping_pose"] for e in raw if any(e["grasping_pose"]["position"].values())]
    if not gp:
        z = {"x": 0.0, "y": 0.0, "z": 0.0}
        return {"position": dict(z), "orientation": dict(z, w=1.0)}
    return {k: {c: st.median(g[k][c] for g in gp) for c in gp[0][k]} for k in ("position", "orientation")}


def grape_picture(im, px):
    """The grape's panel cut out of a straightened row picture, enlarged for the vision model."""
    w = int(0.225 * PPM)
    a = max(0, int(px - w / 2))
    y0, y1 = [int((Z_TOP - z) * PPM) for z in GRAPE_BAND]
    return cv2.resize(im[y0:y1, a:a + w], None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)


def build(diag, raw, boxes=None, weights=None, pictures=None):
    info = json.load(open(os.path.join(diag, "camera_info.json")))
    K, size = np.array(info["K"]).reshape(3, 3).tolist(), (info["width"], info["height"])
    sides = row_planes(raw)
    frames = load_frames(diag, info["frame_id"])
    for f in frames:
        f["side"] = facing_side(f["cam"], sides)
    keep_front(frames)
    looker = None
    if weights:
        from ultralytics import YOLO
        looker = YOLO(weights)
    if boxes is None:
        boxes = detect(diag, frames, weights)
    xs = [f["cam"][0] for f in frames if f["side"] is not None]
    x_range = (min(xs) - 0.5, max(xs) + 0.5)
    pics = mosaics(diag, frames, K, sides, x_range)
    votes, reader, grasp = votes_for(frames, boxes, K, size), S.Reader(PPM), rest_grasp(raw)
    entries, report, free_id = [], [], FIRST_FREE_ID
    for i, y in enumerate(sides):
        im, ok, flip = pics[y]
        signs = S.read_row(im, ok, PPM, reader)
        for s in signs:
            px = im.shape[1] - s["px"] if flip else s["px"]
            s["x"] = x_range[0] + px / PPM
        if pictures:
            cv2.imwrite(os.path.join(pictures, "side_%d.png" % i), im)
        groups, free = assign(votes.get(y, []), [s["x"] for s in signs])
        found, again = [], []
        for k, s in enumerate(signs):
            if groups[k] and enough(groups[k], MIN_VOTES, MIN_PEAK):
                found.append((s["number"], groups[k]))
            elif looker is not None:
                hit = second_look(im, s["px"], looker)
                if hit:
                    u = im.shape[1] - hit[0] if flip else hit[0]
                    found.append((s["number"], groups[k] + [(x_range[0] + u / PPM, hit[1], hit[2], -1)]))
                    again.append(s["number"])
        n_signed = len(found)
        if len(signs) >= MIN_SIGNS:  # a signed row ends at its last signs; beyond them we see the rows behind
            lo, hi = min(s["x"] for s in signs), max(s["x"] for s in signs)
            free = [v for v in free if lo < v[0] < hi]
        for c in cluster(free):
            if enough(c, FREE_VOTES, FREE_PEAK):
                found.append((None, c))
        used = {e["id"] for e in entries}
        for number, vs in found:
            if number is None or number in used:
                number, free_id = free_id, free_id + 1
            used.add(number)
            if pictures:
                m = (float(np.median([v[0] for v in vs])) - x_range[0]) * PPM
                cv2.imwrite(os.path.join(pictures, "grape_%d.jpg" % number),
                            grape_picture(im, im.shape[1] - m if flip else m), [cv2.IMWRITE_JPEG_QUALITY, 92])
            strong = sorted(vs, key=lambda v: -v[2])[:max(5, len(vs) // 2)]
            x, z = float(np.median([v[0] for v in strong])), float(np.median([v[1] for v in strong]))
            entries.append({"id": number, "confidence": round(max(v[2] for v in vs), 4),
                            "grape_pose": {"position": {"x": x, "y": y, "z": z},
                                           "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}},
                            "robot_pose": robot_pose(x, y, frames), "grasping_pose": grasp})
        report.append({"side_y": round(y, 3), "frames": sum(f["side"] == y for f in frames), "signs": len(signs),
                       "read_ok": sum(s["read"] == s["number"] for s in signs), "grapes_with_sign": n_signed, "second_look": again,
                       "grapes_without_sign": len(found) - n_signed,
                       "signs_without_grape": sorted({s["number"] for s in signs} - {n for n, _ in found})})
    entries.sort(key=lambda e: e["id"])
    return entries, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diag", required=True)
    ap.add_argument("--raw", required=True, help="the MAP routine's test_mapping.json")
    ap.add_argument("--weights")
    ap.add_argument("--detections", help="JSON cache of detector boxes per frame")
    ap.add_argument("--pictures", help="folder for the straightened row pictures")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    boxes = json.load(open(a.detections)) if a.detections and os.path.exists(a.detections) else None
    if boxes is None and not a.weights:
        ap.error("need --weights or an existing --detections file")
    if a.pictures:
        os.makedirs(a.pictures, exist_ok=True)
    entries, report = build(a.diag, json.load(open(a.raw)), boxes, a.weights, a.pictures)
    with open(a.out, "w") as f:
        json.dump(entries, f, indent=2)
        f.write("\n")
    json.dump(report, open(a.out + ".report.json", "w"), indent=1)
    for r in report:
        print(r)
    print("%d grapes -> %s" % (len(entries), a.out))


if __name__ == "__main__":
    main()
