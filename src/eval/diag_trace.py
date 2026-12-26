"""Trace every simulator grape through the mapping pipeline: in view -> boxed by YOLO -> saved in the map.

Evaluation only: uses the simulator ground truth, never writes it into a map.

  python3 diag_trace.py --diag DIAG_DIR --map test_mapping.json \
      --gt docs/source/simulator/grapes_ground_truth.json --out OUT [--check-frames 6]

DIAG_DIR comes from src/frasky_mission/diag_logger.py. For each TrackingData message the camera pose is
used to project each ground-truth grape into the image. A grape is "boxed" when a tracker box contains its
projection. Its stage is the furthest it got:
  never_in_view, in_view_not_boxed, boxed_not_saved, saved
Writes OUT/trace.json (per grape) and OUT/summary.json (per row side), and with --check-frames draws the
projections on a few saved frames (OUT/check_*.jpg) to verify the camera model.
"""
import argparse, json, math, os
from collections import defaultdict


def quat_rot(q, v):
    x, y, z, w = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx))


def quat_inv(q):
    return (-q[0], -q[1], -q[2], q[3])


# Fixed rotation from the camera frame (C_1) to an optical frame (z forward, x right, y down) if C_1 is
# not optical already. Options: "optical" (C_1 is optical), "xfwd" (C_1 is x forward, y left, z up).
def to_optical(p, conv):
    if conv == "optical":
        return p
    if conv == "xfwd":  # x fwd, y left, z up  ->  optical (right, down, fwd)
        return (-p[1], -p[2], p[0])
    raise ValueError(conv)


