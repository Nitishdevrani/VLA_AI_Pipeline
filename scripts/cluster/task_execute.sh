#!/bin/bash
# In the simulator container (sim_live.sbatch TASK=...): run a plan with the executor while logging transforms and the
# detector's pick, so src/eval/spray_check.py can check afterwards where nozzle and camera pointed.
#   TASK_ARGS="<plan.json> [out folder name]"   the map is $OUT/crop_map_db/test_mapping.json (SEED_MAP)
PLAN=$1; NAME=${2:-run}; O=/out/$NAME; mkdir -p "$O"
MAP=$(rospack find frasky_detection)/crop_map_db/test_mapping.json
python3 /src/frasky_mission/tf_logger.py --out "$O/tf.jsonl" --frames frasky_panda_NE frasky_realsense_optical_frame \
  robot_frasky/C_1 robot_frasky/C_2 base_link >"$O/tf_logger.log" 2>&1 & T=$!
python3 /src/frasky_mission/pose_logger.py --topic /robot_frasky/frasky_detection/closest_grape_pose --out "$O/closest.jsonl" >"$O/pose_logger.log" 2>&1 & P=$!
python3 -m vinepilot.execute "$PLAN" --map "$MAP" --out "$O" --timeout 600 --clear-stop --yes
code=$?
kill -INT $T $P 2>/dev/null; sleep 3; kill $T $P 2>/dev/null
exit $code
