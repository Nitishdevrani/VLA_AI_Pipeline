#!/bin/bash
MAP=/out/crop_map_db/laptop_test_mapping.json
run() { p=$1; o=$2; shift 2; python3 -u -m vinepilot.execute "$p" --map $MAP --out "$o" "$@" > "$o.log" 2>&1; echo "EXIT $? $o"; tail -1 "$o.log"; }
run /out/f1_plan_home2.json /out/f1b_home_restore
run /out/f1_plan_navtimeout.json /out/f1b_navtimeout --timeout 5
sleep 5
timeout 5 rostopic echo -n1 /auto2ark/ark_bridge/slam_estimated_pose_stamped | grep -A2 position | tr '\n' ' '; echo " <- pose 5 s after abort"
run /out/f1_plan_home2.json /out/f1b_home_after_abort
for d in f1b_home_restore f1b_navtimeout f1b_home_after_abort; do echo "== $d"; cut -c1-400 /out/$d/execution.jsonl; done
