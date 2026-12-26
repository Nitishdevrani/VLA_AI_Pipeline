#!/usr/bin/env python3
"""Where did each SPRAY point? Nozzle and camera axes vs the simulator ground truth (evaluation only).

Inputs: the executor's execution.jsonl (steps carry t_start / wall_s), a tf_logger.py log in
robot_frasky/world, the plan key from make_spray_plan.py (map id -> sim grape) and the ground truth.
For each SPRAY: the spraying phase is every TF sample where the nozzle frame (frasky_panda_NE) is within
SPRAY_RANGE of the row plane along its x-axis (the arm in, sweeping up and down). Cast the nozzle x-axis
(and the camera axes: optical frame z, C_1 z) onto the vertical plane of the target grape's row side (TF fixed frame robot_frasky/world = SLAM map frame), and report the offset from the target grape:
along the row (median over the phase, signed, + = ahead of the robot) and vertical, plus the nearest
grape to the median hit point.

    python3 src/eval/spray_check.py --exec execution.jsonl --tf tf.jsonl --key plan_key.json --out check.json
"""
import argparse
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
GT = os.path.join(HERE, "..", "..", "docs", "source", "simulator", "grapes_ground_truth.json")
SPACING = 0.225
SPRAY_RANGE = 0.35  # m from nozzle to the row plane along its axis: the arm is in, spraying


def med(v):
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def rot(q):
    x, y, z, w = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def axis(pose, k):
    R = rot(pose[3:7])
    return [R[0][k], R[1][k], R[2][k]]


