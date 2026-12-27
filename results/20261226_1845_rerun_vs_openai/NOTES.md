# 20261226_1845_rerun_vs_openai

- Description: Rerun simulator: fine-tuned YOLO mapping (job 419370) and Qwen3.5-9B planner (job 419372), then compare with an OpenAI model
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261226_1845_rerun_vs_openai`
- Started: 2026-12-26 18:45
- Config / command:
  - Planner: `src/eval/run_planner_eval.py --split test --workers 1`, 69 instructions / 17 groups, map
    `results/20261124_0209_laptop_map/test_mapping.json`, same frozen prompt and checks for all models.
    Qwen from job 419372 (vLLM); GPT through https://api.openai.com/v1 from the login node, default reasoning effort,
    temperature not set (Qwen: temperature 0, thinking off).
  - Detector: `MAPPING=1 AUTOMAP=1 scripts/cluster/sim_live.sbatch`, job 419370, default weights finetune_init_coco.pt.
- Result / metrics, planner (`metrics_<model>.json`):

  | model | KPI 1 | groups all right | return_home also right | median / p95 latency |
  |---|---|---|---|---|
  | qwen3.5-9b | 69/69 (100 %) | 17/17 | 66/69 | 0.81 / 1.68 s |
  | gpt-6.2-sol | 66/69 (95.7 %) | 15/17 | 53/69 | 1.74 / 3.12 s |
  | gpt-6.3-astra | 66/69 (95.7 %) | 14/17 | 51/69 | 1.89 / 2.41 s |
  | gpt-6-luna | 64/69 (92.8 %) | 13/17 | 51/69 | 1.29 / 2.10 s |

  - Status (ok / confirm / clarify / refuse) was right for all 69 with every model.
  - Not every miss would misdirect the robot. Harmless: two photo missions merged into one (multi_f), and clar_h_1, where the
    checks still ask the user to clarify. Real: "row three" also marked all=true, which plans the whole map (246 grapes;
    the confirm question shows the number): astra 1, luna 2 (plus luna 1 for monitoring), sol 0.
  - return_home: GPT mostly sends the robot home between the steps of a multi-step instruction (extra driving).
- Caveats: the set is small and Claude-drafted, and the prompt was tuned on Qwen's dev failures only, so this favours
  Qwen. GPT latency includes the internet round trip. One run per model.
- Result / metrics, detector (job 419370, `yolo_map/`, heavy `experiments/live_419370`): complete run, 0 navigation aborts,
  MAP 1180 s wall / 467 s sim. 284 entries, **262/270 real grapes (97.0 %)**, 4 duplicates, 18 unmatched, position error
  mean 0.056 m / max 0.133 m, per side 43,44,44,44,43,44. Same as earlier init_coco runs (262, 261, 261).
- Detector on the 270 held-out real photos (1,886 labelled bunches, IoU >= 0.5, script `bands.py` in the heavy folder):

  | confidence | boxes | real |
  |---|---|---|
  | 0.05-0.15 | 1699 | 7 % |
  | 0.15-0.25 | 535 | 12 % |
  | 0.25-0.40 | 474 | 36 % |
  | 0.40-0.50 | 220 | 51 % |
  | 0.50-0.70 | 558 | 77 % |
  | >= 0.70 | 708 | 95 % |

  Bunches found: 673 (36 %) at 0.70, 1102 (58 %) at 0.50, 1384 (73 %) at 0.25.
- Conclusion: Qwen stays the planner and init_coco the detector; both reproduce their earlier results. A GPT check of
  unsure boxes (0.25-0.70) was tried on 200 crops and did not help (next section).

## GPT check of YOLO's unsure boxes, small trial (throwaway, 2026-12-26)

- 200 random boxes (seed 0) of the 1,252 with confidence 0.25-0.70 on the held-out real photos; crop with context, red box,
  "is this a bunch of wine grapes: yes / no / unsure", gpt-6.2-sol. Scripts `gpt_check.py`, `gpt_score.py`, answers and crops in
  the heavy folder (`outputs/`). 200/200 answered, median 1.13 s, about $0.23 at list price.
- GPT: 195 yes, 5 no, 0 unsure.

  | rule | boxes kept | match a label, IoU >= 0.5 | matched boxes kept |
  |---|---|---|---|
  | GPT yes | 195 | 105 (54 %) | 105/107 |
  | YOLO >= 0.4 | 131 | 88 (67 %) | 88/107 |
  | YOLO >= 0.5 | 96 | 75 (78 %) | 75/107 |

- GPT is not a useful filter here: it removed 5 boxes, 2 of them matching a label.
- **Correction to the confidence table above:** "real" there means a good match with a label, not "is a grape". Of the 90 boxes GPT
  accepted without a match, 61 lie at least half on a labelled bunch (loose or partial box) and 20 are almost off any label. Looking at
  those 20 crops, most show grapes that were never labelled. So YOLO's unsure boxes are mostly on grapes.
- Limits: hardly any true non-grapes in the sample, so this does not show whether GPT can reject one. One model, one prompt.
- Suggests: test a lower confidence cut-off first. GPT may still help on false map entries (18 in job 419370), not tested.
