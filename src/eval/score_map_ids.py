#!/usr/bin/env python3
"""Score a map whose ids are sign numbers (evaluation only): horizontal position and id against the world file.

The ground-truth z is a world height while map z starts at the robot base (~0.13 m higher), so only x and y count.
A grape is correct when the nearest real grape is within half its gap to the neighbour."""
import json
import math
import os
import sys

GT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../docs/source/simulator/grapes_ground_truth.json")


def score(entries, gt):
    hits, ids_ok, phantom, errs, wrong = {}, 0, [], [], []
    for e in entries:
        p = e["grape_pose"]["position"]
        d, g = min((math.hypot(p["x"] - t["map"][0], p["y"] - t["map"][1]), t["id"]) for t in gt)
        if d > 0.1125:
            phantom.append(e["id"])
            continue
        hits.setdefault(g, []).append(e["id"])
        errs.append(d)
        if e["id"] == g:
            ids_ok += 1
        else:
            wrong.append((e["id"], g))
    return {"entries": len(entries), "real": len(hits), "duplicates": sum(len(v) - 1 for v in hits.values()),
            "phantom": phantom, "id_is_sign": ids_ok, "wrong_id": wrong[:12],
            "missing": sorted({t["id"] for t in gt} - set(hits)),
            "mean_err_m": round(sum(errs) / max(1, len(errs)), 3), "max_err_m": round(max(errs or [0]), 3)}


if __name__ == "__main__":
    gt = json.load(open(GT))
    for f in sys.argv[1:]:
        print(f, json.dumps(score(json.load(open(f)), gt)))
