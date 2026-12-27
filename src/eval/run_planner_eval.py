#!/usr/bin/env python3
"""Evaluate the text planner on the instruction set and write metrics.json (KPI 1, KPI 3, latency).

    python3 src/eval/run_planner_eval.py --url http://host:port/v1 --model qwen3.5-9b \
        --map results/20261124_0209_laptop_map/test_mapping.json --out results/<id> [--split test]

KPI 1  per instruction: predicted template missions equal gold in order (intent; ids, rows as sets; all flag).
       For gold clarify/refuse only the intent is compared. A status "error" (no template) is wrong.
KPI 3  per paraphrase group: share of groups with every variant correct, and mean per-group variant accuracy.
Standard library only, Python 3.8 compatible.
"""
import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GOLD = os.path.join(HERE, "planner_instructions.jsonl")


def load_gold(path=DEFAULT_GOLD, split=None):
    with open(path, encoding="utf-8") as f:
        lines = [json.loads(s) for s in f if s.strip()]
    return [l for l in lines if split in (None, "all", l["split"])]


def _rest(t, has_description):
    """The fields beyond ids / rows / all, comparable; a description only counts as given or not."""
    p = t.get("pick")
    return (frozenset((r["from"], r["to"]) for r in t.get("ranges") or ()), t.get("side"),
            frozenset(t.get("exclude_ids") or ()), frozenset(t.get("exclude_rows") or ()),
            (p["which"], p["count"]) if p else None) + ((bool(t.get("description")),) if has_description else ())


def _norm_gold(m, full=False):
    return (m["intent"], frozenset(m["ids"]), frozenset(m["rows"]), bool(m["all"])) + _rest(m, full)


def _norm_pred(m, full=False):
    t = m["targets"]
    return (m["intent"], frozenset(t["ids"]), frozenset(t["rows"]), bool(t["all"])) + _rest(t, full)


def _missions(template, full=False):
    try:
        ms = template["missions"]
        return [_norm_pred(m, full) for m in ms], [bool(m["return_home"]) for m in ms]
    except (TypeError, KeyError):
        return None, None


def _correct(gold_missions, template):
    """(intent_ok, return_home_ok) for one instruction."""
    if not template:
        return False, False
    # the first set (planner_instructions.jsonl) does not record descriptions; the extended one does
    full = any("description" in m for m in gold_missions)
    pm, homes = _missions(template, full)
    if pm is None:
        return False, False
    gh = [bool(m["return_home"]) for m in gold_missions]
    if gold_missions[0]["intent"] in ("clarify", "refuse"):
        ok = [p[0] for p in pm] == [m["intent"] for m in gold_missions]
    else:
        ok = pm == [_norm_gold(m, full) for m in gold_missions]
    return ok, ok and homes == gh


def _pct(sorted_vals, q):
    if not sorted_vals:
        return None
    k = max(0, min(len(sorted_vals) - 1, int(round(q * (len(sorted_vals) - 1)))))
    return sorted_vals[k]


