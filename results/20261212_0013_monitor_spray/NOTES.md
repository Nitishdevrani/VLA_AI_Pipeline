# 20261212_0013_monitor_spray

- Description: Task 2 monitoring (all IDs) and Task 3 spray on the November map, with post-NAV fine alignment (default NAV stops 0.15-0.19 m off along the row).
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261212_0013_monitor_spray/outputs` (copied from live_66846433)
- Started: 2026-12-12 00:13 (Leonardo job 66846433)
- Config / command:
  - Map: `mapping.json` = November map after `src/eval/finalize_map.py` (246 entries, 29 empty robot poses filled from row-side medians; see `mapping.json.fill_log.json`).
  - Monitoring: `mission.py --json /out/map_final.json --action APPROACH --all --align --timeout 600 --base-home --out /out/monitoring`
  - Spray: `spray_probe.py --json /out/map_final.json --id 218 --fixed robot_frasky/world --align --tag task3 --out /out/task3` (ID 218 drawn at random, `spray_id.txt`).
- Result / metrics:
  - Monitoring: 246/246 entries NAV ok, aligned, APPROACH ok, then base home. 3.23 h wall at real-time factor 0.4. Along-row error after alignment <= 0.015 m (before: 0.15-0.20 m).
  - Photo vs ground truth (evaluation only): 232 entries sit on a real grape (within half a spacing). For all 232 the aligned photo pose points at that grape. With NAV alone (the November method) only 13/232 would. The other 14 entries are map positions with no grape (row ends, mostly sim 268-270); their photos show the nearest grape.
  - Spray ID 218 (= sim grape 110): camera axis 2.5 cm and nozzle axis 7.7 cm from grape 110 (next grape 22.5 cm away).
  - The first spray video was lost: `record_topic.py` printed "wrote 674 frames" but no file existed. It now creates the folder, checks that the writer opened, and exits with an error if no file was written. Re-run tagged `task3b`: video `outputs/task3/task3_spray_id218.mp4` (955 frames, 13.3 MB), camera axis 2.1 cm and nozzle axis 7.7 cm from grape 110.
  - Score (`src/eval/challenge_score.py`, organizers' formula): 47.3 without spray credit (same as November), 97.3 if the spray is judged correct. Detection stays 246/270, since the map is unchanged.
  - Map viewer: `map_view.html` (246 grapes, all with the new photos).
- Conclusion: Alignment fixes both the spray miss and the off-by-one monitoring photos the organizers flagged. Mapping still misses 40 sim grapes (mostly row sides 91-135 and 181-225); the closer-route attempt (20261211_2107_map_close) did not help.
