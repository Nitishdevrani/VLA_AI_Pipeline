#!/bin/bash
# Task 8 fix round 1 smoke test, run inside the job's container via inctr.sh (cwd /out).
# 1 spray grape 12 (planner + executor), 2 "stop" while idle, 3 "go home", 4 NAV timeout -> abort, 5 BASE_HOME after abort.
MAP=/out/crop_map_db/laptop_test_mapping.json
URL=$(cat /out/planner_url)
plan() {  # plan TEXT FILE
  python3 -m vinepilot "$1" --map $MAP --url $URL --json > "$2"
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print('PLAN', repr(d['instruction']), d['status'], round(d['latency_s'],2), d['plan'] and d['plan']['steps'])" "$2"
}
run() {  # run PLAN OUT [extra args]
  p=$1; o=$2; shift 2
  python3 -u -m vinepilot.execute "$p" --map $MAP --out "$o" "$@" > "$o.log" 2>&1
  echo "EXIT $? $o"; tail -1 "$o.log"
}
plan "spray grape 12" /out/f1_plan_spray.json;  run /out/f1_plan_spray.json /out/f1_spray12
plan "stop" /out/f1_plan_stop.json;             run /out/f1_plan_stop.json /out/f1_stop
plan "go home" /out/f1_plan_home.json;          run /out/f1_plan_home.json /out/f1_home
# abort path: NAV to a far grape (row 1, x -12) with a 5 s timeout, then BASE_HOME must still work
python3 - <<'PY'
import json
from vinepilot.vineyard import load_map, goal_pose
from vinepilot.compile import grape_steps
e = next(e for e in load_map("/out/crop_map_db/laptop_test_mapping.json") if e["id"] == 392)
json.dump({"steps": grape_steps(392, goal_pose(e), "APPROACH")[:2]}, open("/out/f1_plan_navtimeout.json", "w"))
json.dump({"steps": [{"op": "routine", "name": "BASE_HOME"}]}, open("/out/f1_plan_home2.json", "w"))
PY
run /out/f1_plan_navtimeout.json /out/f1_navtimeout --timeout 5
run /out/f1_plan_home2.json /out/f1_home2
for d in f1_spray12 f1_stop f1_home f1_navtimeout f1_home2; do echo "== $d"; cut -c1-400 /out/$d/execution.jsonl; done
