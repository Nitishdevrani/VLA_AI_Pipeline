#!/usr/bin/env python3
"""Is every monitored grape's number readable in its photo, and did the robot stand in front of it? (evaluation only)

Every sign view (<run>/frames/<id>_last.png) goes to the vision model, which lists the numbers it can read without being
told which one to look for. The parking error comes from the executor's log and the simulator's ground truth.

    python3 src/eval/check_photos.py --runs OUT1/mon OUT2/mon ... --url URL/v1 --model qwen3.5-9b --map map.json --out photos.json
"""
import argparse
import base64
import json
import os
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

GT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "source", "simulator", "grapes_ground_truth.json")
ASK = ("The photo shows grapes on a vine. Above each grape hangs a black sign with a green number. List every number you can "
       "read completely, from left to right, separated by commas. Numbers only.")


def read_signs(path, url, model):
    data = base64.b64encode(open(path, "rb").read()).decode()
    body = {"model": model, "temperature": 0, "max_tokens": 80, "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}}, {"type": "text", "text": ASK}]}]}
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        text = json.loads(r.read().decode())["choices"][0]["message"]["content"]
    return [int(n) for n in re.findall(r"\d+", text)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--map", required=True, help="the map the runs used: photographed / mapped grapes")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    gt = {g["id"]: g["map"] for g in json.load(open(GT))}
    ids = {e["id"] for e in json.load(open(a.map))}
    rows = {}
    for run in a.runs:
        ok = False
        for line in open(os.path.join(run, "execution.jsonl")):
            r = json.loads(line)
            if r["op"] == "routine" and r["name"] == "APPROACH":
                ok = r["ok"]
            if r["op"] == "capture" and r["ok"] and ok:
                rows[r["grape_id"]] = {"id": r["grape_id"], "photo": os.path.join(run, "frames", "%d_last.png" % r["grape_id"]),
                                       "x_off_m": round(r["pose_at_photo"][0] - gt[r["grape_id"]][0], 3) if r["grape_id"] in gt else None}
    with ThreadPoolExecutor(16) as ex:
        for r, seen in zip(rows.values(), ex.map(lambda r: read_signs(r["photo"], a.url, a.model), rows.values())):
            r["read"], r["readable"] = seen, r["id"] in seen
    out = {"mapped": len(ids), "photographed": len(ids & set(rows)), "number_readable": sum(r["readable"] for r in rows.values()),
           "missing": sorted(ids - set(rows)), "not_read": [r for r in rows.values() if not r["readable"]],
           "max_x_off_m": max((abs(r["x_off_m"]) for r in rows.values() if r["x_off_m"] is not None), default=None),
           "photos": sorted(rows.values(), key=lambda r: r["id"])}
    json.dump(out, open(a.out, "w"), indent=1)
    print({k: v for k, v in out.items() if k != "photos"})


if __name__ == "__main__":
    main()