def project(pose, K, pt, conv):
    t, q = pose[:3], pose[3:]
    rel = (pt[0] - t[0], pt[1] - t[1], pt[2] - t[2])
    pc = to_optical(quat_rot(quat_inv(q), rel), conv)
    if pc[2] <= 0.05:
        return None
    return (K[0] * pc[0] / pc[2] + K[2], K[4] * pc[1] / pc[2] + K[5], pc[2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diag", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cam-frame", default="")
    ap.add_argument("--conv", default="auto", choices=["auto", "optical", "xfwd"])
    ap.add_argument("--margin", type=float, default=8, help="px tolerance when testing box containment")
    ap.add_argument("--check-frames", type=int, default=0)
    ap.add_argument("--max-depth", type=float, default=3.0, help="ignore grapes farther than this (m)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    info = json.load(open(os.path.join(a.diag, "camera_info.json")))
    K, W, H = info["K"], info["width"], info["height"]
    tracks = [json.loads(l) for l in open(os.path.join(a.diag, "tracks.jsonl"))]
    gt = {g["id"]: g["map"] for g in json.load(open(a.gt))}
    side = lambda i: (i - 1) // 45
    mp = json.load(open(a.map))
    map_ids = {e["id"] for e in mp}

    # which camera frame and convention: an optical frame from camera_info if TF has it, else C_1
    cam = a.cam_frame
    if not cam:
        cam = info["frame_id"] if any(info["frame_id"] in t["tf"] for t in tracks[:50]) else "robot_frasky/C_1"
    conv = a.conv if a.conv != "auto" else ("optical" if "optical" in cam else "optical")

    # each row side faces one corridor: only grapes on a side facing the camera can be seen
    rows = {}  # side -> outward normal sign (+1: faces +y)
    sides_sorted = sorted({side(i) for i in gt})
    mean_y = {k: sum(gt[i][1] for i in gt if side(i) == k) / 45 for k in sides_sorted}
    for k in sides_sorted:
        pair = k ^ 1  # sides 0/1, 2/3, 4/5 are the two faces of one row
        rows[k] = 1 if mean_y[k] > mean_y[pair] else -1

    per = {i: {"frames_in_view": 0, "min_depth": None, "boxed": 0, "track_ids": defaultdict(int),
               "max_conf": 0.0} for i in gt}
    used = 0
    for tr in tracks:
        pose = tr["tf"].get(cam)
        if not pose:
            continue
        used += 1
        vis = {}
        for i, p in gt.items():
            if (pose[1] - mean_y[side(i)]) * rows[side(i)] <= 0:  # back face of the row
                continue
            pr = project(pose, K, p, conv)
            if pr is None or not (0 <= pr[0] < W and 0 <= pr[1] < H) or pr[2] > a.max_depth:
                continue
            vis[i] = pr
            g = per[i]
            g["frames_in_view"] += 1
            g["min_depth"] = pr[2] if g["min_depth"] is None else min(g["min_depth"], pr[2])
        # each box goes to the nearest visible grape whose projection is inside it horizontally
        # (vertically the ground-truth point sits near the panel top, so allow one box height above)
        for tid, x1, y1, x2, y2, conf in tr["boxes"]:
            m, h = a.margin, y2 - y1
            cand = [(pr[2], i) for i, pr in vis.items()
                    if x1 - m <= pr[0] <= x2 + m and y1 - h - m <= pr[1] <= y2 + m]
            if not cand:
                continue
            i = min(cand)[1]
            g = per[i]
            g["boxed"] += 1
            g["track_ids"][tid] += 1
            g["max_conf"] = max(g["max_conf"], conf)

    # saved: a map entry within half a grape spacing of the grape
    def near_entry(p):
        best = None
        for e in mp:
            gp = e["grape_pose"]["position"]
            d = math.hypot(gp["x"] - p[0], gp["y"] - p[1])
            if best is None or d < best[0]:
                best = (d, e["id"])
        return best

    out, summ = {}, defaultdict(lambda: defaultdict(int))
    for i, g in per.items():
        d, eid = near_entry(gt[i])
        saved = d < 0.1125
        tids = dict(sorted(g["track_ids"].items(), key=lambda kv: -kv[1]))
        stage = ("saved" if saved else "boxed_not_saved" if g["boxed"] else
                 "in_view_not_boxed" if g["frames_in_view"] else "never_in_view")
        out[i] = {"stage": stage, "frames_in_view": g["frames_in_view"],
                  "min_depth_m": round(g["min_depth"], 2) if g["min_depth"] else None,
                  "boxed_frames": g["boxed"], "max_conf": g["max_conf"], "track_ids": tids,
                  "track_in_map": [t for t in tids if t in map_ids], "nearest_entry": [eid, round(d, 3)]}
        s = "%d-%d" % (side(i) * 45 + 1, side(i) * 45 + 45)
        summ[s][stage] += 1
        if g["min_depth"]:
            summ[s]["_depths"] += 0
    # median closest depth per side, and boxed fraction of in-view frames
    for s in summ:
        lo = int(s.split("-")[0])
        ids = range(lo, lo + 45)
        ds = sorted(out[i]["min_depth_m"] for i in ids if out[i]["min_depth_m"])
        summ[s]["median_min_depth_m"] = ds[len(ds) // 2] if ds else None
        fv = sum(out[i]["frames_in_view"] for i in ids)
        summ[s]["boxed_share_of_in_view_frames"] = round(sum(out[i]["boxed_frames"] for i in ids) / fv, 3) if fv else None
        summ[s].pop("_depths", None)
    json.dump(out, open(os.path.join(a.out, "trace.json"), "w"), indent=1)
    json.dump({"camera_frame": cam, "conv": conv, "tracks_used": used, "tracks_total": len(tracks),
               "sides": summ}, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    print(json.dumps({"camera_frame": cam, "tracks_used": used, "sides": summ}, indent=1))

    if a.check_frames:
        import cv2
        fr = [json.loads(l) for l in open(os.path.join(a.diag, "frames.jsonl"))]
        step = max(1, len(fr) // a.check_frames)
        for k, f in enumerate(fr[::step][: a.check_frames]):
            pose = f["tf"].get(cam)
            img = cv2.imread(os.path.join(a.diag, "frames", f["file"]))
            for tr in tracks:  # draw the tracker boxes of the nearest message
                if tr["t"] >= f["t"]:
                    for tid, x1, y1, x2, y2, conf in tr["boxes"]:
                        cv2.rectangle(img, (x1, y1), (x2, y2), (255, 160, 0), 2)
                        cv2.putText(img, "t%d" % tid, (x1 + 2, y2 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 160, 0), 1)
                    break
            if pose is None or img is None:
                continue
            for i, p in gt.items():
                if (pose[1] - mean_y[side(i)]) * rows[side(i)] <= 0:
                    continue
                pr = project(pose, K, p, conv)
                if pr and 0 <= pr[0] < W and 0 <= pr[1] < H and pr[2] <= a.max_depth:
                    c = (int(pr[0]), int(pr[1]))
                    cv2.circle(img, c, 6, (255, 0, 255), 2)
                    cv2.putText(img, str(i), (c[0] + 7, c[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 1)
            cv2.imwrite(os.path.join(a.out, "check_%d.jpg" % k), img)


if __name__ == "__main__":
    main()
