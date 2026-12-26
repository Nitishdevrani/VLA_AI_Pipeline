# Text-to-Action Planner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a text instruction into a checked ROS call sequence for the Frasky robot and run it in the Leonardo simulator.

**Architecture:** Qwen3.5-9B served by vLLM fills a JSON mission template (schema-constrained). A stdlib-only package `src/vinepilot/` checks the template against the current mapping JSON, compiles it into the organizers' routine recipes, and (inside the sim container) executes the steps with rospy. An eval script scores intent accuracy, paraphrase robustness and latency without the simulator.

**Tech Stack:** Python 3.8-compatible stdlib (urllib, json, unittest) for `vinepilot`; vLLM (Python 3.11 venv) for serving; ROS Noetic rospy in the sim container; Slurm + Singularity on Leonardo.

**Spec:** `docs/superpowers/specs/2026-11-29-text-planner-design.md`

## Global Constraints

- `src/vinepilot/` (everything except `execute.py`) imports only the standard library and must run on Python 3.8 (sim container) and 3.11 (host, `module load python/3.11.7`). No f-string `=` specifiers, no `match`, no `list[int]` annotations at runtime.
- `execute.py` may import rospy, cv2, numpy and `src/frasky_mission/*` (container only).
- Tests: stdlib `unittest`, run with `python3 -m unittest discover -s src/vinepilot/tests -t src` on the host (Python 3.11) **and** in the container (Python 3.8) before each commit.
- Heavy files (venv, weights) go under `$HEAVY` (`/leonardo_work/AIBST_AGROROBT/$USER`) and get a row in `docs/ANVME_RECORD.md`. Run `source scripts/env.sh` first.
- `docs/source/simulator/grapes_ground_truth.json` is never read by `vinepilot` (eval scripts only).
- Model: `Qwen/Qwen3.5-9B`, thinking off, temperature 0. Comparison model: `mistralai/Mistral-7B-Instruct-v0.3`.
- Median latency target: ≤ 5 s from text to compiled plan.
- Commits only after the user has agreed to commit; otherwise leave changes staged-free in the working tree and list them.

## Review Focus

1. **An empty or missing mapping JSON** (`[]`, file absent, the live job before MAP): monitor/spray must clarify, not crash. → test in Task 3.
2. **The LLM returns invalid or truncated JSON, or the server is down/slow**: the planner returns status `error` with a message, never raises into the CLI or the live page. → test in Task 6.
3. **Duplicate or unordered IDs** ("spray grapes 12, 12 and 3"): de-duplicated, kept in the user's order. → test in Task 3.
4. **Entries whose `robot_pose` and `grape_pose` are both zero** (the estimator leaves some): that grape is reported as unreachable, the others still run. → test in Task 1 and 3.
5. **A "stop" while nothing runs**: calling RoutineExit while idle aborts the *next* routine (CHALLENGE.md §3), so `stop` compiles to cancelGoal only when idle. → test in Task 4 (compile output depends on a `robot_busy` flag).

---

### Task 1: Vineyard geometry module

Moves the goal-pose rule out of `mission.py` so the checks can use it without ROS, and fixes `mission.py`: `start()`/`stop()` currently sit inside `RobotPose` while `main()` calls `frames.start()` on `FrameKeeper` (AttributeError on the first APPROACH).

**Files:**
- Create: `src/vinepilot/__init__.py` (empty), `src/vinepilot/vineyard.py`
- Modify: `src/frasky_mission/mission.py` (import `goal_pose`, `FACE_POSE` from vineyard; move `start`/`stop` into `FrameKeeper`)
- Test: `src/vinepilot/tests/__init__.py`, `src/vinepilot/tests/test_vineyard.py`

**Interfaces:**
- Produces:
  - `FACE_POSE: dict` (same values as today in mission.py)
  - `GEOFENCE = (-13.5, -1.5, -2.5, 7.5)` as (x_min, x_max, y_min, y_max), map frame
  - `goal_pose(entry: dict) -> tuple | None` → `(x, y, qz, qw, how)`, `how` in `"robot_pose" | "from_grape_pose"`; `None` when both poses are all-zero
  - `grape_y(entry: dict) -> float | None`: grape_pose y if non-zero, else robot y − 0.9 when the robot faces +x (cos yaw > 0), robot y + 0.9 when it faces −x; `None` if both zero
  - `row_of(entry: dict) -> int | None`: 1 if grape_y > 4.0, 2 if 1.0 < grape_y ≤ 4.0, 3 if ≤ 1.0
  - `in_geofence(x: float, y: float) -> bool`
  - `load_map(path: str) -> list`: `[]` when the file is missing or empty

