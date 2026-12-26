# 20261211_2107_map_close

- Description: Task 1 MAP on Leonardo with the +x passes moved closer to the vines, at real-time factor 0.4
  (the Q&A says mapping has no time limit).
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261211_2107_map_close/outputs`
  (run 1: `crop_map_db/`, run 2: `run2/crop_map_db/`).
- Started: 2026-12-11 21:07
- Config / command: Leonardo job 66838109, `MAPPING=1 ROUTE=... sbatch scripts/cluster/sim_live.sbatch`
  (new ROUTE option), `gz physics -u 400`, `routine.py HOMING MAP`, then SIGINT to mapping.launch.
  Run 1: `configs/routes/husky_nav_close.json` (steps 2-3 y -> 0.79, steps 9-10 y -> 3.80).
  Run 2 (same job, map DB reset to [], BASE_HOME, mapping.launch restarted):
  `configs/routes/husky_nav_close_v2.json` (steps 9-10 only).
- Why: in every earlier run the two +x passes stand ~1.1 m from their row side and miss grapes there
  (sim 91-135: 24/45; 181-225: 31-35/45); the -x passes at ~0.7 m get 44/45.
- Result / metrics (`score_mapping.py`, ground truth for evaluation only; `metrics.json`, `metrics_v2.json`):

  | | entries | real grapes | dup / unmatched | 1-45 | 46-90 | 91-135 | 136-180 | 181-225 | 226-270 | MAP wall |
  |---|---|---|---|---|---|---|---|---|---|---|
  | Nov laptop (organizers' route) | 246 | 230 | 4 / 12 | 43 | 44 | 24 | 44 | 31 | 44 | 4260 s |
  | run 1 (both passes moved) | 297 | 212 | 56 / 29 | 41 | 44 | **37** | 44 | **2** | 44 | 1664 s |
  | run 2 (upper pass moved) | 256 | 207 | 46 / 3 | 42 | 44 | **0** | 44 | 33 | 44 | 1370 s |

  A moved pass sometimes works (run 1, upper: 24 -> 37) and sometimes the base turns round (yaw 180 instead
  of reversing at yaw 0), drives ~1.1-1.3 m off the other row and maps that row a second time (run 1 lower:
  89 entries for side 136-180 from robot y 1.1-1.3 at yaw 180; run 2 upper: side 46-90 again).
- Conclusion: moving the route waypoints is not reliable; neither map beats the Nov map on real grapes.
  The raw counts (297, 256) would score higher on the organizers' entries/270 metric only through
  duplicates, so they are not used. Next idea if mapping is revisited: force the reversing pass
  (intermediate waypoints or our own driver for those passes) rather than only moving the y.
