# Running the Frasky simulator on Leonardo (CINECA)

Headless simulator on a Booster GPU node, with a live view of the robot camera in your laptop's browser.
Tested 29 Nov 2026 (job 65514131, Mesa rendering): camera about 19 Hz, real-time factor 0.90
(Alex managed 0.52), MAP started from the web page, feed stayed live for the whole check.

## What is where

| Thing | Path |
|-------|------|
| Heavy storage (`$HEAVY`) | `/leonardo_work/AIBST_AGROROBT/$USER` (1 TB group quota, not purged; `cindata`) |
| Simulator image | `$HEAVY/tools/containers/frasky_test.sif` |
| Xvfb + x11vnc (not in the image, not on Leonardo) | `$HEAVY/tools/xvfb/root`, bound in at `/opt/xvfb` |
| Organizers' files (compose, nav JSON, `my_pkgs`) | `$HEAVY/sim/Frasky_Vineyard_simulator` (project link `sim/`) |
| Per-run outputs and logs | `$HEAVY/experiments/live_<jobid>/` (project link `experiments/`) |

Container runtime is **SingularityPRO 4.3** (`singularity`). There is no Docker and no apptainer.
`scripts/env.sh` sets `$CONTAINER`, `$SIF`, `$HEAVY` and the Slurm account for whichever cluster you are on.
Login nodes kill processes after 10 min of CPU time, so anything heavy goes through Slurm.

## Watch the simulator live

On Leonardo:
```bash
cd ~/Project
sbatch scripts/cluster/sim_live.sbatch          # 2 h, 1 A100, 16 cores
squeue -u $USER                                  # wait for RUNNING, then about 1 min for the camera
scripts/cluster/live_tunnel.sh                   # prints the tunnel command and the URL
```

On your laptop, run the printed `ssh -N -L 8080:<node>:<port> ... <user>@login.leonardo.cineca.it`
(keep it open), then open `http://localhost:8080/?t=<token>`.

