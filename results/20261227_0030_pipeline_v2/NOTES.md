# 20261227_0030_pipeline_v2

- Description: Second mapping stage, corrected sim camera, recovery, richer planner targets, picking by appearance, speech input
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261227_0030_pipeline_v2` and `experiments/live_<job>`
- Started: 2026-12-27 00:30, finished 02:10
- Models: `finetune_init_coco.pt` (detector), Qwen3.5-9B (planner and vision), Whisper large-v3 (speech). All on our own nodes.

## Result

Score with the organizers' formula, computed by us (`src/eval/challenge_score.py`), simulator only:

| | detected | monitored | spray | score / 10 |
|---|---|---|---|---|
| November map (as the organizers counted it) | 246 | 246 | 1 | 9.73 |
| Rerun of 2026-12-26 (real grapes; monitored assumed complete, not run) | 262 | 262 | 1 | 9.91 |
| Now | 270 | 270 | 1 | 10.0 |

- **Mapping:** 270/270 real, 0 duplicates, 0 phantoms, every id = the number on the sign, mean error 0.011 m, max 0.034 m. Three
  drives in all (430236, 430232, 432356). A fourth (431546) gave 223 until the second look was added; on its logged frames the
  final code gives 270. That fix was made on this drive, so it is not an unseen test. 432356 did not need the second look.
- **Monitoring:** 270/270 photographed, **over 9 runs, not in one go** (`monitoring_runs.txt`): six runs of 45, then reruns for
  what two of them missed. Causes: 2 arm faults and 2 failed drives, on code from before the final versions of fixes 3 and 4 below (an early arm repair failed on one of the two).
  Sign check (`photos.json`): the vision model read 254 numbers. By eye the other 16: 11 are clear (the model dropped a digit),
  179 and 180 are legible but touch, 225, 269 and 270 overlap a neighbour's sign in the simulator world itself.
- **Spraying:** nozzle on the commanded grape 19/19 (`spray_check_*.json`), along-row offset at most 5.5 cm.
- **Spoken missions, microphone file to robot (432356):** 3/3 (`voice_*.json`): "Map the vineyard, then spray grape 12";
  "Photograph the three loosest bunches on the left side of row 1" (56, 59, 79, all really loose); "Spray the last two grapes of
  row 2, but not grape 180" (178, 179).
- **Planner:**

  | set | n | KPI 1 (target 90 %) | KPI 3, groups all right (target 85 %) | median |
  |---|---|---|---|---|
  | text, original set | 191 | 100 % | 100 % | 1.4 s |
  | text, new set | 72 | 100 % | 100 % | 1.2 s |
  | speech, original set, test split | 69 | 95.7 % | **82.4 %** | 1.5 s |
  | speech, new set, test split | 36 | 94.4 % | **77.8 %** | 1.8 s |

  Whisper turbo on dev: 91.8 / 86.1 %; large-v3 on dev: 95.9 / 91.7 %, so large-v3 is used.
- **Appearance:** finds nearly all loose bunches, but 14-71 % of a "spray all loose ones" list were other bunches, depending on the wording.
  Sprays chosen by appearance therefore always ask for confirmation.

## Problems found and fixed

1. Map lost about 8 grapes and its ids were not the sign numbers -> second mapping stage from the logged frames (`src/mapping`).
2. The simulated camera's calibration was off -> `configs/sim_calibration/chain.yaml` (simulator only, not for the real robot).
3. The base got stuck on the way to a row (3 of 6 first drives) -> back off along its own trail, step to the middle of the lane
   (`parking.lane_middle`), enter by the open end. Seen working on one real jam of the kind that had failed (433134, jam_2).
4. The organizers' arm controller sometimes outputs NaN near a singular posture (2 of about 290 arm actions) and stays dead; one
   fault ended the whole run -> `frasky_mission/arm.py` resets it, moves the arm home and repeats the action. Tested with faults we
   provoked (during an action, and in 3 near-singular postures). **The final version has not met a natural fault yet.**
5. BASE_HOME reported success 1.9 m from the base -> checked, retried, otherwise reported as failed.
6. The planner had no ranges, sides, exceptions, first/last/nearest, appearance or speech -> added.
7. The monitoring close-up could show the neighbour -> cut around the commanded grape.

## Limits

- Simulator only. Voices are synthetic. The instruction sets were written by Claude, and `tidy()` was added after seeing 3 failures.
- Speech KPI 3 is below target. The live page's microphone button and one-page layout were not tried in a browser.
- The organizers' own scoring was not run.
