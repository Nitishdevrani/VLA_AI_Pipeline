#!/usr/bin/env python3
"""One line per executor run: photos or sprays done, failed drives, recoveries. usage: monitor_progress.py OUT/run ..."""
import json
import os
import sys

for d in sys.argv[1:]:
    p = os.path.join(d, "execution.jsonl")
    R = [json.loads(s) for s in open(p)] if os.path.exists(p) else []
    nav = [r for r in R if r["op"] == "routine" and r["name"] == "NAV"]
    act = [r for r in R if r["op"] == "routine" and r["name"] in ("APPROACH", "SPRAY")]
    t = sum(r.get("wall_s", 0) for r in R)
    print("%s: goals %d, actions ok %d of %d, photos %d, failed drives %d, recoveries %d, %.0f min, %.0f s per grape" % (
        d, len(nav), sum(r["ok"] for r in act), len(act), sum(r["op"] == "capture" and r["ok"] for r in R),
        sum(not r["ok"] for r in nav), sum(bool(r.get("nav_retries")) and r["ok"] for r in nav), t / 60, t / max(1, len(nav))))