def score(gold_lines, predictions):
    """gold_lines: list of JSONL dicts; predictions: {id: planner result}. Returns the metrics dict."""
    n = len(gold_lines)
    ok_n = status_n = home_n = 0
    groups, cats, failures, lats = {}, {}, [], []
    for g in gold_lines:
        p = predictions.get(g["id"]) or {"template": None, "status": "error", "message": "no prediction"}
        ok, home_ok = _correct(g["gold"]["missions"], p.get("template"))
        st_ok = p.get("status") == g["gold"]["status"]
        ok_n += ok
        home_n += home_ok
        status_n += st_ok
        if p.get("latency_s") is not None:
            lats.append(float(p["latency_s"]))
        groups.setdefault(g["group"], []).append(ok)
        c = cats.setdefault(g["category"], {"n": 0, "correct": 0, "status_correct": 0})
        c["n"] += 1
        c["correct"] += ok
        c["status_correct"] += st_ok
        if not ok or not st_ok:
            failures.append({"id": g["id"], "group": g["group"], "category": g["category"], "text": g["text"],
                             "gold": g["gold"], "kpi1_correct": ok, "status": p.get("status"),
                             "template": p.get("template"), "message": p.get("message", "")})
    for c in cats.values():
        c["acc"] = c["correct"] / c["n"]
        c["status_acc"] = c["status_correct"] / c["n"]
    lats.sort()
    ng = len(groups)
    return {
        "n_instructions": n,
        "n_groups": ng,
        "kpi1_intent_acc": ok_n / n if n else None,
        "kpi3_group_all_correct": sum(all(v) for v in groups.values()) / ng if ng else None,
        "kpi3_mean_variant_acc": sum(sum(v) / len(v) for v in groups.values()) / ng if ng else None,
        "status_acc": status_n / n if n else None,
        "return_home_acc": home_n / n if n else None,
        "latency_median_s": statistics.median(lats) if lats else None,
        "latency_p95_s": _pct(lats, 0.95),
        "per_category": cats,
        "failures": failures,
    }


def run(gold_lines, entries, url, model, workers=4, api_key=None, pictures=None):
    from vinepilot.planner import plan

    def one(g):
        return g["id"], plan(g["text"], entries, url, model, api_key=api_key, pictures=pictures)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(ex.map(one, gold_lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True, help="results directory; metrics.json is written here")
    ap.add_argument("--split", default="all", choices=["dev", "test", "all"])
    ap.add_argument("--gold", default=DEFAULT_GOLD)
    ap.add_argument("--workers", type=int, default=1, help="1 = sequential, gives clean per-request latency")
    ap.add_argument("--pred-out", default=None,
                    help="file for the raw planner outputs (large; keep out of home). Not written if omitted")
    ap.add_argument("--tag", default="", help="suffix for the output files, e.g. dev1")
    ap.add_argument("--pictures", default=None, help="folder with grape_<id>.jpg, to pick grapes by appearance")
    ap.add_argument("--key-file", default=None,
                    help="file holding an OpenAI API key (chmod 600, outside the repo); use with --url https://api.openai.com/v1")
    a = ap.parse_args(argv)
    api_key = None
    if a.key_file:
        with open(os.path.expanduser(a.key_file)) as f:
            api_key = f.read().strip()
        if not api_key:
            ap.error("--key-file is empty")

    from vinepilot.vineyard import load_map
    entries = load_map(a.map)
    gold = load_gold(a.gold, a.split)
    t0 = time.time()
    preds = run(gold, entries, a.url, a.model, a.workers, api_key, a.pictures)
    m = score(gold, preds)
    m.update({"split": a.split, "model": a.model, "map": a.map, "wall_s": round(time.time() - t0, 1),
              "targets": {"kpi1": 0.90, "kpi3": 0.85, "latency_median_s": 5.0}})
    os.makedirs(a.out, exist_ok=True)
    sfx = ("_" + a.tag) if a.tag else ""
    with open(os.path.join(a.out, "metrics%s.json" % sfx), "w") as f:
        json.dump(m, f, indent=2)
    if a.pred_out:
        with open(a.pred_out, "w") as f:
            json.dump(preds, f, indent=1)
    print("split=%s n=%d KPI1=%.3f KPI3(group)=%.3f KPI3(mean)=%.3f status=%.3f median=%.2fs p95=%.2fs"
          % (a.split, m["n_instructions"], m["kpi1_intent_acc"], m["kpi3_group_all_correct"],
             m["kpi3_mean_variant_acc"], m["status_acc"], m["latency_median_s"], m["latency_p95_s"]))
    for c, v in sorted(m["per_category"].items()):
        print("  %-14s %2d  acc %.2f  status %.2f" % (c, v["n"], v["acc"], v["status_acc"]))


if __name__ == "__main__":
    main()
