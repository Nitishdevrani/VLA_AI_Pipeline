# 20261212_1417_map_diag

- Description: Logged MAP run. Each sim grape is traced through four stages: in the camera's view, boxed by YOLO/tracker, tracker ID saved in the map, saved position.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261212_1417_map_diag/outputs`
  (`diag/`: 9391 TrackingData messages with camera poses, 1878 frames with poses; `trace/`: per-grape trace and pictures).
  Live job dir: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_66877695` (run 1 in `run1/`).
- Started: 2026-12-12 14:17 (Leonardo job 66877695, `MAPPING=1`, real-time factor 0.4)
- Config / command:
  - `src/frasky_mission/diag_logger.py --out /out/diag --every-n 5` during `routine.py HOMING MAP` (organizers' route).
  - `src/eval/diag_trace.py` (projects ground truth into each tracked frame through `frasky_realsense_optical_frame`; ground truth is used for evaluation only).
  - `src/eval/offline_recall.py` (same frames, our YOLO at conf 0.05).
- Result / metrics, run 1 (default pipeline), `metrics_run1.json`:
  - 262 entries, 242 real grapes, 1 duplicate, 19 unmatched. Per side: 42, 44, 35, 44, 33, 44.
  - **Where grapes are lost.** Of 270 grapes, 245 got a tracker ID that made it into the map. All 25 losses happen before tracking: the grape was in view (56-296 frames) but never boxed. The estimator and map saving lose nothing.
  - 20 of the 25 are on the far sides (91-135: 9, 181-225: 11), seen from 0.8-1.0 m. The near sides are seen from about 0.5 m.
  - Offline, the same YOLO weights on the logged frames give 21 of the 25 a box at some confidence (mostly 0.4-0.77, 0.07-0.3 for the hardest), so they are weak or intermittent detections, not invisible.
    The 4 never boxed at all are row ends: 45, 135, 225, 270.
  - The hard panels are photos with sparse, small, pale bunches against soil (e.g. 113, 115, 189-192).
  - **Position bug.** The estimator turns point clouds into map positions with `camera_tf: /robot_frasky/C_1` (`frasky.yaml`, which `mapping.launch` loads because `mode` defaults to `robot`). In the simulator the camera renders from `frasky_realsense_link` / `frasky_realsense_optical_frame` (`frasky_v2.urdf`), and C_1 sits at (-0.21, -0.20, 0.00) m from it in the optical frame (x right, y down). Every saved grape is therefore placed one grape spacing (0.21 vs 0.225 m) along the row from the grape that was tracked. Positions land 1-3 cm from the neighbour, which hides the error in nearest-grape scoring, but it creates the row-end gaps and phantoms (19 unmatched).
- Run 2 (looser ByteTrack: high 0.15, low 0.05, new 0.10; `bytetrack_loose.yaml` bound over the package default), `metrics_run2.json`:
  - 245 entries, 239 real grapes, 1 duplicate, 5 unmatched. Tracked and saved 240 of 270 (run 1: 245).
  - Per side: 38, 45, 31, 44, 38, 44 (run 1: 42, 45, 36, 44, 34, 44). No gain: within run-to-run spread, or slightly worse.
- Conclusion:
  - Detection on the two far sides is the only real loss. Tracking, estimating and saving lose nothing, and loosening the tracker does not help.
  - Levers, in order: (1) a detector with better recall on small, sparse bunches at 0.8-1.0 m (fine-tune on the organizers' dataset with scale and crop augmentation, then test offline on `run1_diag/frames` with `offline_recall.py` before any sim run); (2) drive the far sides closer (about 0.5 m, where the near sides get 44-45/45) with our own controller, since moving waypoints made the base turn round; (3) fix the one-spacing shift by setting the estimator's `camera_tf` to the real camera frame in the simulator, then re-check monitoring and spray.
  - Run-to-run spread with the same pipeline is about +-5 grapes per far side.
