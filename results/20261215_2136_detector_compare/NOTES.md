# 20261215_2136_detector_compare

- Description: Live MAP runs, one per detector (organizers' weights, fine-tuned init_org, fine-tuned init_coco),
  with the same route, real-time factor ~0.4 and default tracker, and a fresh map for each run.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261215_2136_detector_compare` (`jobs.txt`);
  each run in `experiments/live_<jobid>/` (`result/` holds the map, `metrics.json`, `score.txt`; `diag/` holds the logged frames).
- Started: 2026-12-15 21:36
- Why: offline, the fine-tuned detectors (`results/20261215_0120_yolo_finetune`) box 265/270 grapes at conf 0.7
  in the logged sim frames, against 226 for the organizers' weights. This checks whether that reaches the map.
- Config / command:
  - Weights (all in `checkpoints/frasky_yolo/`): `weights_organizers.pt` (copy of the container's), and
    `finetune_init_org.pt` / `finetune_init_coco.pt` = `runs/init_{org,coco}/weights/best.pt` with class 0 renamed
    from `item` (the name ultralytics gives under single_cls) to `grape`.
  - Load check in the container (Python 3.8.10, torch 2.4.1+cu121, ultralytics 8.4.174): all three load, and
    `track()` runs on CPU.
  - The node (`frasky_detection/scripts/yolo_tracking`, compiled) loads `rospkg.get_path('frasky_detection') +
    '/config/weights.pt'`. `scripts/cluster/sim_live.sbatch` now has `WEIGHTS=<pt>`, which binds the file over that
    path (the organizers' run goes through the same bind), and `AUTOMAP=1`, which runs one pass unattended:
    wait for crop_data, `gz physics -u 400`, `diag_logger.py --every-n 5`, `routine.py HOMING MAP` (organizers'
    route), stop mapping.launch, then `src/eval/score_mapping.py`.
    This matches run 1 of `20261212_1417_map_diag` (242 real grapes), except that each detector gets its own fresh job.
  - `MAPPING=1 AUTOMAP=1 WEIGHTS=<pt> sbatch --export=ALL --job-name=map_<name> scripts/cluster/sim_live.sbatch`
    Jobs: organizers 61625, init_org 61631, init_coco 61632.
- Result / metrics (all three jobs 2026-12-15 21:37-22:05, run in parallel on three nodes; `score_mapping.py`;
  copies of each map, metrics and routine log in `<detector>/` here):

  | detector | job | entries | real grapes | duplicates | unmatched | empty robot_pose | filtered (conf > 0.7) | per row side | MAP wall / sim s |
  |---|---|---|---|---|---|---|---|---|---|
  | organizers' weights | 61625 | 280 | 243 (90.0 %) | 16 | 21 | 51 | 212 | 41, 44, 37, 44, 33, 44 | 1547 / 609 |
  | **init_org** (fine-tuned YOLOv8m) | 61631 | 279 | **261 (96.7 %)** | **7** | **11** | **12** | 251 | 43, 44, 43, 44, 43, 44 | 1138 / 450 |
  | init_coco (fine-tuned YOLO11m) | 61632 | 293 | 262 (97.0 %) | 9 | 22 | 16 | 251 | 43, 44, 44, 44, 43, 44 | 1277 / 505 |

  - Position error of matched entries: mean 0.056-0.057 m for all three; max 0.107, 0.105, 0.136 m.
  - The organizers' run reproduces the 12 Dec baseline (243 vs 242 real grapes; weak sides 37 and 33 vs 35 and 33).
  - The fine-tuned detectors bring the two weak far sides (91-135, 181-225) from 37 and 33 up to 43-44 and 43.
  - Each MAP pass took a different time (sim 450-609 s) on the same route; not looked into.
- Conclusion:
  - Fine-tuning works in the live pipeline: +18-19 real grapes (243 -> 261/262 of 270), and fewer junk entries.
  - Use **init_org** (`checkpoints/frasky_yolo/finetune_init_org.pt`). It matches init_coco on real grapes (261 vs 262,
    one grape apart is within run-to-run noise), with half the unmatched entries (11 vs 22), the fewest duplicates (7) and
    the fewest empty robot poses (12). It is also the same architecture as the shipped model.
  - One run per detector: no repeat runs yet to measure spread.

## Repeat runs (2026-12-16, user asked for two more per detector)

- Jobs 72428-72433, same settings. 72429 and 72430 died at start: both landed on lrdn2674 and took ROS port 11311.
  sim_live.sbatch now gives each job its own ROS master port, Gazebo master port and display; they were rerun as 72905 and 72907.
  The fresh-map runs of `20261216_0422_map_finetuned` (72392, 72903) use the same settings and detector as init_org, so they are included here.
- All runs (aborts = move_base goals that ended ABORTED; per-run scores in `runs/<job>/`):

  | detector | job | entries | real grapes | dup | unmatched | empty robot_pose | aborts | per row side |
  |---|---|---|---|---|---|---|---|---|
  | organizers | 61625 | 280 | 243 | 16 | 21 | 51 | 0 | 41,44,37,44,33,44 |
  | organizers | 72428 | 236 | 230 | 1 | 5 | 17 | 0 | 39,44,26,44,33,44 |
  | organizers | 72431 | 244 | 234 | 0 | 10 | 28 | 0 | 42,44,28,44,32,44 |
  | init_org | 61631 | 279 | 261 | 7 | 11 | 12 | 0 | 43,44,43,44,43,44 |
  | init_org | 72392 | 190 | 174 | 3 | 13 | 11 | 10 | 0,0,43,44,43,44 |
  | init_org | 72432 | 90 | 87 | 0 | 3 | 1 | 24 | 0,0,0,0,43,44 |
  | init_org | 72903 | 273 | 261 | 4 | 8 | 6 | 0 | 43,44,43,44,43,44 |
  | init_org | 72905 | 49 | 43 | 0 | 6 | 5 | 31 | 0,0,0,0,43,0 |
  | init_coco | 61632 | 293 | 262 | 9 | 22 | 16 | 0 | 43,44,44,44,43,44 |
  | init_coco | 72433 | 272 | 261 | 5 | 6 | 5 | 0 | 43,44,43,44,43,44 |
  | init_coco | 72907 | 282 | 261 | 11 | 10 | 15 | 0 | 43,44,43,44,43,44 |

- Complete runs (0 aborts): organizers 243, 230, 234 (mean 236); init_org 261, 261; init_coco 262, 261, 261.
  So detection is steady: the fine-tuned detectors give 261-262 every complete run, and the organizers' 230-243.
- Navigation: 3 of 5 init_org runs got stuck (move_base "Aborting because a valid control could not be found", then the
  robot stands still until MAP returns "done"), each time at a different spot. The other detectors got stuck in 0 of 6 runs.
  If the detector did not matter, 3 stuck runs would all fall on init_org with probability 10/165 = 0.06.
  No mechanism found: the costmap uses only the laser (`/scan_multi`) and the maps; no move_base "missed its desired rate"
  warnings in any run; boxes per tracking message are not higher in the stuck runs (0.45-1.17) than in the complete ones
  (init_coco 1.44-1.62). Unresolved: it may be chance, but init_coco has the cleaner record.
- Follow-up (2026-12-16, `20261216_1500_spray_coco`, job 98297): with init_coco the robot also got stuck (5 aborts during
  an executor spray run) at x -0.75, y 6.4, the same spot as init_org map try 72392. The stuck navigation is not
  specific to the init_org detector.