- [ ] **Step 1: Write the failing tests** in `test_vineyard.py`, using the first entry of `results/20261124_0209_laptop_map/test_mapping.json` as a fixture (copy its dict into the test):
  - `goal_pose(entry1)` returns `how == "robot_pose"` and x ≈ −2.5507, y ≈ 1.0818 (3 dp)
  - an entry with zero robot_pose and grape y 4.9 → `how == "from_grape_pose"`, y ≈ 4.22, qz ≈ 1.0, qw ≈ 0.0 (yaw π)
  - an entry with both poses zero → `goal_pose(...) is None`, `row_of(...) is None`
  - `row_of` with grape y 6.1, 3.1, −1.1 → 1, 2, 3; zero grape pose, robot y 4.22 facing +x → 2; facing −x → 1
  - `in_geofence(-7.0, 2.0)` True, `in_geofence(0.0, 2.0)` False
  - `load_map("/nonexistent")` → `[]`; a temp file containing `[]` → `[]`
- [ ] **Step 2: Run and see them fail**: `python3 -m unittest discover -s src/vinepilot/tests -t src` → ImportError on `vinepilot.vineyard`.
- [ ] **Step 3: Implement `vineyard.py`** with the interfaces above (copy `FACE_POSE`, `is_zero`, `target_pose` logic from mission.py lines 45–63).
- [ ] **Step 4: Update `mission.py`**: `sys.path` insert of `src/` (same pattern it uses for `routine`), `from vinepilot.vineyard import goal_pose, FACE_POSE`; `target_pose` becomes a thin call of `goal_pose`; move `start`/`stop` from `RobotPose` into `FrameKeeper`. Check: `python3 -c "import ast; ..."` lists `FrameKeeper ['__init__','_img','_ee','start','stop']`.
- [ ] **Step 5: Run tests on host and in the container** (`singularity exec ... python3 -m unittest discover ...` with `-B $PWD:/p`) → all pass.
- [ ] **Step 6: Commit** `vinepilot: vineyard geometry; mission.py: fix FrameKeeper start/stop`.

### Task 2: Mission template schema

**Files:**
- Create: `src/vinepilot/schema.py`
- Test: `src/vinepilot/tests/test_schema.py`

**Interfaces:**
- Produces:
  - `INTENTS = ("map", "monitor", "spray", "go_home", "stop", "clarify", "refuse")`
  - `TEMPLATE_SCHEMA: dict`: JSON Schema of the spec's template (`missions` 1–3 items; each `intent` enum, `targets` {`ids` int array, `rows` int array items 1–3, `all` bool, `description` string|null}, `return_home` bool; top-level `question`, `reason` string|null). `additionalProperties: false` everywhere.
  - `validate_template(t: dict) -> list`: list of error strings, empty when valid. Checks the schema rules by hand (no jsonschema package) plus: `clarify` needs `question`; `refuse` needs `reason`; `clarify`/`refuse` must be the only mission.

- [ ] **Step 1: Failing tests**: a valid spray template → `[]`; unknown intent, `rows: [4]`, extra key, 4 missions, `clarify` without `question`, `refuse` mixed with `map` → each returns a non-empty list naming the field.
- [ ] **Step 2: Run, see ImportError.**
- [ ] **Step 3: Implement `schema.py`.**
- [ ] **Step 4: Tests pass on host and container.**
- [ ] **Step 5: Commit** `vinepilot: mission template schema`.

### Task 3: Checks

**Files:**
- Create: `src/vinepilot/checks.py`
- Test: `src/vinepilot/tests/test_checks.py` (fixture: a small hand-made map of ~8 entries covering rows 1–3, one both-zero entry, one outside the geofence)

**Interfaces:**
- Consumes: `validate_template`, `goal_pose`, `row_of`, `in_geofence`.
- Produces: `check(template: dict, entries: list) -> dict` with
  `{"status": "ok"|"clarify"|"refuse"|"confirm"|"error", "message": str, "missions": [ResolvedMission], "skipped": [{"id": int, "reason": str}]}` where `ResolvedMission = {"intent": str, "entries": list | None, "rows": list, "all": bool, "return_home": bool}`; `entries is None` means "resolve after mapping" (deferred).
  `MAX_SPRAY_NO_CONFIRM = 5`.

