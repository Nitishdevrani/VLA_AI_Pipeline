# 20261130_0146_final_fix_stop

- Description: live check of the final-review stop fixes: shared stop flag (rosparam `/vinepilot/stop`), the
  executor's own SIGINT/SIGTERM handler, `--clear-stop`, `/routine` 409 during a page run, new unknown-grape message.
- Job: 65560787 on lrdn0084, `PLANNER=1 SEED_MAP=$PWD/results/20261124_0209_laptop_map/test_mapping.json sbatch --export=ALL scripts/cluster/sim_live.sbatch`
  (page port 8787). Started 01:46 and scancelled at 01:59 after the checks.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_65560787` (cli_a ... cli_d, runs/, live_check_*.log).
  The heavy folder the script created, `.../experiments/20261130_0146_final_fix_stop`, is empty: everything is in `live_65560787`.
- Driver: `live_check.py` (phases a, b, c, c2, c3, d, e); its output is in `live_check_driver.log`.

## Results
| Phase | What | Result | Evidence |
|---|---|---|---|
| a | CLI executor ('photograph grape 12', planned by the CLI in 2.6 s), page POST /stop during NAV | /stop 200 in 4.3 s; the page's stop step set the flag, called RoutineExit + cancelGoal (busy true, idle after). The CLI's NAV returned "done" with the note "the stop flag was set while this routine ran". The next step, APPROACH, was recorded as "stopped by stop flag" and never called (routines.jsonl has NAV only). Exit 3. Odom after: under 1 mm in 10 s; routine idle | `a_*` |
| b | same plan again, no `--clear-stop` | refused before any step: "the stop flag /vinepilot/stop is set ...; not starting", exit 2, no execution.jsonl | `b_refused_executor.log` |
| c | `--clear-stop` run, one SIGINT to `srun -X` mid-NAV, command **without** `exec` | flag cleared, run started and moved (so "works after clearing" holds). **The SIGINT did not reach Python**: srun sent "Ctrl-C to StepId", but the wrapper `bash -c` inside the container swallowed it and the run finished (exit 0) | `c_sigint_without_exec_executor.log` |
| c2 | same with `exec python3 ...` | the signal reached the executor during APPROACH: RoutineExit + cancelGoal, flag set, launch stopped in 1.7 s, exit 3 | `c2_*` |
| c3 | `exec`, 'photograph grape 398' (long NAV), SIGINT 3 s into NAV | record NAV "stopped by SIGINT", stop: called [RoutineExit, cancelGoal], busy true, in_routine NAV, idle_after true, launch stopped. Exit 3 within 5 s. Odom after: about 0.4 mm per 5 s (resting drift); routine idle; flag true | `c3_*` |
| e | page plan + Run with the flag set (true from c3); `/routine?name=MAP` during the run; page Stop | Run cleared the flag and ran. /routine got 409 "a plan is running; press Stop first". Stop: the executor's own handler stopped NAV (RoutineExit + cancelGoal, exit 3; before this fix it failed with ROSInterruptException, see `results/20261130_task9_live_box/execution_stopped_run.jsonl`). The page's stop step then called cancelGoal only (known idle). status.json: state stopped, stopped_by "stopped by SIGINT", 0 of 1 grapes | `e_*` |
| d | 'go back to base' with `--clear-stop` | BASE_HOME ok, exit 0 | `d_go_home_execution.jsonl` |
| - | page /plan 'photograph grape 13' | clarify: "Grape 13 is not in the map (246 grapes, numbers between 1 and 443; nearest: 12, 19)." | `plan_grape13.txt` |

## Conclusions
- The page Stop halts a CLI-started executor before its next step, and a stale flag blocks new CLI runs until
  `--clear-stop`.
- Ctrl-C works only if the signal reaches the Python process: use `srun -X ... inctr.sh 'exec python3 -m vinepilot.execute ...'`.
  The docs (LEONARDO_SETUP, sim_live.sbatch header) now say so.
- Not exercised live: the skipped-grape message (this map has no unreachable grapes; unit tests only) and SIGTERM
  (unit test only).
