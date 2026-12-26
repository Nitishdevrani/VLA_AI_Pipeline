# 20261130_0023_sim_executor

- Description: Text planner end to end in the sim (job 65553779): plan 'go to grape 12 and spray it' with vLLM in the same job, run with vinepilot.execute
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_65553779` (linked from
  `experiments/20261130_0023_sim_executor/`): `exec_spray12/` (12.png, frames/, navigation_launch.log),
  `exec_store_map/`, `exec_spray12_try1/`, `plan.json`, `vllm.log`, `planner.log`, `crop_map_db/`.
- Started: 2026-11-30 00:23
- Config / command: `PLANNER=1 sbatch --export=ALL scripts/cluster/sim_live.sbatch` (lrdn0077, 1 A100,
  vLLM Qwen3.5-9B at gpu util 0.40 next to the simulator). Map: `results/20261124_0209_laptop_map/test_mapping.json`
  copied to `$OUT/crop_map_db/laptop_test_mapping.json`. Entry 12 has no robot_pose, so its goal comes from
  its grape_pose (`from_grape_pose`: x -2.921, y 1.197, facing +x), row 3, inside the geofence.
  1. `srun --jobid=65553779 --overlap $OUT/inctr.sh 'python3 -m vinepilot "go to grape 12 and spray it" --map /out/crop_map_db/laptop_test_mapping.json --url $(cat /out/planner_url) --json > /out/plan.json'`
  2. `srun --jobid=65553779 --overlap $OUT/inctr.sh 'python3 -u -m vinepilot.execute /out/plan.json --map /out/crop_map_db/laptop_test_mapping.json --out /out/exec_spray12'`
- Result / metrics:
  - Job timeline: simulator camera up 10 s after start; planner ready 280 s after start.
  - Plan (`plan.json`): status ok, planner latency 2.05 s (first request after start), summary
    "Drive to grape 12, spray it, and return to base." Steps: perception navigation, goal 12, NAV, SPRAY,
    capture 12, BASE_HOME.
  - Execution (`execution.jsonl`), all steps ok, 180.1 s wall for the whole run:

    | step | wall s | sim s | notes |
    |------|-------:|------:|-------|
    | perception navigation | 7.8 | 6.8 | nodes up 2.0 s, first detection image 7.7 s (YOLO on GPU) |
    | goal 12 | 1.0 | 0.9 | |
    | NAV | 14.0 | 12.5 | stopped at (-2.880, 1.385), yaw -7.9 deg |
    | SPRAY | 42.6 | 34.4 | routine false->true->false seen |
    | capture 12 | 1.1 | 0.9 | 452 frames, EE excursion 0.92 m, `12.png` written |
    | BASE_HOME | 109.1 | 97.2 | ended at (-0.257, 0.494) |

    navigation.launch was stopped at the end (SIGINT, 1.7 s). `12.png` shows the arm at the vine beside
    signs 181/182 (sim numbering; map ids are not sim numbers, see 20261124_0209_laptop_map).
  - First attempt (`execution_try1_failed.jsonl`): NAV failed at once with `TypeError: 'module' object is
    not callable` (the backend stored the `routine` module under the name of its own `routine()` method).
    Fixed, then the run above.
  - store_map check (`execution_store_map.jsonl`, plan `[perception mapping, store_map]`, with the laptop map
    copied over the job's throwaway `crop_map_db/test_mapping.json`): mapping.launch up in 2 s, store_map
    re-sent the 246 entries, the service answered `result: true`, `test_mapping.json` unchanged (same md5),
    `test_mapping_filtered.json` (197 entries), `testMap.json` and three `time/` copies written.
    mapping.launch stopped with SIGINT in 1.7 s.
- Conclusion: text -> plan -> robot works in the simulator on Leonardo with the planner in the same job.
  Not checked: the live web page (no browser here); the composite photo shows the spray motion.
  resolve_and_run (deferred row/all missions) is covered by the dry-run tests only.

## Fix round 1 (review fixes), job 65555308 (lrdn0028, `PLANNER=1`, planner ready after 280 s)

Small logs in `fix1_65555308/` (heavy outputs in `experiments/live_65555308`). Steps run with the final code:

- "spray grape 12" (`f1c_spray12.jsonl`). The plan took 2.14 s and included BASE_HOME. Every step was ok, 78.5 s wall in total:

  | step | wall s | notes |
  |------|-------:|-------|
  | perception navigation | 12.4 | |
  | goal | 1.0 | |
  | NAV | 8.5 | |
  | SPRAY | 34.6 | |
  | capture | 1.2 | 12.png written |
  | BASE_HOME | 12.5 | |

  navigation.launch was stopped afterwards. The earlier run of the same plan in this job (before the abort fix) took 110.3 s, with every step ok.
- "stop" while idle (plan `[stop, exit_routine false]`, 0.67 s to plan; `f1c_stop.jsonl`): busy false, so only
  `/auto2ark/cancelGoal` was called. Then "go home" (`f1c_home.jsonl`): BASE_HOME was done after 3.5 s, so the next routine was not aborted.
- Abort after a routine timeout (NAV to map entry 392 with `--timeout 5`, then BASE_HOME):
  - First version (`f1_navtimeout.jsonl`, `f1_home2.jsonl`) called RoutineExit and then cancelGoal 10 ms later. The NAV
    routine re-sent its goal 15 ms after the cancel, so the base drove on to the aborted target (-11.7, 7.09), and the following
    BASE_HOME "finished" there.
  - Fixed: the executor now waits for routine_status to drop, plus 1 s, before calling cancelGoal (`f1b_navtimeout.jsonl`).
    move_base reported PREEMPTED, and no goal was re-sent. The pose 5 s later was unchanged (-0.40, 0.39). BASE_HOME afterwards
    (`f1b_home_after_abort.jsonl`) ended at home (-0.276, 0.185).
- mapping.launch was started by hand before a `perception mapping` step (`f1d_foreign.jsonl`): the step failed with
  "mapping.launch nodes already running, not started here", and the CLI exited 1.