Rules, in the spec's order (spec §Checks 1–9, plus the deferred-resolution call): schema errors → `error`; `refuse` → `refuse` with its reason; `clarify` → `clarify` with its question; monitor/spray without a map and without an earlier `map` mission → clarify "There is no map yet. Run mapping first?"; IDs after a `map` mission in the same plan → clarify; unknown IDs → clarify listing the valid ID range; unreachable or out-of-geofence grapes go to `skipped` (all skipped → refuse); `description` without ids/rows/all → clarify "I can't pick grapes by appearance yet; give a grape number or a row."; spray > 5 grapes → `confirm` with the count; monitor/spray with no targets → clarify "Which grapes?". IDs are de-duplicated keeping first occurrence.

- [ ] **Step 1: Failing tests**, one per rule, plus: empty map `[]` + "monitor all" → clarify; `[12, 12, 3]` → entries ids `[12, 3]`; map + monitor row 2 → status ok, second mission `entries is None`, `rows == [2]`; monitor rows [2] on the fixture → only row-2 entries in file order; both-zero entry in `ids` → in `skipped`, rest ok.
- [ ] **Step 2: Run, fail.**
- [ ] **Step 3: Implement `check`.**
- [ ] **Step 4: Pass on host and container.**
- [ ] **Step 5: Commit** `vinepilot: deterministic plan checks`.

### Task 4: Compiler

**Files:**
- Create: `src/vinepilot/compile.py`
- Test: `src/vinepilot/tests/test_compile.py`

**Interfaces:**
- Consumes: `ResolvedMission` from Task 3, `goal_pose`.
- Produces: `compile_plan(missions: list, robot_busy: bool = False) -> dict` → `{"steps": [Step], "summary": str}`. Step ops (all dicts with `"op"`):
  `{"op":"perception","mode":"mapping"|"navigation"}`, `{"op":"routine","name":str}`,
  `{"op":"goal","grape_id":int,"x":float,"y":float,"qz":float,"qw":float}`, `{"op":"capture","grape_id":int,"action":str}`,
  `{"op":"store_map"}`, `{"op":"resolve_and_run","action":"APPROACH"|"SPRAY","rows":list,"all":bool}`,
  `{"op":"stop","exit_routine":bool}`.
  A perception step is emitted only when the mode changes. `BASE_HOME` once at the end of each mission with `return_home` true (not per grape).

- [ ] **Step 1: Failing tests** asserting the exact op sequences of the spec's recipes:
  - map → `perception mapping, routine HOMING, routine MAP, store_map, routine BASE_HOME`
  - spray ids [12] → `perception navigation, goal 12, routine NAV, routine SPRAY, capture 12, routine BASE_HOME`
  - monitor two grapes, return_home false → no BASE_HOME, one perception step
  - map then monitor row 2 → `... store_map, perception navigation, resolve_and_run APPROACH rows [2]`
  - `stop` with robot_busy False → `{"op":"stop","exit_routine":False}`; True → `exit_routine: True`
  - summary for spray [12] contains "grape 12" and "spray"
- [ ] **Step 2: Run, fail.**
- [ ] **Step 3: Implement `compile_plan`.**
- [ ] **Step 4: Pass on host and container.**
- [ ] **Step 5: Commit** `vinepilot: compile missions to routine recipes`.

### Task 5: vLLM server with Qwen3.5-9B on Leonardo

**Files:**
- Create: `scripts/cluster/setup_planner_env.sh`, `scripts/cluster/planner_server.sbatch`
- Modify: `docs/ANVME_RECORD.md` (venv + weights rows), `docs/LEONARDO_SETUP.md` (how to start the planner)

**Interfaces:**
- Produces: an OpenAI-compatible server at `http://<node>:<port>/v1`, endpoint written to `$HEAVY/experiments/planner_<jobid>/endpoint` as `host port model`. Served model name `qwen3.5-9b`.

