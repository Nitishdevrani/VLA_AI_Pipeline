#!/usr/bin/env python3
"""The organizers' first-assessment score (Classifications sheet, Nov 2026), out of 10 and normalised to 100.

    score = 3 * detected/270 + 2 * monitored/detected + 5 * spray_ok

detected = entries in the mapping JSON (they counted raw entries: 246 for our Nov map);
monitored = entries with a monitoring photo; spray_ok = 1 if the video shows the commanded grape sprayed.

    python3 src/eval/challenge_score.py --map mapping.json --monitor-log mission_log.jsonl --spray 1
"""
import argparse
import json

TOTAL = 270


def score(detected, monitored, spray_ok):
    e = detected / TOTAL
    f = monitored / detected if detected else 0.0
    s = 3 * e + 2 * f + 5 * spray_ok
    return {"detected": detected, "monitored": monitored, "spray": spray_ok,
            "detection_ratio": round(e, 4), "monitor_ratio": round(f, 4), "score": round(s, 3), "normalized": round(10 * s, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--monitor-log", help="mission_log.jsonl of the APPROACH run (counts entries with action ok)")
    ap.add_argument("--monitored", type=int, help="override the monitored count")
    ap.add_argument("--spray", type=int, choices=[0, 1], required=True)
    a = ap.parse_args()
    detected = len(json.load(open(a.map)))
    if a.monitored is not None:
        mon = a.monitored
    elif a.monitor_log:
        ids = set()
        for line in open(a.monitor_log):
            r = json.loads(line)
            if r.get("action"):
                ids.add(r["id"])
        mon = len(ids)
    else:
        mon = 0
    print(json.dumps(score(detected, mon, a.spray)))


if __name__ == "__main__":
    main()
