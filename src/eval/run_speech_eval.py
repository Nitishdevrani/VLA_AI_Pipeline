#!/usr/bin/env python3
"""Speech to mission (KPI 4 and KPI 1 on speech): transcribe the recordings of src/speech/make_audio.py, plan the heard
text, score it like run_planner_eval.py, and time the whole way from recording to compiled plan.

    python3 src/eval/run_speech_eval.py --audio $EXP/speech_test --speech-url URL --url URL/v1 --model qwen3.5-9b \
        --map map.json --out results/<id> [--split test]
"""
import argparse
import json
import os
import statistics as st
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from run_planner_eval import DEFAULT_GOLD, load_gold, score  # noqa: E402
from vinepilot.planner import plan  # noqa: E402
from vinepilot.vineyard import load_map  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--speech-url", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--gold", default=DEFAULT_GOLD)
    ap.add_argument("--split", default="test")
    ap.add_argument("--pictures")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    info = {r["id"]: r for r in map(json.loads, open(os.path.join(a.audio, "index.jsonl")))}
    gold = [g for g in load_gold(a.gold, a.split) if g["id"] in info]
    entries, preds, rows = load_map(a.map), {}, []
    for g in gold:  # one at a time: clean timing
        wav = open(os.path.join(a.audio, g["id"] + ".wav"), "rb").read()
        with urllib.request.urlopen(urllib.request.Request(a.speech_url + "/transcribe", data=wav), timeout=60) as r:
            heard = json.loads(r.read().decode())
        p = plan(heard["text"], entries, a.url, a.model, pictures=a.pictures)
        p["latency_s"] += heard["latency_s"]
        preds[g["id"]] = p
        rows.append(dict(info[g["id"]], heard=heard["text"], speech_s=heard["latency_s"], total_s=round(p["latency_s"], 2)))
    m = score(gold, preds)
    bad = {f["id"] for f in m["failures"] if not f["kpi1_correct"]}
    for r in rows:
        r["correct"] = r["id"] not in bad
    m["by_voice"] = {v: [sum(r["correct"] for r in rows if r["voice"] == v), sum(r["voice"] == v for r in rows)]
                     for v in sorted({r["voice"] for r in rows})}
    m["noisy"] = [sum(r["correct"] for r in rows if r["noisy"]), sum(r["noisy"] for r in rows)]
    m["speech_median_s"] = st.median(r["speech_s"] for r in rows)
    m["max_total_s"] = max(r["total_s"] for r in rows)
    m["recordings"] = rows
    os.makedirs(a.out, exist_ok=True)
    json.dump(m, open(os.path.join(a.out, "speech%s.json" % (a.tag and "_" + a.tag)), "w"), indent=1)
    print("speech n=%d KPI1=%.3f KPI3(group)=%.3f status=%.3f median=%.2fs max=%.2fs (speech %.2fs) voices %s noisy %s" % (
        len(gold), m["kpi1_intent_acc"], m["kpi3_group_all_correct"], m["status_acc"], m["latency_median_s"],
        m["max_total_s"], m["speech_median_s"], m["by_voice"], m["noisy"]))


if __name__ == "__main__":
    main()
