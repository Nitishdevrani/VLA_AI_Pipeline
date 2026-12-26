# 20261216_0422_map_finetuned

- Description: Fresh MAP on the organizers' route with the fine-tuned detector (finetune_init_org.pt, now the
  default), finalized (duplicates merged, empty poses filled) for monitoring and spraying.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261216_0422_map_finetuned` (`live` -> `live_72903`,
  `live_try1` -> `live_72392`, `jobs.txt`)
- Started: 2026-12-16 04:22
- Config / command:
  - `MAPPING=1 AUTOMAP=1 sbatch --export=ALL --job-name=map_finetuned2 scripts/cluster/sim_live.sbatch` (no WEIGHTS:
    the new default `checkpoints/frasky_yolo/finetune_init_org.pt`, sha256 `0ba8fc12286bda32...`). Organizers' route,
    `gz physics -u 400`, default tracker, fresh map, `diag_logger.py --every-n 5`.
  - Finalize: `python3 src/eval/finalize_map.py raw_test_mapping.json mapping.json` (merge radius 0.10 m, then fill).
  - Score: `src/eval/score_mapping.py`; signs: `src/eval/sign_map.py --map mapping.json --out sign_map.png --csv sign_table.csv`.
    Ground truth is used for scoring and the sign sheet only. It is not in `mapping.json`.
- Tries:
  - Try 1, job 72392: incomplete. move_base aborted at x -1.04, y 6.46 while entering the y≈6.9 lane, and the robot
    stood still for the last ~150 s of sim time. MAP still returned "done". 174/270 real grapes, sides 1-45 and 46-90 empty. Not used.
  - Job 72874: cancelled before it ran (per-job ROS ports were being added).
  - **Try 2, job 72903: complete** (0 aborted move_base goals, MAP 1472 s wall / 584 s sim).
- Result / metrics (job 72903):

  | file | entries | real grapes | duplicates | unmatched | empty robot / grasping pose | per row side |
  |---|---|---|---|---|---|---|
  | `raw_test_mapping.json` (MAP output) | 273 | 261 (96.7 %) | 4 | 8 | 6 / - | 43, 44, 43, 44, 43, 44 |
  | **`mapping.json`** (finalized) | 268 | 261 (96.7 %) | 1 | 6 | 0 / 0 | 43, 44, 43, 44, 43, 44 |

  - Finalize: 4 merges dropped 5 entries (pairs 0.046-0.051 m apart); 1 entry got a filled robot and grasping pose.
    One duplicate is left (grape 180: entries 156 and 159, 0.110 m apart, just over the 0.10 m radius). The radius
    was set beforehand from the grape spacing and not tuned to the ground truth.
  - Position error of matched entries: mean 0.056 m, max 0.115 m.
  - Sign sheet: `sign_map.png` / `sign_table.csv`, 261 signs found, 6 phantoms. For display in the viewer only
    (`live_view.py --signs`).
- Conclusion:
  - `results/20261216_0422_map_finetuned/mapping.json` is the new map (261/270 real grapes; the November map had 226-243).
  - The map ids are new, so plans and tests that name map ids (spray10 plan, monitor/spray checks) must be redone
    on this map.
