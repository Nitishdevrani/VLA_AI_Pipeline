# 20261216_1500_spray_coco

- Description: Task 3 re-test: spray the same 10 grapes as spray10 on the finalized init_org map (20261216_0422_map_finetuned), detector init_coco (new default), aim check on
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261216_1500_spray_coco` (run copies);
  live job folder `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_98297/` (`spray/` first try, `spray2/`
  spray run, `monitor/` monitor run, `probe/` detector frames; TF and detector-pick logs in `spray/tf.jsonl`,
  `spray/closest.jsonl`, which ran across all runs).
- Started: 2026-12-16 15:00
- Config / command:
  - Job 98297: `sbatch --export=ALL --time=03:00:00 --job-name=spray_coco scripts/cluster/sim_live.sbatch`, no WEIGHTS,
    so the new default `checkpoints/frasky_yolo/finetune_init_coco.pt` (sha256 `02909ee3d68ca4b1`). Real-time physics
    (no `gz physics -u`), as in spray10.
  - Map: `results/20261216_0422_map_finetuned/mapping.json` (job 72903, init_org detector, finalized), copied to
    `live_98297/map_final.json`. Grape positions only; no ground truth.
  - Plan: `src/eval/make_spray_plan.py --map <map> --sim 2,57,70,124,133,146,221,260,270,11 --out plan.json`
    (new `--sim` option: the same 10 sim grapes as spray10, each taking the closest map entry on it). Map ids
    205 286 273 144 153 193 48 66 52 214 = sim 2 57 70 124 133 146 221 260 270 11. `plan.json` has map ids and map
    poses only; `plan_key.json` (map id -> sim grape) is for evaluation only.
  - Run: `python3 -m vinepilot.execute /out/plan.json --map /out/map_final.json --out /out/spray2 --timeout 600
    --clear-stop` (aim check on), with `tf_logger.py` and `pose_logger.py` recording as in spray10.
  - Check: `src/eval/spray_check.py --spray-range 0.5` (nozzle axis cast on the row plane vs ground truth).
  - Monitor check: `make_spray_plan.py --n 6 --seed 20261216 --min-ends 1 --min-filled 0 --action APPROACH`
    (new `--action` option; one random grape per row side): map ids 247 279 127 160 44 101 = sim 42 64 111 179 217 228.
    Same executor command with `monitor_plan.json`, out `/out/monitor`. Checked with `spray_check.py --action APPROACH`
    (new: camera axes while the photo is captured) and by reading the number signs in the photos (`photos/`).
- Result / metrics:
  - **Try 1 (`spray/`), stopped by me after 3 grapes: the aim check skipped every grape.** The arm camera still looked
    forward along the lane (`photos/first_try_camera_forward.jpg`), so the detector's only pick was a bunch at the image
    edge (+0.81 m from the centre). In a fresh simulator the arm starts in that forward pose. HOMING turns the camera to
    the vine (TF: optical axis along -y of the base, height 0.98 m; `photos/after_homing_init_coco.jpg`, init_coco boxes
    0.80-0.83 on the bunches). spray10 never ran into this: it had no aim check, its first SPRAY swung the arm to the
    side, and the arm stayed there for every later run in that job (guard, guard2, guard3, final10). I ran
    `routine.py HOMING` once, then the plan again. The organizers' monitoring and precision recipes assume mapping
    (which calls HOMING) ran first in the same session.
  - **Spray run (`spray2/`, then `spray3/` for the 4 grapes navigation skipped), per grape** (`spray_check.json`,
    `spray_check_rest.json`; nozzle offset along the row, + = ahead; half-gap to a neighbour 0.1125 m):

    | sim | map id | aim check pick (m) | sprayed | nozzle along (m) | on target |
    |---|---|---|---|---|---|
    | 2 (row end) | 205 | +0.028 | yes | -0.058 | yes |
    | 11 | 214 | +0.037 | yes | -0.067 | yes (skipped by the aim check in spray10 final10) |
    | 57 | 286 | +0.016 | yes (spray3) | -0.067 | yes |
    | 70 | 273 | +0.007 | yes (spray3) | -0.060 | yes |
    | 124 | 144 | +0.027 | yes (spray3) | -0.102 | yes, barely (far side 91-135, as in final10) |
    | 133 | 153 | -0.020 | yes (spray3) | -0.048 | yes |
    | 146 | 193 | -0.030 | yes | -0.072 | yes |
    | 221 | 48 | +0.022 | yes | -0.16 at range 0.6 m | **no**: nozzle never within 0.5 m of the vine; its axis is nearest sim 222 |
    | 260 | 66 | +0.024 | yes | -0.060 | yes |
    | 270 (row end) | 52 | -0.053 | yes | -0.036 | yes |

    9/10 on target, 1 wrong-or-out-of-reach spray (sim 221). Every aim check passed on its first look.
    Sim 221: far row side 181-225; fine parking left the base 0.112 m further out sideways (final10: 0.21 m the other
    way, hit). This is the known sideways-parking issue on the far sides, not the detector.
  - **Navigation aborts** (move_base in `sim_roslaunch.log`; `logs/nav_aborts.log`): **5**, all in spray2, all at the
    same spot, x -0.75, y 6.4, yaw 38 deg: the east end of the first row, turning from the y 7.1 lane toward the y 4.2
    lane. Each: "Rotate recovery can't rotate in place because there is a potential collision", then "Aborting because
    a valid control could not be found". NAV returned done each time; the executor's fine parking caught it (base 4-12 m
    from the goal) and skipped 4 grapes (sim 57, 70, 124, 133). The next goal, pointing the other way, freed the robot.
    This is the same spot where map try 1 (job 72392, init_org detector) stopped (-1.04, 6.46). spray3 and the
    monitor run: 0 aborts.
  - **Monitor check** (`monitor/`): 6/6 NAV, APPROACH and capture ok, 0 aborts. Every photo contains the target bunch and
    its number sign (read by eye: 42, 64, 111, 179, 217, 228). For sim 179 (row end) the "sign view" half is a close-up
    taken before the arm was back and the sign shows only in the "closest view" half. The camera's optical axis lands on
    the neighbouring grape in all 6 (0.21-0.26 m behind), the known camera-vs-C_1 offset; C_1's axis lands on the
    target in all 6 (within 0.06 m).
- Conclusion: with init_coco the spray chain works as with the organizers' detector (9/10 on target, nozzle 3.6-10.2 cm
  behind the target, mean -6.3 cm; final10: mean -6.5 cm), and the aim check passed on the first look every time. Three things
  block a clean run: (1) a fresh simulator needs HOMING before the first SPRAY, or the aim check skips every grape;
  (2) the robot gets stuck at the east end of row 1 (x -0.75, y 6.4) with either fine-tuned detector, so the earlier
  init_org-only stuck count was not about the detector; (3) sideways parking on the far sides (sim 221 here).