- [ ] **Step 1: `setup_planner_env.sh`** (login node): `module load python/3.11.7 cuda/12.6`; venv at `$HEAVY/envs/vllm`; `pip install vllm` (latest); check `python -c "from vllm.model_executor.models.registry import ModelRegistry; print('Qwen3_5ForConditionalGeneration' in ModelRegistry.get_supported_archs())"` prints True — if False, pin the newest vLLM release that lists it; `hf download Qwen/Qwen3.5-9B --local-dir $HEAVY/checkpoints/Qwen3.5-9B` and the Mistral model likewise. The script exits non-zero on any failure.
- [ ] **Step 2: Run it**; expected: True printed, two weight folders (~19 GB and ~15 GB).
- [ ] **Step 3: `planner_server.sbatch`**: `boost_usr_prod`, 1 GPU, 8 CPUs, 1 h default, `HF_HUB_OFFLINE=1`; `vllm serve $HEAVY/checkpoints/${MODEL_DIR:-Qwen3.5-9B} --served-model-name ${SERVED:-qwen3.5-9b} --port $((8000 + SLURM_JOB_ID % 1000 + 500)) --max-model-len 8192 --gpu-memory-utilization ${GPU_UTIL:-0.35}`; waits for `/v1/models`, writes the endpoint file.
- [ ] **Step 4: Smoke test** from the login node: `curl` a chat completion with `response_format: {"type":"json_schema", ...}` (a 2-field schema) and `chat_template_kwargs: {"enable_thinking": false}` → valid JSON body, `time` under 2 s for the second request. Record the command and timing in `docs/LEONARDO_SETUP.md`.
- [ ] **Step 5: Commit** `cluster: vLLM planner server for Qwen3.5-9B`.

### Task 6: Prompt, LLM client and planner entry point

**Files:**
- Create: `src/vinepilot/prompt.py`, `src/vinepilot/llm.py`, `src/vinepilot/planner.py`, `src/vinepilot/__main__.py`
- Test: `src/vinepilot/tests/test_planner.py` (a stub OpenAI server on `127.0.0.1:0` with `http.server`, returning canned bodies)

**Interfaces:**
- Consumes: `TEMPLATE_SCHEMA`, `check`, `compile_plan`, `load_map`.
- Produces:
  - `prompt.build_messages(instruction: str, context: dict) -> list` — context keys `n_entries`, `id_min`, `id_max`, `has_map`.
  - `llm.chat(messages: list, schema: dict, base_url: str, model: str, timeout: float = 30.0) -> str` (raw JSON text); raises `llm.LLMError` on HTTP/timeout errors. Request body: `temperature 0`, `response_format {"type":"json_schema","json_schema":{"name":"mission","schema":schema}}`, `chat_template_kwargs {"enable_thinking": false}`.
  - `planner.plan(instruction: str, entries: list, base_url: str, model: str, robot_busy: bool = False) -> dict` → `{"instruction", "template", "check", "plan", "status", "message", "latency_s"}`; `status` is check's status, or `"error"` for LLM errors / unparsable JSON (never raises).
  - CLI: `python3 -m vinepilot "TEXT" --map PATH --url URL [--model NAME] [--json]` prints status, message, summary and steps (or the dict with `--json`).
- [ ] **Step 1: Failing tests** with the stub: canned valid spray template → status ok, plan steps start with `perception`; stub returns `{"missions": [` (truncated) → status error; stub not listening (closed port) → status error with "planner server" in the message; latency_s > 0.
- [ ] **Step 2: Run, fail.**
- [ ] **Step 3: Implement.** Prompt content per spec §Prompt: role, template fields, row numbering (row 1 = high y side), grape number = map entry ID, refusal rules, 12 worked examples covering each intent, a multi-mission case, a clarify and a refuse. Examples must not reuse sentences from the eval set (Task 7).
- [ ] **Step 4: Pass on host and container.**
- [ ] **Step 5: Live check** against the Task 5 server: `python3 -m vinepilot "spray grape 12" --map results/20261124_0209_laptop_map/test_mapping.json --url http://<node>:<port>/v1` → status ok, SPRAY recipe, latency printed.
- [ ] **Step 6: Commit** `vinepilot: prompt, LLM client, planner CLI`.

### Task 7: Instruction set and KPI evaluation

**Files:**
- Create: `src/eval/planner_instructions.jsonl`, `src/eval/run_planner_eval.py`
- Create: `results/<YYYYMMDD_HHMM>_planner_eval_qwen/metrics.json` and `NOTES.md` (via `scripts/new_experiment.sh`), same for mistral

**Interfaces:**
- Consumes: `planner.plan`.
- Produces: JSONL lines `{"id": str, "group": str, "split": "dev"|"test", "text": str, "gold": {"missions": [{"intent": str, "ids": list, "rows": list, "all": bool}], "status": str}}`; about 150 lines: 3 missions × several parameter values × 3–5 paraphrases, plus multi-mission, go_home, stop, clarify (unknown ID, appearance only, no target) and refuse (off-topic, unsafe) groups. One third of groups `split: "test"`, never looked at while tuning the prompt.
  `run_planner_eval.py --url URL --model NAME --map PATH --out DIR [--split test]` writes `metrics.json`: `kpi1_intent_acc` (intents in order + ids set + rows set + all flag equal gold), `kpi3_group_all_correct`, `kpi3_mean_variant_acc`, `status_acc`, `latency_median_s`, `latency_p95_s`, per-category accuracy, and a `failures` list.
