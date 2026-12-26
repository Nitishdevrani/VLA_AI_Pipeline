# 20261129_2353_planner_eval_qwen

- Description: text planner KPI evaluation, Qwen3.5-9B (vLLM, job 65551658, endpoint qwen3.5-9b), instruction set `src/eval/planner_instructions.jsonl`
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261129_2353_planner_eval_qwen` (raw `predictions*.json` live in its `outputs/`; kept out of home)
- Map: `results/20261124_0209_laptop_map/test_mapping.json` (246 entries, IDs 1..443, not contiguous)
- Command: `python3 src/eval/run_planner_eval.py --url http://<host>:<port>/v1 --model qwen3.5-9b --map <map> --out results/<id> --split test` (sequential requests, so latency is per request)
- Files: `metrics.json` = FINAL test split with the frozen prompt; `metrics_dev1.json` = dev, original prompt; `metrics_dev2.json` = dev, tuned prompt; raw predictions are in the heavy folder's `outputs/`.

## Headline (read first)
The test split has only 17 paraphrase groups / 69 lines, heavily templated. KPI3 on test is effectively 17 independent items (one miss = about 6 points): 17/17 has a 95 % interval of roughly 80 to 100 % (Clopper-Pearson lower bound 80.5 %, Wilson 81.6 %). The 69 lines are correlated within groups, so their interval is not much tighter. This run is a pipeline sanity check on a self-written set, NOT evidence that real operators will reach 90 % / 85 %. The latency target (median 0.8 s vs 5 s) is the only solid result.

### Missing instruction types (not in the set; add before the mid-term)
- Italian or Italian-English input and real typos from real people
- long rambling instructions
- "stay there" / "don't return" (return_home false)
- relative references ("the same grapes", "the other one")
- ranges ("grapes 10 to 15")
- mixed ids + rows in one mission
- spray of exactly 5 ids (confirm boundary)
- a no-map context
- negations ("all except row 2")
- appearance requests in more variety

## Caveat
The instruction set is Claude-drafted (`"source": "claude-draft"` on every line, 191 lines, 46 paraphrase groups, 12 categories). It was written by the same family of model that is being tested, with the planner's rules in view, so it is easier than real operator speech. It needs instructions from other people (the Italian-speaking operators / challenge owner) before the mid-term; until then the numbers below are an upper bound.

## KPIs (Qwen3.5-9B, frozen prompt)
| KPI | Target | Dev (tuned on, optimistic) | Test (held out) |
|---|---|---|---|
| KPI 1 intent accuracy | >= 90 % | 100 % (122/122) | 100 % (69/69) |
| KPI 3 groups with all paraphrases right | >= 85 % | 100 % | 100 % (17 groups) |
| KPI 3 mean per-group variant accuracy | >= 85 % | 100 % | 100 % |
| Final status accuracy | - | 100 % | 100 % |
| return_home accuracy (extra, informational) | - | 96.7 % | 95.7 % |
| Latency median / p95 | median <= 5 s | 0.73 s / 1.19 s | 0.80 s / 1.67 s |

All three targets are met on the test split. Dev before tuning (metrics_dev1.json): KPI1 94.3 %, KPI3 groups 86.2 %, mean 94.0 %, status 97.5 %.

## Per-category (test, n per category in brackets; all 100 %)
map 5, monitor_ids 4, monitor_rows 4, monitor_all 4, spray_ids 4, spray_rows 4, multi 8, go_home 4, stop 4, clarify 12, refuse 8, confirm 8: acc 1.00 and status acc 1.00 in every category. Small n (4 to 12 per category): one miss would move a category by 8 to 25 points.
Dev, before tuning: clarify 0.75 (20), multi 0.88 (16), everything else 1.00.

## Failure patterns (dev, original prompt; 7 failures)
1. Unknown grape number sent to refuse/clarify instead of ids (4): "Photograph grape 999." -> refuse; the number should be copied and the checker answers clarify.
2. Map with all=true (1): "scan all the field and then check rows 1 and 3" -> map all=true.
3. Appearance-only monitor request answered with clarify instead of monitor+description (1): "Look at the ripest grape."
4. Gold issue, not a model error (1): "Take pictures of the first row and come back home after." was gold [monitor, go_home] but the model read it as monitor with return_home true, which is equally valid. The variant text was changed to "...then drive back to the base."
No failures on test.

## Prompt changes (src/vinepilot/prompt.py, only SYSTEM text; the 12 examples are untouched)
Made in response to the dev failures above, before the test split was run:
- Added: "Always copy a grape number into ids, even when it looks outside the map range; a later check deals with unknown numbers. Never answer clarify or refuse just because of a number."
- Added to description rule: "Keep the monitor or spray intent for such requests; do not use clarify."
- Added to the map/go_home/stop line: "always, even if the user says 'all the field' or 'every row'."
Dev before -> after: KPI1 94.3 % -> 100 %, KPI3 groups 86.2 % -> 100 %, status 97.5 % -> 100 %. Dev is tuned on, so the after-score is optimistic; the test split was run once, after the freeze.

## Other notes
- Latency is for requests of ~1.5k prompt tokens with schema-constrained decoding on one shared A100-class GPU slot at GPU_UTIL 0.40, 1 request at a time.
- A 100 % test score on an easy, self-written set says the pipeline works for clean English; it does not yet say the 90 % holds for real operators. Next: collect instructions from other people (typos, Italian-English, longer rambling missions, references like "the other one") and rerun.
