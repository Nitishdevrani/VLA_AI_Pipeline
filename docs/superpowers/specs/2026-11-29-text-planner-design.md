# Text-to-action planner (VinePilot planner, first slice)

Date: 29 Nov 2026. Status: approved approach (local open-weight LLM, Qwen3.5-9B), design below.

## Intent

The challenge is scored on turning a user instruction into a correct ROS-1 mission and running it
in the Frasky simulator (KPI 1 intent accuracy ≥ 90 %, KPI 2 plan + execution success ≥ 85 %,
KPI 3 paraphrase robustness ≥ 85 %, KPI 4 latency 5–10 s bonus). The robot side already works
(`src/frasky_mission/routine.py`, `mission.py`); nothing turns language into those calls yet.
This slice builds that path for text: instruction → LLM fills a mission template → deterministic
checks → compiled ROS call sequence → executed in the sim. It is module 2 + 5 of the VinePilot
proposal. Speech (Whisper) and vision (SteerViT) plug in later at the two ends.

## Goals

- Text instruction → validated mission → ROS call sequence, for the three challenge missions
  (map, monitor, precision spray) plus go home, stop, clarify and refuse.
- The LLM never writes ROS calls. It only fills the template; code does the rest.
- Every plan is checked before the robot moves; unsafe, out-of-scope or impossible requests are
  refused or answered with a question.
- A labelled instruction set and a script that reports KPI 1, KPI 3 and latency without the sim.
- The compiled sequence matches the organizers' mission recipes (KPI 2 compares against them).
- Execution of a compiled plan in the Leonardo sim, and a text box on the live page to try it.

## Non-goals (this slice)

- Speech input, SteerViT, fine-tuning (QLoRA) of the planner, the physical robot.
- Appearance-based targets ("the ripe bunch"): the template gets a `description` field that is
  recorded but not resolved until SteerViT exists; the validator answers with a clarification.
- Improving mapping recall.

## Anti-goals

- The LLM inventing state (IDs, poses) or emitting robot commands directly.
- Using the simulator ground truth (`grapes_ground_truth.json`) anywhere in planning or execution.
  It stays evaluation-only.
- The robot moving on a plan that did not pass the checks.

## Constraints

- Leonardo: login nodes have internet (model download), compute nodes do not. A100 64 GB nodes,
  Python 3.11 module, CUDA 12.x. Heavy files under `$HEAVY` (`/leonardo_work/AIBST_AGROROBT/$USER`),
  recorded in `docs/ANVME_RECORD.md`.
- The sim container has Python 3.8 + ROS Noetic and no extra packages. Code that runs in it
  (checks, converter, executor) must be **standard-library only, Python 3.8 compatible**.
- One GPU job runs sim + YOLO + LLM together; Qwen3.5-9B is ~19 GB in bf16.
- Latency target: median ≤ 5 s from text to compiled plan.

## Approaches considered

1. **Local open-weight LLM on the A100, output constrained to a JSON schema** (chosen).
   Matches the proposal (open-weight, constrained decoding), ~1–2 s per plan, no external service.
   Cost: one-time vLLM + weights setup.
2. **Hosted API (Claude / GPT) with tool calling.** Fastest to build, strong out of the box, but
   contradicts the proposal's open-weight story and makes the demo depend on an outside service.
   Kept as a possible comparison only.
3. **Hand-written rules, no LLM.** Deterministic but brittle to paraphrase, and the challenge names
   rule-based programming as the baseline to beat. Possibly built later as that baseline.

Model: **Qwen3.5-9B** (Apache 2.0, 9.65B, image-text-to-text, Feb 2026), thinking mode off.
A European model (Mistral-7B-Instruct-v0.3) is run on the same test set as a comparison row for
the report. The model is a config value.

## Design

### Architecture