- [ ] **Step 1: Write the instruction set** (Claude-drafted; mark `"source": "claude-draft"` in each line for the report caveat).
- [ ] **Step 2: Unit-test the scorer** in `src/vinepilot/tests/test_eval_score.py` with two hand-made predictions (one right, one with a wrong row) → kpi1 = 0.5, the failing id listed. Run, fail, implement `score(gold_lines, predictions) -> dict` in `run_planner_eval.py`, pass.
- [ ] **Step 3: Run on dev split** with Qwen; tune the prompt on dev failures only.
- [ ] **Step 4: Run on test split** with Qwen and Mistral; record both metrics files and a NOTES.md with the numbers against KPI targets (≥ 90 %, ≥ 85 %, median ≤ 5 s).
- [ ] **Step 5: Commit** `eval: planner instruction set and KPI scoring`.

### Task 8: Executor in the simulator

**Files:**
- Create: `src/vinepilot/execute.py`
- Modify: `scripts/cluster/sim_live.sbatch` (`PLANNER=1` starts the vLLM server in the same job with `GPU_UTIL=0.35`, writes its URL to `$OUT/planner_url`; mount `src/` at `/src` so `vinepilot` imports in the container)

**Interfaces:**
- Consumes: Step dicts from Task 4; `routine.run`, `StatusWatch`; `PosePublisher`, `FrameKeeper`, `composite`, `RobotPose` from mission.py; `vineyard.load_map`, `row_of`, `goal_pose`.
- Produces: `run_steps(steps: list, map_path: str, out_dir: str, timeout: float = 900) -> list` of per-step records `{"op", "ok", "wall_s", "sim_s", ...}` appended to `<out_dir>/execution.jsonl`; stops at the first failed routine except NAV failures inside a multi-grape loop (logged, loop continues, as mission.py does). `perception` starts `roslaunch frasky_detection <mode>.launch` as a subprocess (killing the other one first; mapping.launch gets SIGINT so the map DB flushes). `store_map` calls `/robot_frasky/frasky_detection/store_crop_map`. `resolve_and_run` reloads the map, filters by rows/all, expands to goal/NAV/action/capture. CLI: `python3 -m vinepilot.execute PLAN.json --map PATH --out DIR`.
- [ ] **Step 1: Dry-run test** (`src/vinepilot/tests/test_execute_dry.py`): `run_steps(..., dry_run=True)` with a fake backend object records the calls in order for a spray plan and for a `resolve_and_run` on the fixture map (rows [2] → only row-2 ids). Add `dry_run: bool = False, backend=None` to the signature for this.
- [ ] **Step 2: Run, fail; implement; pass in the container.**
- [ ] **Step 3: Sim run** in a `sim_live` job with `PLANNER=1`: `python3 -m vinepilot "go to grape 12 and spray it" --map /out/crop_map_db/<laptop map copy> --url $(cat /out/planner_url) --json > /out/plan.json`, then `python3 -m vinepilot.execute /out/plan.json ...`. Expected: NAV done, SPRAY done, `12.png` written, robot visibly spraying on the live page.
- [ ] **Step 4: Record** the run in `docs/ANVME_RECORD.md` (Experiments) and `results/<id>/NOTES.md`.
- [ ] **Step 5: Commit** `vinepilot: executor and sim integration`.

### Task 9: Instruction box on the live page

**Files:**
- Modify: `src/frasky_mission/live_view.py`

**Interfaces:**
- Consumes: `planner.plan`, `execute.run_steps`.
- Produces: page text box → `POST /plan?t=TOKEN` (body = instruction text) returns the planner dict as JSON and keeps it as the pending plan; page shows status, message, summary and steps; **Run** button → `POST /execute?t=TOKEN` runs the pending plan in a background thread (one at a time; 409 while running); `status.json` gains `"execution": {"step": k, "of": n, "op": ...}`. New args `--llm-url`, `--llm-model`, `--map`.
- [ ] **Step 1: Test** (`src/vinepilot/tests/test_live_plan.py` is not possible without ROS; instead verify by hand): in a live job, type "photograph grape 5", see the plan, press Run, watch NAV + APPROACH on the camera feed, `status.json` shows step progress; POST without token → 403; second Run while running → 409.
- [ ] **Step 2: Update `docs/LEONARDO_SETUP.md`** with the planner option and how to use the box.
- [ ] **Step 3: Commit** `live view: instruction box with plan preview and run`.