def hit(pose, k, plane_y):
    """Point where the frame's k-axis ray meets the plane y = plane_y (world), or None."""
    p, d = pose[:3], axis(pose, k)
    if abs(d[1]) < 1e-6:
        return None
    t = (plane_y - p[1]) / d[1]
    if t <= 0:
        return None
    return [p[i] + t * d[i] for i in range(3)], t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exec", required=True)
    ap.add_argument("--tf", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--gt", default=GT)
    ap.add_argument("--gt-frame", default="map", choices=["map", "world"],
                    help="ground-truth coordinates matching the TF log's fixed frame (robot_frasky/world in TF "
                         "is the SLAM map frame, i.e. the ground truth's 'map' field)")
    ap.add_argument("--closest", help="pose_logger.py log of /robot_frasky/frasky_detection/closest_grape_pose "
                                      "(camera-frame point the SPRAY routine aims at)")
    ap.add_argument("--spray-range", type=float, default=SPRAY_RANGE,
                    help="max nozzle-to-row distance along its axis that counts as spraying (m)")
    ap.add_argument("--action", default="SPRAY", choices=["SPRAY", "APPROACH"],
                    help="APPROACH (monitoring): where the camera points while the photo is captured "
                         "(the capture step after APPROACH) instead of the spraying phase")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    F = a.gt_frame
    closest = [json.loads(l) for l in open(a.closest) if l.strip()] if a.closest else []
    gt = {g["id"]: g for g in json.load(open(a.gt))}
    key = {k["id"]: k for k in json.load(open(a.key))}
    tf = [json.loads(l) for l in open(a.tf) if l.strip()]
    recs = [json.loads(l) for l in open(a.exec) if l.strip()]
    rows, cur, nav = [], None, {}
    for r in recs:
        if r.get("op") == "goal":
            cur = r["grape_id"]
        if r.get("op") == "routine" and r.get("name") == "NAV" and cur is not None:
            nav[cur] = r
        if a.action == "SPRAY":
            if not (r.get("op") == "routine" and r.get("name") == "SPRAY" and cur is not None):
                continue
        elif not (r.get("op") == "capture" and r.get("action") == a.action and cur is not None):
            continue
        t0, t1 = r["t_start"], r["t_start"] + r["wall_s"]
        win = [s for s in tf if t0 <= s["t"] <= t1 and "frasky_panda_NE" in s["f"]]
        if a.action != "SPRAY" and not win:  # capture is short: take the samples around it
            win = sorted((s for s in tf if "frasky_panda_NE" in s["f"]), key=lambda s: abs(s["t"] - t0))[:3]
        out = {"id": cur, "spray_ok": r["ok"], "samples": len(win)}
        k = key.get(cur)
        if k:
            out.update(sim_grape=k["sim_grape"], row_end=k["row_end"], filled_pose=k["filled_pose"])
        n = nav.get(cur, {})
        out["nav_align"] = n.get("align")
        if not win or not k:
            rows.append(out)
            continue
        g = gt[k["sim_grape"]][F]
        side = [t[F] for t in gt.values() if (t["id"] - 1) // 45 == (k["sim_grape"] - 1) // 45]
        plane_y = sum(p[1] for p in side) / len(side)
        start = win[0]["f"]["frasky_panda_NE"][:3]
        # spraying phase: nozzle within SPRAY_RANGE of the row plane along its own axis
        phase = [s for s in win if (hit(s["f"]["frasky_panda_NE"], 0, plane_y) or (None, 9e9))[1] <= a.spray_range]
        if a.action != "SPRAY":
            phase = win  # the photo: every sample while the capture runs
        out["spray_phase_samples"] = len(phase)
        out["nozzle_excursion_m"] = round(max(math.dist(s["f"]["frasky_panda_NE"][:3], start) for s in win), 3)
        if not phase:
            rows.append(out)
            continue
        base = phase[0]["f"].get("base_link")
        fwd = axis(base, 0) if base else [1, 0, 0]
        out["t_spray"] = [phase[0]["t"], phase[-1]["t"]]
        for name, frame, ax in (("nozzle", "frasky_panda_NE", 0), ("camera", "frasky_realsense_optical_frame", 2),
                                ("C_1", "robot_frasky/C_1", 2)):
            pts = [h[0] for h in (hit(s["f"][frame], ax, plane_y) for s in phase if frame in s["f"]) if h]
            if not pts:
                continue
            p = [med([q[i] for q in pts]) for i in range(3)]
            al = [(q[0] - g[0]) * fwd[0] + (q[1] - g[1]) * fwd[1] for q in pts]
            near = min(gt.values(), key=lambda t: math.dist(p, t[F]) if t[F] in side else 1e9)
            out[name] = {"along_m": round(med(al), 3), "along_range_m": [round(min(al), 3), round(max(al), 3)],
                         "vert_m": round(p[2] - g[2], 3), "dist_m": round(math.dist(p, g), 3),
                         "nearest_grape": near["id"], "hits_target": near["id"] == k["sim_grape"]}
        # the detector's target (camera-frame point) placed with the real camera and with C_1
        det = [c for c in closest if t0 <= c["t"] <= t0 + 5.0]  # the aim is taken as the arm starts
        if det:
            c = det[-1]
            s = min(win, key=lambda x: abs(x["t"] - c["t"]))
            for name, frame in (("picked_real_camera", "frasky_realsense_optical_frame"), ("picked_as_C_1", "robot_frasky/C_1")):
                pose = s["f"].get(frame)
                if not pose:
                    continue
                R = rot(pose[3:7])
                q = [pose[i] + sum(R[i][j] * c["p"][j] for j in range(3)) for i in range(3)]
                near = min(gt.values(), key=lambda t: math.dist(q, t[F]) if t[F] in side else 1e9)
                out[name] = {"grape": near["id"], "dist_m": round(math.dist(q, near[F]), 3),
                             "along_vs_target_m": round((q[0] - g[0]) * fwd[0] + (q[1] - g[1]) * fwd[1], 3)}
        rows.append(out)
    json.dump(rows, open(a.out, "w"), indent=1)
    print("%5s %5s %4s %6s | %-24s | %-24s | %s" % ("id", "sim", "ok", "park", "nozzle along/vert -> grape",
                                                    "camera along/vert -> grape", "C_1"))
    for o in rows:
        al = (o.get("nav_align") or {}).get("after")
        cell = lambda n: ("%+.3f/%+.3f -> %d%s" % (o[n]["along_m"], o[n]["vert_m"], o[n]["nearest_grape"],
                                                   "" if o[n]["hits_target"] else " MISS")) if n in o else "-"
        print("%5s %5s %4s %6s | %-24s | %-24s | %s" % (o["id"], o.get("sim_grape"), o["spray_ok"],
                                                       "%+.3f" % al[0] if al else "-", cell("nozzle"),
                                                       cell("camera"), cell("C_1")))
        if "picked_real_camera" in o:
            print("      detector picked grape %d (real camera); the arm took it to be at grape %s (C_1, %+.3f m)"
                  % (o["picked_real_camera"]["grape"], o.get("picked_as_C_1", {}).get("grape"),
                     o.get("picked_as_C_1", {}).get("along_vs_target_m", float("nan"))))
    if a.action != "SPRAY":
        cam = [o for o in rows if "camera" in o]
        print("camera centred on the target in %d/%d photos (nearest grape to the optical axis)"
              % (sum(o["camera"]["hits_target"] for o in cam), len(cam)))
        return
    hits = [o for o in rows if "nozzle" in o]
    if hits:
        al = [o["nozzle"]["along_m"] for o in hits]
        print("nozzle on target %d/%d, along-row offset mean %+.3f m (min %+.3f, max %+.3f), |dist| max %.3f m"
              % (sum(o["nozzle"]["hits_target"] for o in hits), len(hits), sum(al) / len(al), min(al), max(al),
                 max(o["nozzle"]["dist_m"] for o in hits)))


if __name__ == "__main__":
    main()