```
text ──► planner client ──HTTP──► vLLM server (Qwen3.5-9B, JSON-schema-constrained)
              │  (stdlib, py3.8)          (venv, py3.11, GPU)
              ▼
         mission template (JSON) ──► checks ──► converter ──► ROS call sequence (JSON)
                                       │                          │
                                       ▼                          ▼
                              clarify / refuse text        executor (in sim container, rospy)
```

Only the vLLM server lives in its own venv. Everything else is one stdlib-only package,
`src/vinepilot/`, importable both on the host and inside the container.

### Mission template (what the LLM fills)

```json
{"missions": [
   {"intent": "map | monitor | spray | go_home | stop | clarify | refuse",
    "targets": {"ids": [12], "rows": [2], "all": false, "description": null},
    "return_home": true}
 ],
 "question": null,
 "reason": null}
```

- `missions` is a list (1–3) so "map the vineyard and then photograph row 2" decomposes.
- `targets.ids` are **IDs in the current mapping JSON**. That is the organizers' convention: their
  `randomizer.sh` picks an `id` from `test_mapping.json`.
- `targets.rows`: rows 1–3, numbered across the map from high y to low y (row 1 = grape map
  y 6.1 and 4.9, row 2 = 3.1 and 1.9, row 3 = 0.1 and −1.1). A row means both its sides.
- `targets.description`: free text for appearance-based targets; not resolved in this slice.
- `question` is set only with intent `clarify`, `reason` only with `refuse`.
- The schema is a JSON Schema dict in `vinepilot/schema.py`, passed to vLLM as structured output.

### Prompt

System prompt: role, the template, field rules, vineyard facts (3 rows × 2 sides × 45 grapes,
what each mission does), refusal rules (anything not about this robot and vineyard; unsafe
actions such as driving outside the vineyard, spraying people, disabling safety), and 10–15 worked
examples. User message: the instruction plus live context (number of map entries, ID range,
whether a map exists). Temperature 0, thinking off.

### Checks (deterministic, `vinepilot/checks.py`)

In order; the first failure decides the outcome.

