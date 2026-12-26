# 20261215_0107_spray10

- Description: Task 3: fine parking in the vinepilot executor, spray 10 random map grapes, measure nozzle hit vs ground truth
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261215_0107_spray10` (plan, map copy,
  demo snapshots); run folders in `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_748/`
  (`spray10/`, `g11/`, `guard/`, `guard2/`, `guard3/`, `demo355/`: execution.jsonl, photos, TF and
  detector logs `spray10/tf.jsonl`, `spray10/closest.jsonl`).
- Started: 2026-12-15 01:07 (Leonardo job 748, sim_live.sbatch, 3 h)
- Config / command:
  - Map: November map after finalize_map (`results/20261212_0013_monitor_spray/mapping.json`).
  - Plan: `src/eval/make_spray_plan.py --n 10 --seed 20261215` (`plan_key.json`: map id -> sim grape;
    evaluation only). Map ids 329 433 419 262 271 314 137 164 154 358 = sim 2 57 70 124 133 146 221 260 270 11
    (2 and 270 row ends; 11, 124, 221 filled robot poses; all six row sides).
  - Run: `python3 -m vinepilot.execute plan.json --map map_final.json --out /out/<run> --clear-stop`, with
    `src/frasky_mission/tf_logger.py` (nozzle, camera, C_1, base in robot_frasky/world) and
    `src/frasky_mission/pose_logger.py` (`/robot_frasky/frasky_detection/closest_grape_pose`) recording.
  - Check: `src/eval/spray_check.py` (nozzle x-axis and camera axes cast on the row plane over the
    spraying phase; detector pick placed with the real camera and with C_1). TF robot_frasky/world is the
    SLAM map frame, so the ground truth's `map` field is used.
- Result / metrics:
  - **Fine parking in the executor**: every NAV ended within 0.5-1.4 cm of the goal along the row
    (before parking 3-19 cm). Sideways error is not corrected (up to 0.19 m at sim 2 / 124); it did not
    cause a miss.
  - **How SPRAY aims** (organizers' `frasky_spray.json`, `chain.yaml`): every step is relative to `G_2`, read
    from `/robot_frasky/frasky_detection/closest_grape_pose` (camera frame), through the calibration
    `EE_2 -> C_2` (same numbers as `EE_1 -> C_1`). In the simulator the rendered camera sits ~0.21 m
    along the row from C_1/C_2. After parking the real camera centres the neighbouring grape, the
    detector picks it, and the C_2 error moves the aim back onto the target: the two errors cancel
    because the map was built with the same calibration. **Fixing camera_tf for mapping alone would
    break spraying**; C_1 and C_2 would have to change together.
  - **Without an aim check** (runs spray10 + g11): 9/10 then 1/3 at sim 11. Every miss was the detector
    picking a bunch 0.19-0.32 m right of the camera centre (sim 13), so the spray hit sim 12. Nozzle
    offset on hits: 2-10 cm behind the target along the row (mean about -6 cm), neighbours 22.5 cm away.
  - **Aim check** (executor, before SPRAY: detector pick within 0.11 m of the camera centre for 1.5 s;
    else re-park +-4 cm and look again; else skip the grape): blocked the sim 11 miss 3/3 (picks
    +0.15..+0.21 m), and every spray it allowed hit the target: 10/10 grapes over runs guard, guard2,
    guard3 (nozzle 2-7 cm behind the target, mean -4.8 cm). Sim 11 passed and hit on its 4th try.
  - **Gazebo laser beam, removed**: a red beam spawned in Gazebo along the nozzle axis was seen by the
    depth camera; on the near row sides it showed before the spray, and the detector's pick landed on
    the beam (depth 0.15-0.43 m instead of ~0.7 m). The check then skipped sim 70 and 260 (guard2); with
    the beam gone both passed and hit (guard3). The beam is now drawn on the camera image in the live
    view only (`nozzle_beam.py`).
  - Live view additions: "Now" line, event feed and alert banner from the executor's `current.json` and
    `execution.jsonl`; top-down map (`topdown.py`: /map, robot, trail, NavfnROS plan, goal, mapped
    grapes); nozzle-aim line on the camera stream. Restarting live_view sets the stop flag (by design):
    it stopped the guard run at map 433 once.
  - Sign sheet: `sign_map.png` / `sign_table.csv` (sign -> map id; evaluation only).
  - **Re-test, all changes in place** (run `final10`, 02:15, same 10 grapes, viewer snapshots in
    `outputs/final10_snaps/`): 9 sprayed, 9 on target (nozzle 3.2-9.7 cm behind the target, mean -6.5 cm);
    sim 11 skipped by the aim check (pick +0.19..+0.25 m on all three looks), no wrong spray. Parking
    0.6-1.4 cm along the row; sideways up to 0.21 m. On row side 91-135 the base parks ~1.15 m from the
    vine and this time 9-13 cm further out sideways, so the nozzle only got to 0.41-0.45 m from the vine
    (0.30-0.34 m before) and its aim there was the least precise (8.5 and 9.7 cm, half-gap 11.25 cm).
    `spray_check.py --spray-range 0.5` needed to measure those two.
  - Live view during the re-test: the Now line, events and map named every grape as "sign N (map M)";
    the sign 11 skip alert had scrolled out of the last-12 list by the end, so earlier alerts are now
    always kept at the top.
- Conclusion: parking plus the aim check gives correct sprays on every grape it sprays (19/19 over the
  guarded runs and the re-test); the remaining risks are the detector picking a neighbour (now a skip,
  sim 11 in 4 of 5 tries) and the far row sides, where the robot parks ~1.15 m out and the nozzle aim is
  closest to the neighbour. Next: correct the sideways error in fine parking (or park closer on the far
  sides), and retry a skipped grape from a parking spot one grape further along.
  The camera calibration offset (C_1/C_2 vs the simulator camera) should be raised with the organizers
  before anyone "fixes" it, since mapping and spraying currently depend on it cancelling.