The page shows:
- the robot RGB camera (`/robot_frasky/camera/color/image_raw`), about 10 fps in the browser,
- the YOLO detection image (`/robot_frasky/detection_img`), only when started with `MAPPING=1`,
- sim time, routine running / idle, base state,
- buttons for HOMING, MAP, BASE_HOME, SPRAY, APPROACH, GRASP. They need the `t=` token in the URL,
  because compute nodes are shared. Only MAP, HOMING and BASE_HOME do something visible on their own:
  APPROACH, GRASP and SPRAY move the arm toward the grape in front of a robot already parked there
  (publish a grape's `robot_pose`, call NAV, then the action; `mission.py` does this). Calls made while
  another routine runs are ignored.

At spawn the camera shows only grey ground and sky: the robot faces away from the vineyard. Press
**MAP** to see it drive along the rows.

Options (pass with `sbatch --export=ALL,MAPPING=1 ...`):
- `MAPPING=1` also starts `mapping.launch` (YOLO on the GPU), so the detection feed fills.
  Tested in job 65528860: boxes drawn on the grape bunches during MAP; both feeds about 20 Hz while idle
  and about 9 Hz while MAP drives with YOLO running.
- `PLANNER=1` also starts the planner's vLLM server (Qwen3.5-9B) in the same job, on the host side
  (`scripts/cluster/vllm_serve.sh`, shared with `planner_server.sbatch`; `--gpu-memory-utilization 0.40`,
  port `8500 + jobid % 1000`). Ready after about 4-5 min (280 s in job 65553779); the URL is written to
  `$OUT/planner_url` (`http://<node>:<port>/v1`), the log to `$OUT/vllm.log`. Leave `MAPPING=1` off when the
  executor should start perception itself (it starts `navigation.launch` / `mapping.launch` as needed).
- `SEED_MAP=<file>` copies that mapping JSON to `$OUT/crop_map_db/test_mapping.json` at job start, so the
  planner box below works without running MAP first, e.g.
  `PLANNER=1 SEED_MAP=$PWD/results/20261124_0209_laptop_map/test_mapping.json sbatch --export=ALL scripts/cluster/sim_live.sbatch`.
- **Instruction box** (with `PLANNER=1`): the live page has a text field. Type e.g. `spray grape 12`, press
  **Plan**: the page shows status (ok / confirm / clarify / refuse / error), message, summary, the steps and
  the planning time. **Run** (labelled **Confirm and run** for `confirm` plans) starts the checked plan; clarify,
  refuse and error plans cannot be run. Grapes the checks cannot reach are named in the message with the
  reason ("Skipping grape 13: no usable pose."). Progress (step k of n, current op) is shown under the box and in
  `status.json` as `"execution"`; a finished run with grape steps says "k of n grapes done". One plan runs at a
  time (a second Run gets 409, and the routine buttons get 409 while a plan runs or stops). Until the model is up
  (about 5 min) Plan answers "planner not ready yet" (and never gets ready if the job was started without
  `PLANNER=1`). The map is re-read on every Plan, so a MAP run updates it.
  Each run is executed by `python3 -m vinepilot.execute` as a subprocess and keeps `plan.json`,
  `execution.jsonl`, `executor.log` and photos in `$OUT/runs/<timestamp>/`. Both `POST /plan` (body = text,
  max 500 characters) and `POST /execute?id=<plan id>[&confirm=1]` (only the latest plan can run) and `POST /stop` need the token, like `/routine`; always start live_view with `--token`. The red **Stop** button (or a typed "stop" plan, which is allowed while a plan runs) first sets the stop flag (rosparam `/vinepilot/stop`, see below), sends SIGINT/TERM/KILL to the running executor, then cancels the move_base goal and exits a running routine; it also runs when live_view exits, and works when idle. A stopped run shows as STOPPED. **Run** clears the flag (pressing Run is asking to move again). live_view options:
  `--llm-url`, `--llm-url-file` (default `/out/planner_url`), `--llm-model`, `--map`, `--runs-dir`.
- `GZCLIENT=1` runs the Gazebo GUI on the virtual display with x11vnc on `port+1`.
  **Broken for now:** gzclient dies with `BadWindow ... X_GLXVendorPrivate` on Xvfb
  (`vblank_mode=0`, `QT_XCB_GL_INTEGRATION=none` did not help). Candidate next try: the `Xdummy`
  X server that is also in `$HEAVY/tools/xvfb/root`.

Stop early with `scancel <jobid>`.

## One-time setup (already done for ndevrani, 29 Nov 2026)

1. **Data.** Download `ws_ai_boost-challenge_1.zip` from the Drive folder into `$HEAVY/downloads`.
   Extract `Grapes_Dataset.zip` with Python `zipfile`, not `unzip`: `unzip` 6.0 calls it a zip bomb
   (a false positive). Layout and checksums are in `docs/ANVME_RECORD.md`.
2. **Image.** `sbatch scripts/cluster/build_sif.sbatch` (about 45 min on `lrd_all_serial`).
   It goes OCI layout → sandbox → `chmod -R a+rwX home` → SIF. The chmod matters: the image has
   root-owned folders with mode 700/744 (`~/.gazebo` holds the vine models), and without fakeroot
   (user namespaces are off on Leonardo) we run as ourselves, so gzserver crashed with
   `Permission denied: ~/.gazebo/server-11345`.
3. **Xvfb.** Download the Ubuntu 20.04 packages missing from the image with apt inside the container,
   using private cache and list folders (no root needed), then unpack them with `dpkg-deb -x` into
   `$HEAVY/tools/xvfb/root`. `sim_live.sbatch` binds that folder in and points only Xvfb/x11vnc at its
   libraries (`/opt/xvfb/usr/lib/...` and `/opt/xvfb/lib/...`); the ROS processes keep the image's
   own `LD_LIBRARY_PATH`.

## Planner server (LLM)

Backend of the text-to-action planner: Qwen3.5-9B behind an OpenAI-compatible vLLM server.

- **Setup (once, done 29 Nov 2026):** `sbatch scripts/cluster/setup_planner_env.sh` (about 10 min on
  `lrd_all_serial`; it needs internet, and the login node kills anything over 10 min CPU). It builds
  `$HEAVY/envs/vllm` and downloads `Qwen3.5-9B` and `Mistral-7B-Instruct-v0.3` into `$HEAVY/checkpoints`.
  vLLM is **0.32.0+cu129** from the GitHub release wheel, with torch and torchcodec from the cu129 index:
  the PyPI wheels of 0.33+ are CUDA 13 and fail on Leonardo's driver ("driver too old", CUDA 12.2).
- Both scripts must be submitted from the repo root (they find `scripts/env.sh` through `SLURM_SUBMIT_DIR`).
- **Start:** `sbatch scripts/cluster/planner_server.sbatch` (add `--qos=boost_qos_dbg --time=00:30:00` for a test).
  Other model: `MODEL_DIR=Mistral-7B-Instruct-v0.3 SERVED=mistral-7b sbatch --export=ALL scripts/cluster/planner_server.sbatch`.
  Ready after about 3 min; the endpoint appears in `$HEAVY/experiments/planner_<jobid>/endpoint` as `host port model`.
  Command inside: `vllm serve $HEAVY/checkpoints/Qwen3.5-9B --served-model-name qwen3.5-9b --host 0.0.0.0 --port <8500+jobid%1000>
  --max-model-len 8192 --max-num-seqs 16 --gpu-memory-utilization 0.40 --language-model-only` (offline: `HF_HUB_OFFLINE=1`).
- **Why not the defaults:** 0.35 left no KV cache (model 16.7 GiB), so 0.40 (about 24.5 GiB used on the 64 GB A100, leaving
  about 40 GB for simulator + YOLO). `--max-num-seqs 16` is needed because the hybrid (Mamba-style) layers
  need one cache block per sequence (default 256 did not fit). `--language-model-only` skips the vision tower.
  `VLLM_USE_FLASHINFER_SAMPLER=0` is set because the flashinfer top-k kernel fails on this driver.
- **Planner eval** (KPI 1 / 3 and latency, no simulator), against a running server:
  `python3 src/eval/run_planner_eval.py --url http://<host>:<port>/v1 --model qwen3.5-9b --map results/20261124_0209_laptop_map/test_mapping.json --out results/<id> --split test`
  (host Python 3.11 module; results in `results/20261129_2353_planner_eval_qwen/`).
- **Thinking off:** send `"chat_template_kwargs": {"enable_thinking": false}` in the request body. Without it the
  reply is a long reasoning text; with it the content is the answer only (no `<think>` block).
- **Smoke test** (from the login node, `read H P M < $HEAVY/experiments/planner_<jobid>/endpoint`):

```
curl -s -w '\nTIME %{time_total}\n' http://$H:$P/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"qwen3.5-9b",
 "messages":[{"role":"user","content":"spray grape 12"}],"temperature":0,"max_tokens":128,
 "chat_template_kwargs":{"enable_thinking":false},
 "response_format":{"type":"json_schema","json_schema":{"name":"t","schema":{"type":"object","properties":{"intent":{"type":"string","enum":["map","spray"]},"id":{"type":"integer"}},"required":["intent","id"],"additionalProperties":false}}}}'
```

  Result (job 65549894): `{"intent": "spray", "id": 12}`; first request 1.23 s, next ones 0.22 and 0.23 s (login node to GPU node, 15 tokens).

## Run a text plan in the simulator

Planner and executor in one job (tested in job 65553779, results in `results/20261130_0023_sim_executor/`):

```bash
cd ~/Project
source scripts/env.sh                                                # sets $HEAVY, $EXP
PLANNER=1 sbatch --export=ALL scripts/cluster/sim_live.sbatch      # camera ~1 min, planner ~5 min
J=<jobid>; O=$HEAVY/experiments/live_$J
cp results/20261124_0209_laptop_map/test_mapping.json $O/crop_map_db/laptop_test_mapping.json   # a map
# 1. plan (text -> steps), in the container
srun --jobid=$J --overlap $O/inctr.sh 'python3 -m vinepilot "go to grape 12 and spray it" \
  --map /out/crop_map_db/laptop_test_mapping.json --url $(cat /out/planner_url) --json > /out/plan.json'
# 2. execute (add --dry-run to only print the calls; --yes for a plan whose status is "confirm").
#    -X and exec matter for Ctrl-C, see "Stopping a CLI run" below.
srun -X --jobid=$J --overlap $O/inctr.sh 'exec python3 -u -m vinepilot.execute /out/plan.json \
  --map /out/crop_map_db/laptop_test_mapping.json --out /out/exec'
```

- "grape N" means entry N of the mapping JSON (its `id`), not the green number sign seen in the camera.
- The executor runs a plan only if the planner's status is `ok`, or `confirm` with `--yes`; clarify / refuse /
  error plans and step lists with a goal outside the vineyard geofence are refused (exit 2) before anything moves.
- **Stopping a CLI run.** Press Ctrl-C once in the terminal of the `srun`, or use the page's Stop. Ctrl-C only
  reaches the executor with `srun -X` (without it the first Ctrl-C only prints the task status) and with `exec`
  in the command: otherwise it goes to the wrapper shell inside the container and the run goes on
  (job 65560787, `results/20261130_0146_final_fix_stop/`). The executor's own SIGINT/SIGTERM handler calls cancelGoal (and RoutineExit only while a routine runs,
  never when known idle), sets the stop flag, stops the perception launch it started and exits 3. Every executor
  checks the flag `/vinepilot/stop` before each step, so a Stop from the page also halts a CLI run before its next
  step (the page's Stop ends the running routine; the CLI run then records "stopped by stop flag" and exits 3).
- **Stop flag.** While it is set, a new CLI run refuses to start (exit 2, "the stop flag /vinepilot/stop is set").
  Clear it by adding `--clear-stop` to the execute command, or with
  `srun --jobid=$J --overlap $O/inctr.sh 'rosparam set /vinepilot/stop false'`. The page's Run clears it itself.
  A plan of stop steps only always runs. A stop step inside a longer plan ("stop, then go home") also halts the
  rest of that plan.

- `$OUT/inctr.sh` (written by the job) runs one command in the job's container with the ROS env and
  `src/` on `PYTHONPATH`; the srun step sees the GPU, so YOLO in the launches the executor starts runs on it.
- The executor writes `<out>/execution.jsonl` (one line per step: `ok`, `wall_s`, `sim_s`, extras),
  `routines.jsonl`, `<id>.png` + `frames/` per captured grape and `<mode>_launch.log`. Exit codes: 0 done,
  1 a step failed, 2 refused to start, 3 stopped (stop flag or signal). The last line says "k of n grapes done"
  when the plan had grape steps; a `resolve_and_run` record carries `grapes_done` / `grapes_total` and a note
  naming the grapes it skipped. It stops the perception launch it started at the end (SIGINT first).
- `stop` steps always call `/auto2ark/cancelGoal`. They call `/robot_frasky/RoutineExit` first only when a routine is running, or
  when the plan asks for it and the status is unknown; never when the robot is known to be idle (that would abort the next routine).
  A routine that times out is aborted the same way. After RoutineExit, the executor waits for `routine_status` to drop
  before cancelGoal, because a running NAV re-sends its goal every second and would undo an early cancel (job 65555308).
  Each service is tried on its own, so cancelGoal is called even if RoutineExit fails. A stop step is ok only if every call
  succeeded and the routine went idle.
- A `perception` step fails if the same launch is already running but was not started by the executor (for example `MAPPING=1`).
- Do not `pkill -f` inside the job: the pattern also matches your own `srun ... inctr.sh '...'` step.

## Gotchas

- Rendering must be Mesa: `--nv` makes libglvnd pick NVIDIA's GLX, which crashed gzserver on some nodes
  (`X_GLXCreateContext BadValue`). The job sets `__GLX_VENDOR_LIBRARY_NAME=mesa`; CUDA still sees the GPU.

- A plain `-B dir:/tmp/.X11-unix` fails, since that folder does not exist in the read-only image.
  The job binds a per-job folder over all of `/tmp` instead, so every container process shares the X socket.
- The image's `/etc/hosts` is empty once site bind paths are off, so the job writes its own.
- `crop_map_db` saves a timestamped copy to `crop_map_db/time/` on every store, and the image has no such
  folder. Without it every store logs `No such file or directory` (job 65528860); the job now creates it.
- A separately started `gzclient` does not get `frasky_simulation/worlds/vine_models` on its model path
  (the launch file adds it only for gzserver). Set `GAZEBO_MODEL_PATH` yourself.
- `scripts/cluster/restart_gzclient.sh <jobid>` (run through `srun --jobid=<jobid> --overlap`)
  restarts the GUI in a running job. **Do not use it on a run you care about:** in job 65507207 the
  crashing gzclient froze gzserver's ROS side (`/clock` and the camera stopped while physics went on).