1. Template is well-formed (types, allowed values, field combinations).
2. Out of scope / unsafe → `refuse` with the reason (passed through from the LLM, or ours).
3. `monitor` / `spray` need a map: no mapping JSON or an empty one → clarify ("there is no map
   yet; run mapping first?").
4. Every ID exists in the map; unknown IDs → clarify, listing the valid range.
5. Every selected grape has a reachable goal pose (same rule as `mission.target_pose`: its
   `robot_pose`, or one derived from `grape_pose`); none → refuse that grape with the reason.
6. Goal poses lie inside the vineyard geofence (map frame x ∈ [−13.5, −1.5], y ∈ [−2.5, 7.5]).
7. `description` set and no IDs/rows → clarify (appearance targets need the vision module).
8. `spray` on more than 5 grapes → needs confirmation (returned as a question).
9. `monitor` / `spray` with no targets at all → clarify which grapes.

Output: `ok` + resolved missions (concrete entry list), or `clarify` / `refuse` + text.

### Converter (`vinepilot/compile.py`)

Expands resolved missions into the organizers' recipes:

- **map:** `perception mapping` → `routine HOMING` → `routine MAP` → `store_map` →
  (`routine BASE_HOME` if return_home).
- **monitor:** `perception navigation` → per grape: `goal <pose>` → `routine NAV` →
  `routine APPROACH` → `capture <id>` → finally `routine BASE_HOME` if return_home.
- **spray:** `perception navigation` → per grape: `goal` → `routine NAV` → `routine SPRAY` →
  `capture <id>` → `routine BASE_HOME` if return_home.
- **go_home:** `routine BASE_HOME`. **stop:** `stop` (RoutineExit + cancelGoal, only while a
  routine is running).

Each step is `{"op": ..., ...}` JSON. The converter also writes a short plain-language plan
("Drive to grape 12 in row 2, spray it, return to base") for transparency.

### Executor (`vinepilot/execute.py`, runs in the container)

Runs a step list with rospy: `routine` via `routine.run`, `goal` via the continuous pose
publisher from `mission.py`, `capture` via the frame logic in `mission.py` (moved into importable
functions), `perception` by starting/stopping `mapping.launch` / `navigation.launch`, `store_map`
via the `store_crop_map` service. Stops at the first failed step and reports it. Writes a
per-step log (JSONL) with wall and sim times (KPI 5).

### Interfaces

Two commands (updated 30 Nov 2026 to what was built; there is no `--execute` flag):

- Plan: `python3 -m vinepilot "spray grape 12" --map <json> --url <server>/v1 [--json]` prints the
  status, check message (including skipped grapes and why), plain plan and step list; `--json` prints
  the full result (template, check, plan) to save as a plan file. Runs anywhere (stdlib only).
- Run: `python3 -m vinepilot.execute <plan.json> --map <json> --out <dir> [--yes] [--clear-stop]
  [--dry-run]` runs a saved plan in the simulator container. It refuses clarify / refuse / error plans,
  and `confirm` plans without `--yes`. Stop: Ctrl-C (its own SIGINT/SIGTERM handler stops the robot)
  or the page's Stop; both set the shared stop flag (rosparam `/vinepilot/stop`), which every executor
  checks before each step and which `--clear-stop` (or the page's Run) clears.
- Live page: a text box on `live_view.py` that shows the plan and asks for confirmation before
  executing (it runs `vinepilot.execute` as a subprocess).

### Evaluation

- `src/eval/planner_instructions.jsonl`: ~150 instructions with gold template fields. Each core mission
  instance has 3–5 paraphrases (KPI 3), plus multi-mission, clarify and refuse cases.
  A `group` field ties paraphrases together.
- `src/eval/run_planner_eval.py`: KPI 1 = share with intent and all target fields equal to gold; KPI 3 = share
  of paraphrase groups where every variant is correct (and the mean per-variant rate); latency
  median and p95; per-category breakdown; writes `results/<run>/metrics.json`.
- Caveat for the report: the first set is written by us (Claude-drafted, human-checked);
  instructions from other people should be added before the mid-term.
- Unit tests for checks and converter (stdlib `unittest`, no LLM, run anywhere).

### Code layout

```
src/vinepilot/
  __init__.py, __main__.py   CLI
  schema.py                  template JSON Schema + dataclass-free helpers
  vineyard.py                rows, geofence, goal-pose rule (moved from mission.py)
  prompt.py                  system prompt + examples
  llm.py                     OpenAI-compatible HTTP client (urllib), timing
  checks.py, compile.py      deterministic layers
  execute.py                 rospy executor (container only)
src/vinepilot/tests/         unittest
src/eval/planner_instructions.jsonl, src/eval/run_planner_eval.py
scripts/cluster/planner_server.sbatch  (vLLM server job, also usable inside sim_live)
```

## Left to the builder

- Exact prompt wording and examples, tuned against the eval set (without overfitting: keep a
  held-out third of the paraphrase groups).
- vLLM version and flags needed for Qwen3.5 (`Qwen3_5ForConditionalGeneration`) and how to turn
  thinking off (chat-template flag).
- How the executor starts the perception launches (subprocess roslaunch vs. a helper in
  `sim_live.sbatch`).

## Calls made without asking (check these)

- "Grape N" = entry N of the current mapping JSON.
- Row numbering 1–3 from high map y to low.
- Spray on more than 5 grapes asks for confirmation.
- Geofence bounds above (from the grape layout plus corridor margin).
- A plan that maps first and then monitors/sprays ("map, then photograph row 2") cannot know entry
  IDs in advance: after a `map` mission, later missions may only use rows or "all", and their
  grape list is resolved by the executor (a `resolve` step) after the new map is stored. IDs in
  such a plan → clarify.
- The map the planner reads is a CLI/config path (`--map`); in the live job it is the job's
  `crop_map_db/test_mapping.json`.
