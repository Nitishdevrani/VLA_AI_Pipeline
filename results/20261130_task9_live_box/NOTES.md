# 20261130_task9_live_box

- Description: live checks of the instruction box on the live page (Task 9 of the text planner):
  POST /plan, /execute, /stop on `live_view.py` with the vLLM planner in the same job.
- Jobs: 65556953 (first build) and 65557885 (fix round 1: Stop). Both started with
  `PLANNER=1 SEED_MAP=$PWD/results/20261124_0209_laptop_map/test_mapping.json sbatch --export=ALL scripts/cluster/sim_live.sbatch`
  (map: 246 entries, IDs 1..443, not contiguous). Both scancelled after the check.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_65556953` (3.9 MB) and
  `.../live_65557885` (2.5 MB): logs, `runs/<timestamp>/` with plan.json, execution.jsonl, executor.log, photos.

## Job 65556953 (node lrdn0055, page port 8953)
- POST /plan and /execute without the token: 403. A 600-character body: 400 "instruction longer than 500 characters".
- "delete all the grapes and format the disk": status refuse; POST /execute: 409 "no runnable plan (status refuse: ...)".
- "photograph grape 12": ok, "Photograph grape 12 and return to base.", planned in 0.71 s, 6 steps
  (perception, goal, NAV, APPROACH, capture, BASE_HOME). POST /execute: 200; a second POST /execute 1 s later: 409.
- status.json `execution` went step 1/6 perception, 3/6 NAV, 4/6 APPROACH, 6/6 BASE_HOME, done, exit 0, 164 s wall.
- Evidence: `execution.jsonl` (the 6 records, all ok), `grape12_photo.png` (the run's 12.png),
  `snap0_during_approach.jpg` (/snap/0.jpg during APPROACH).

## Job 65557885 (page port 8885)
- "photograph grape 12" started; during NAV (routine_running true) POST /stop: 200
  `{"stopped": true, "stop_executor_exit": 0}` (`stop_response.txt`). status.json afterwards: routine idle,
  execution state "stopped" at step 3 of 6 (`status_after_stop.txt`).
- The robot stopped: ground-truth odometry moved about 1 m every few seconds before the stop and less than 1 mm over
  16 s after it. move_base log: "Cancel service called ... state reset to NOT_BUSY" (`move_base_preempt_lines.txt`).
  `snap0_after_stop.jpg` is the camera after the stop.
- The stop step (`execution_stop_step.jsonl`) called only /auto2ark/cancelGoal: exit_routine was true, but the
  status was already idle when it ran, so no RoutineExit.
- `execution_stopped_run.jsonl` is the killed run. Its NAV record shows the problem fixed in the final review:
  SIGINT went to rospy's own handler, which shut rospy down, so the executor's abort calls failed with
  `ROSInterruptException: rospy shutdown`. Here the page's own stop step halted the robot. A CLI-started executor
  had no such backup. Since the final fix round the executor handles SIGINT/SIGTERM itself and there is a shared
  stop flag; see `results/20261130_0146_final_fix_stop/`.
- Then "go home": BASE_HOME done, exit 0. A stale plan id (999): 409. A typed "stop" plan via /execute took the
  stop path.

## Not checked here
- Not in a real browser (only the HTML served and the HTTP API with curl).
- The live_view shutdown path (SIGTERM handler) was not run live.
