#!/usr/bin/env python3
"""Draw N random map entries for a spray test and write an executor plan (evaluation tool).

Entries are drawn among those that sit on a real grape (ground truth, evaluation only), spread over
the six row sides, with at least --min-ends near a row end and --min-filled whose robot pose was
filled by finalize_map.py. The plan: navigation perception, then per grape goal / NAV / SPRAY /
capture (compile.grape_steps, the same block the planner produces), then BASE_HOME.

    python3 src/eval/make_spray_plan.py --map results/.../mapping.json --n 10 --seed 20261215 \
        --out plan.json
    python3 src/eval/make_spray_plan.py --map ... --sim 2,57,70 --out plan.json   # the same grapes again
"""
import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from score_mapping import match  # noqa: E402
from vinepilot.compile import grape_steps  # noqa: E402
from vinepilot.vineyard import goal_pose  # noqa: E402

GT = os.path.join(HERE, "..", "..", "docs", "source", "simulator", "grapes_ground_truth.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--fill-log", help="finalize_map fill log (default: <map>.fill_log.json)")
    ap.add_argument("--gt", default=GT)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--seed", type=int, default=20261215)
    ap.add_argument("--min-ends", type=int, default=2)
    ap.add_argument("--min-filled", type=int, default=2)
    ap.add_argument("--sim", help="comma-separated sim grape numbers to target instead of a random draw "
                    "(e.g. the grapes of an earlier test); each gets the closest map entry on it")
    ap.add_argument("--action", default="SPRAY", choices=["SPRAY", "APPROACH"],
                    help="per-grape action: SPRAY (Task 3) or APPROACH (Task 2 monitoring photo)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    entries = json.load(open(a.map))
    gt = json.load(open(a.gt))
    log = a.fill_log or a.map + ".fill_log.json"  # maps from mapping.build_map have no filled poses and no log
    fill = json.load(open(log)) if a.fill_log or os.path.exists(log) else {"filled": []}
    filled = {x["id"] for x in fill["filled"] if x.get("robot_pose")}
    real = []
    dist = {}
    for e in entries:
        gid, d, _ = match(e, gt)
        if gid is not None and goal_pose(e) is not None:
            real.append((e, gid))
            dist[e["id"]] = d
    side = lambda gid: (gid - 1) // 45
    is_end = lambda gid: (gid - 1) % 45 in (0, 1, 43, 44)
    if a.sim:
        pick = []
        for g in (int(x) for x in a.sim.split(",")):
            on = [r for r in real if r[1] == g]
            if not on:
                raise SystemExit("sim grape %d has no map entry with a robot pose" % g)
            pick.append(min(on, key=lambda r: dist[r[0]["id"]]))
    rng = random.Random(a.seed)
    for _ in range(0 if a.sim else 10000):
        pick = []
        sides = list(range(6))
        rng.shuffle(sides)
        quota = {s: a.n // 6 + (1 if i < a.n % 6 else 0) for i, s in enumerate(sides)}
        for s, k in quota.items():
            pick += rng.sample([r for r in real if side(r[1]) == s], k)
        if (sum(is_end(g) for _, g in pick) >= a.min_ends
                and sum(e["id"] in filled for e, _ in pick) >= a.min_filled):
            break
    else:
        if not a.sim:
            raise SystemExit("no draw met the constraints")
    pick.sort(key=lambda r: r[1])
    steps = [{"op": "perception", "mode": "navigation"}]
    for e, _ in pick:
        steps += grape_steps(e["id"], goal_pose(e), a.action)
    steps.append({"op": "routine", "name": "BASE_HOME"})
    json.dump({"steps": steps}, open(a.out, "w"), indent=1)
    key = os.path.splitext(a.out)[0] + "_key.json"  # evaluation only: never shipped
    json.dump([{"id": e["id"], "sim_grape": g, "row_end": is_end(g), "filled_pose": e["id"] in filled}
               for e, g in pick], open(key, "w"), indent=1)
    for e, g in pick:
        print("map id %4d -> sim grape %3d%s%s" % (e["id"], g, "  row end" if is_end(g) else "",
                                                   "  filled pose" if e["id"] in filled else ""))
    print("plan %s (%d steps), key %s" % (a.out, len(steps), key))


if __name__ == "__main__":
    main()
