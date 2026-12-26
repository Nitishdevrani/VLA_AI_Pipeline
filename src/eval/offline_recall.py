"""Offline per-grape recall of a YOLO model on frames logged by diag_logger.py (evaluation only, uses
the simulator ground truth to know which grape a box covers).

For every logged frame, runs the model at a low confidence, projects the visible ground-truth grapes with
the real camera frame (frasky_realsense_optical_frame) and gives each box to the nearest grape inside it.
Reports, per grape, the best confidence it ever got, so one can see which threshold would recover it.
Also, per threshold: in how many of its in-view frames each grape got a box (a detector that flickers
loses tracks), and boxes that cover no visible grape (false positives; a box over a grape hidden behind
the row or beyond --max-depth also counts, so this is an upper bound).

  python3 offline_recall.py --diag DIAG --gt grapes_ground_truth.json --weights W.pt --out OUT.json [--conf 0.05]
"""
import argparse, json, os, sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from diag_trace import project  # noqa: E402

CAM = "frasky_realsense_optical_frame"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diag", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--conf", type=float, default=0.05)
    ap.add_argument("--max-depth", type=float, default=3.0)
    ap.add_argument("--imgsz", type=int, default=640)
    a = ap.parse_args()
    from ultralytics import YOLO

    info = json.load(open(os.path.join(a.diag, "camera_info.json")))
    K, W, H = info["K"], info["width"], info["height"]
    gt = {g["id"]: g["map"] for g in json.load(open(a.gt))}
    side = lambda i: (i - 1) // 45
    mean_y = {k: sum(gt[i][1] for i in gt if side(i) == k) / 45 for k in range(6)}
    normal = {k: (1 if mean_y[k] > mean_y[k ^ 1] else -1) for k in range(6)}
    frames = [json.loads(l) for l in open(os.path.join(a.diag, "frames.jsonl"))]
    model = YOLO(a.weights)
    best = defaultdict(float)
    in_view = defaultdict(int)
    THS = (0.1, 0.25, 0.4, 0.5, 0.7)
    hit_frames = {th: defaultdict(int) for th in THS}
    fp = {th: 0 for th in THS}
    n_pred = 0
    for n, f in enumerate(frames):
        pose = f["tf"].get(CAM)
        if not pose:
            continue
        vis = {}
        for i, p in gt.items():
            if (pose[1] - mean_y[side(i)]) * normal[side(i)] <= 0:
                continue
            pr = project(pose, K, p, "optical")
            if pr and 0 <= pr[0] < W and 0 <= pr[1] < H and pr[2] <= a.max_depth:
                vis[i] = pr
                in_view[i] += 1
        if not vis:
            continue
        r = model.predict(os.path.join(a.diag, "frames", f["file"]), conf=a.conf, imgsz=a.imgsz, verbose=False)[0]
        n_pred += 1
        got = defaultdict(float)
        for (x1, y1, x2, y2), c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
            h = y2 - y1
            cand = [(pr[2], i) for i, pr in vis.items() if x1 - 8 <= pr[0] <= x2 + 8 and y1 - h - 8 <= pr[1] <= y2 + 8]
            if cand:
                i = min(cand)[1]
                best[i] = max(best[i], c)
                got[i] = max(got[i], c)
            else:
                for th in THS:
                    fp[th] += c >= th
        for i, c in got.items():
            for th in THS:
                hit_frames[th][i] += c >= th
        if n % 300 == 0:
            print("frame %d/%d" % (n, len(frames)), flush=True)
    out = {i: {"in_view_frames": in_view[i], "best_conf": round(best[i], 3),
               "boxed_frames": {str(th): hit_frames[th][i] for th in THS}} for i in gt}
    summ = {}
    for th in (0.05,) + THS:
        rec = sum(v["best_conf"] >= th for v in out.values())
        row = {"grapes_boxed": rec}
        if th in THS:
            seen = [hit_frames[th][i] / in_view[i] for i in gt if in_view[i]]
            row.update(mean_frac_frames_boxed=round(sum(seen) / len(seen), 3), fp_boxes=fp[th],
                       fp_per_frame=round(fp[th] / max(1, n_pred), 3))
        summ[str(th)] = row
        print("conf >= %.2f: grapes boxed in some frame %d / %d%s" % (th, rec, len(out), "" if th not in THS else
              ", mean share of in-view frames boxed %.3f, unmatched boxes %d (%.3f / frame)"
              % (row["mean_frac_frames_boxed"], fp[th], row["fp_per_frame"])))
    json.dump({"weights": a.weights, "conf": a.conf, "imgsz": a.imgsz, "frames_predicted": n_pred,
               "summary": summ, "grapes": out}, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
