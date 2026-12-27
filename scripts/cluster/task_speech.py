#!/usr/bin/env python3
"""Whole pipeline by voice, unattended: in the simulator container (sim_live.sbatch PLANNER=1 TASK=task_speech.sh), send
each recording in a folder to the live page's /speech, press Run on the plan (confirming if asked), wait for the end.

    task_speech.py <port> <token file> <folder with .wav, run in name order> <out folder>
"""
import glob
import json
import os
import sys
import time
import urllib.error
import urllib.request

port, token, folder, out = sys.argv[1], open(sys.argv[2]).read().strip(), sys.argv[3], sys.argv[4]
BASE = "http://127.0.0.1:%s/" % port


def post(path, data=b""):
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data), timeout=120) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


t0 = time.time()
while not (os.path.exists("/out/planner_url") and os.path.exists("/out/speech_url")):
    if time.time() - t0 > 1500:
        sys.exit("planner or speech server never came up")
    time.sleep(5)
print("servers up after %.0f s" % (time.time() - t0), flush=True)
os.makedirs(out, exist_ok=True)
bad = 0
for wav in sorted(glob.glob(os.path.join(folder, "*.wav"))):
    name = os.path.basename(wav)[:-4]
    t = time.time()
    code, p = post("speech?t=" + token, open(wav, "rb").read())
    p["speech_to_plan_s"] = round(time.time() - t, 2)
    json.dump(p, open(os.path.join(out, name + ".plan.json"), "w"), indent=1)
    print(name, "heard:", p.get("heard"), "|", p["status"], p.get("message"), "|", (p.get("plan") or {}).get("summary"),
          "| %.2f s" % p["speech_to_plan_s"], flush=True)
    if p["status"] not in ("ok", "confirm"):
        bad += 1
        continue
    code, r = post("execute?t=%s&id=%d&confirm=1" % (token, p["plan_id"]))
    if code != 200:
        print("  not started:", r, flush=True)
        bad += 1
        continue
    t = time.time()
    while True:
        time.sleep(5)
        with urllib.request.urlopen(BASE + "status.json", timeout=30) as f:
            x = json.loads(f.read().decode())["execution"]
        if x and x["state"] not in ("running", "stopping"):
            break
    x["wall_s"] = round(time.time() - t)
    json.dump(x, open(os.path.join(out, name + ".run.json"), "w"), indent=1)
    print("  ", x["state"], x.get("grapes_done"), "of", x.get("grapes_total"), "grapes,", x["wall_s"], "s,",
          x.get("run_dir"), flush=True)
    bad += x["state"] != "done"
sys.exit(1 if bad else 0)
