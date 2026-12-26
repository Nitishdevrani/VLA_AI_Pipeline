# 20261211_2106_spray_calib

- Description: Why the Nov Task 3 video sprayed grape 14 when grape 15 (map entry 355) was commanded
  (organizers' first assessment, Dec 2026), and a fix.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261211_2106_spray_calib/outputs`
  (probe JSONs and frames, NAV test logs). Alignment and spray checks continued in job 66846433,
  `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_66846433/{navtest_align,probe}`.
- Started: 2026-12-11 21:06
- Config / command: Leonardo jobs 66838060 (sim_live.sbatch, navigation.launch) and 66846433.
  `src/frasky_mission/spray_probe.py` (NAV, then SPRAY while sampling every TF frame in
  `robot_frasky/world` at ~10 Hz; analysis projects the camera `C_1` and nozzle `frasky_panda_NE` axes
  onto the row plane). `mission.py --action NONE` on 12 entries, two per row side (`nav_ids.txt`).
  Ground truth used for evaluation only.
- Result / metrics:
  - Map entry 355 is sim grape 15 (2 cm). The map stores each grape 0.27-0.29 m ahead of its robot_pose
    along the heading (the estimator saves the base pose when the grape is beside the camera, which sits
    0.297 m ahead of the base). `grasping_pose` is the arm's rest pose, the same in every entry.
  - The arm is aimed right: measured from where the base actually stood, the camera axis at the spray
    point hits the row 0.26 m ahead of the base and the nozzle x-axis 0.20 m ahead.
  - **NAV is the error.** move_base (DWA) runs with `xy_goal_tolerance: 0.2` (planner_sim.yaml) and grapes
    are 0.225 m apart. Default NAV, 12 entries: stop error along the heading 0.148-0.193 m in **12/12**
    (mean 0.17), ahead or behind by approach direction; sideways up to 0.13 m; yaw up to 8 deg.
    Entry 355 at the Nov pose: base stopped 0.185 m past the goal; camera axis then hit 7 cm from grape 14.
  - DWA tolerance 0.03 m via dynamic_reconfigure: first goal 2 cm, then the base spun round (yaw +172),
    ended 13 cm from the vines and every later NAV returned "done" without moving. Dropped; job ended.
  - **Fix: `mission.py --align` (`fine_align`)**: after the organizers' NAV, turn in place to the goal yaw,
    then creep along the heading on /cmd_vel (0.025-0.08 m/s, closed loop on the SLAM pose) until within
    1.5 cm; refuses if > 0.35 m along / 0.30 m sideways, 40 s timeout. 12/12 aligned: along error
    0.15-0.19 m -> <= 0.014 m, yaw <= 1.4 deg, 5-22 s each.
  - Spray with alignment: entry 355 (sim 15): camera axis 4.4 cm, nozzle axis 10.5 cm from grape 15;
    entry 308 (sim 151, a -x side): 0.5 cm / 5.8 cm. Neighbours are 22.5 cm away.
- Conclusion: the Nov miss was NAV stopping within its 0.20 m tolerance, not the grape ID or the arm.
  Every spray and monitoring run should use `--align`. The Nov monitoring photos were probably taken
  ~0.17 m (most of a grape spacing) off too, which would explain the "monitored grapes do not correspond
  to the images" comment.
