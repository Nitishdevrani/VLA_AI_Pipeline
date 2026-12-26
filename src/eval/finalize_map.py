#!/usr/bin/env python3
"""Turn a raw MAP output (crop_map_db/test_mapping.json) into the submission mapping JSON.

- Duplicates merged first (no ground truth): entries whose grape_pose lie within --merge-m (default 0.10 m,
  under half the 0.225 m grape spacing) of each other, chained, count as one grape. The kept entry is the
  one with a valid robot_pose, then the highest confidence; the others are dropped. --merge-m 0 turns it off.
- Entries whose robot_pose / grasping_pose the organizers' estimator left all zeros get them filled
  from the run's own geometry (no ground truth): for each row side (entries grouped by grape y), the
  median standoff, heading and along-row offset of the valid entries give the base pose; the
  grasping_pose is the arm's rest pose at detection time, the same in every valid entry, so its
  median is used.
- Written with indentation (organizers' request to another team), same keys and order as the input.
- A side file <out>.fill_log.json lists which entries were filled.

    python3 src/eval/finalize_map.py raw_test_mapping.json submission/mapping.json
"""
import argparse
import copy
import json
import math
import statistics as st


def zero(d):
    return all(abs(v) < 1e-9 for v in d.values())


def yaw_of(q):
    return 2 * math.atan2(q["z"], q["w"])


def side_key(y, sides):
    return min(sides, key=lambda s: abs(s - y)) if sides else None


def merge(m, radius):
    """Group entries whose grape positions chain within radius; keep one per group, in input order."""
    if radius <= 0:
        return m, []
    pos = [e["grape_pose"]["position"] for e in m]
    ok = [not zero(p) for p in pos]
    parent = list(range(len(m)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(m)):
        for j in range(i + 1, len(m)):
            if ok[i] and ok[j] and math.dist([pos[i][k] for k in "xyz"], [pos[j][k] for k in "xyz"]) < radius:
                parent[root(j)] = root(i)
    groups = {}
    for i in range(len(m)):
        groups.setdefault(root(i), []).append(i)
    keep, merged = set(), []
    for g in groups.values():
        best = max(g, key=lambda i: (not zero(m[i]["robot_pose"]["position"]), m[i].get("confidence", 0.0)))
        keep.add(best)
        if len(g) > 1:
            d = max(math.dist([pos[i][k] for k in "xyz"], [pos[best][k] for k in "xyz"]) for i in g)
            merged.append({"kept": m[best]["id"], "dropped": [m[i]["id"] for i in g if i != best],
                           "max_dist_m": round(d, 3)})
    return [e for i, e in enumerate(m) if i in keep], merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("out")
    ap.add_argument("--merge-m", type=float, default=0.10, help="merge entries closer than this (m); 0 = off")
    a = ap.parse_args()
    m, merged = merge(json.load(open(a.raw)), a.merge_m)

    valid = [e for e in m if not zero(e["robot_pose"]["position"]) and not zero(e["grape_pose"]["position"])]
    # row sides: cluster valid grape y values at 0.3 m
    ys = sorted(e["grape_pose"]["position"]["y"] for e in valid)
    sides, cur = [], [ys[0]]
    for y in ys[1:]:
        if y - cur[-1] < 0.3:
            cur.append(y)
        else:
            sides.append(st.median(cur)); cur = [y]
    sides.append(st.median(cur))
    geo = {}
    for s in sides:
        es = [e for e in valid if side_key(e["grape_pose"]["position"]["y"], sides) == s]
        yaws, dys, alongs = [], [], []
        for e in es:
            g, r = e["grape_pose"]["position"], e["robot_pose"]["position"]
            yaw = yaw_of(e["robot_pose"]["orientation"])
            dx, dy = g["x"] - r["x"], g["y"] - r["y"]
            alongs.append(dx * math.cos(yaw) + dy * math.sin(yaw))
            dys.append(r["y"] - g["y"])
            yaws.append(yaw)
        mean_yaw = math.atan2(st.mean(math.sin(t) for t in yaws), st.mean(math.cos(t) for t in yaws))
        geo[s] = {"n": len(es), "standoff_dy": st.median(dys), "yaw": mean_yaw, "along": st.median(alongs)}
    gp = [e["grasping_pose"] for e in valid if not zero(e["grasping_pose"]["position"])]
    rest = {k: {c: st.median(g[k][c] for g in gp) for c in gp[0][k]} for k in ("position", "orientation")}

    out, filled = [], []
    for e in m:
        e = copy.deepcopy(e)
        g = e["grape_pose"]["position"]
        if zero(e["robot_pose"]["position"]) and not zero(g):
            s = geo[side_key(g["y"], sides)]
            yaw = s["yaw"]
            e["robot_pose"] = {
                "position": {"x": g["x"] - s["along"] * math.cos(yaw), "y": g["y"] + s["standoff_dy"], "z": 0.0},
                "orientation": {"x": 0.0, "y": 0.0, "z": math.sin(yaw / 2), "w": math.cos(yaw / 2)}}
            filled.append({"id": e["id"], "robot_pose": True})
        if zero(e["grasping_pose"]["position"]):
            e["grasping_pose"] = copy.deepcopy(rest)
            if filled and filled[-1]["id"] == e["id"]:
                filled[-1]["grasping_pose"] = True
            else:
                filled.append({"id": e["id"], "grasping_pose": True})
        out.append(e)

    with open(a.out, "w") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    json.dump({"merge_m": a.merge_m, "merged": merged,
               "sides": {"%.2f" % k: v for k, v in geo.items()}, "grasp_rest": rest, "filled": filled},
              open(a.out + ".fill_log.json", "w"), indent=1)
    print("%d entries (%d dropped in %d merges), %d valid, %d filled; sides %s" % (
          len(out), sum(len(g["dropped"]) for g in merged), len(merged), len(valid), len(filled),
          ", ".join("%.2f(n=%d, dy %+.2f, along %.2f)" % (k, v["n"], v["standoff_dy"], v["along"]) for k, v in geo.items())))


if __name__ == "__main__":
    main()
