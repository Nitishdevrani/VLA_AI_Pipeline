"""CLI: python3 -m vinepilot "spray grape 12" --map MAP.json --url http://host:port/v1"""
import argparse
import json

from vinepilot.planner import plan
from vinepilot.vineyard import load_map


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vinepilot", description="Plan a vineyard robot mission from text.")
    ap.add_argument("text", help="the instruction")
    ap.add_argument("--map", default=None, help="mapping JSON (omit for no map)")
    ap.add_argument("--url", required=True, help="planner server base URL, ending in /v1")
    ap.add_argument("--model", default="qwen3.5-9b")
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    a = ap.parse_args(argv)
    entries = load_map(a.map) if a.map else []
    r = plan(a.text, entries, a.url, a.model)
    if a.json:
        print(json.dumps(r, indent=2))
        return
    print("status: %s" % r["status"])
    if r["message"]:
        print("message: %s" % r["message"])
    for s in (r.get("check") or {}).get("skipped") or []:
        print("skipped: grape %s (%s)" % (s["id"], s["reason"]))
    if r["plan"]:
        print("summary: %s" % r["plan"]["summary"])
        for i, s in enumerate(r["plan"]["steps"], 1):
            print("  %2d. %s" % (i, json.dumps(s)))
    print("latency: %.2f s" % r["latency_s"])


if __name__ == "__main__":
    main()
