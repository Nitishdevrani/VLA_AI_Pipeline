# 20261130_0003_planner_eval_mistral

- Description: same evaluation as the Qwen run, Mistral-7B-Instruct-v0.3 (vLLM, job 65552266, served as mistral-7b). Same frozen prompt (it was tuned on Qwen dev failures only), same set, same map.
- Heavy outputs: `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261130_0003_planner_eval_mistral` (raw `predictions.json` and `predictions_dev.json` in its `outputs/`, 7.4 MB)
- Files: `metrics.json` = test split, `metrics_dev.json` = dev split (for information; no tuning on it), `predictions*.json` (moved to the heavy folder `outputs/`).
- Caveat: instruction set is Claude-drafted (`"source": "claude-draft"`); see the Qwen NOTES.

Mistral served and answered the schema-constrained requests without server problems.

## KPIs
| KPI | Target | Dev | Test |
|---|---|---|---|
| KPI 1 | >= 90 % | 74.6 % | 81.2 % (56/69) |
| KPI 3 groups all right | >= 85 % | 58.6 % | 58.8 % (10/17 groups) |
| KPI 3 mean variant acc | >= 85 % | 74.8 % | 81.2 % |
| Status accuracy | - | 91.0 % | 87.0 % |
| Latency median / p95 | <= 5 s | 0.72 s / 1.17 s | 0.79 s / 1.62 s |

Misses KPI 1 and KPI 3 on test; latency fine. Per-category test: 100 % for confirm, go_home, monitor_ids, multi, spray_ids, stop; map 0.80, refuse 0.88, clarify 0.67, monitor_rows 0.50, spray_rows 0.50, monitor_all 0.25.

## Failure patterns (test)
1. "all" / row confusion (most failures): "Inspect all the grapes on the map." and "look at all grapes" -> map with all=true; "Please treat every grape in row three." -> spray rows [3] with all=true (extra all flag); "inspect row #3" -> map + monitor.
2. Appearance/ambiguous requests: "Photograph that one." gave monitor with no targets, which the schema validator turned into status error or clarify (clarify intent expected).
3. Refuse: "Translate 'good morning' into German." -> clarify (and several refuse answers lacked a usable reason, status error: refuse status accuracy only 25 %).
4. Unknown id case mostly fine (clar_g: 3 of 4 right).
Status-only misses (intent right, status wrong, 6 cases) are mostly refuse/clarify outputs failing the schema validator (missing question/reason).

Conclusion: Qwen3.5-9B is the planner model; Mistral-7B with this prompt is not adequate. No Mistral-specific prompt tuning was done.
