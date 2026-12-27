# anvme Storage & Experiment Record

The record of everything this project keeps on the anvme workspace. The project
folder (`~/AI_Boost`) holds only code, configs, results and docs. Anything large
lives on anvme and is linked in.

> ⚠️ **anvme is NOT backed up and the workspace expires.** Extend it before the
> expiry date with `ws_extend ai_boost 90` (10 extensions left). Copy final results
> and small key artifacts back into `results/` or `submission/`.

## Workspace

| Field | Value |
|-------|-------|
| Workspace ID | `ai_boost` |
| Path | `/anvme/workspace/v115be23-ai_boost` |
| Cluster | Alex (NHR@FAU), filesystem `anvme` |
| Created | 2026-11-22 |
| Expires | **2027-02-20** (90 days, extendable) |
| Find it | `ws_find ai_boost` |
| Extend | `ws_extend ai_boost 90` |

## Layout

| anvme path | Symlink in project | Purpose |
|------------|--------------------|---------|
| `data/raw` | `data/raw` | Original challenge dataset, never modified |
| `data/processed` | `data/processed` | Preprocessed / converted data |
| `data/external` | `data/external` | Extra third-party datasets |
| `ros_ws/{src,build,install,log}` | `ros_ws/` | ROS (colcon) workspace |
| `sim/{models,worlds,maps}` | `sim/` | Gazebo models, worlds, maps |
| `rosbags/` | `rosbags/` | Recorded / provided rosbags |
| `tools/third_party` | `tools/` | Cloned external repos and tools |
| `tools/containers` | `tools/` | Apptainer/Singularity images (ROS, Gazebo) |
| `envs/` | `envs/` | conda / venv environments |
| `checkpoints/` | `checkpoints/` | Model weights |
| `experiments/<id>/` | `experiments/` | Per-run logs, outputs, bags, checkpoints |
| `downloads/` | — | Raw downloaded archives (zips) before extraction |
| `cache/` | — | pip / HF / torch / apptainer / ROS log caches (set by `scripts/env.sh`) |

## Files & Datasets Inventory

Add a row whenever something heavy is placed on anvme.

| Item | anvme path | Source / origin | Size | Added | Notes |
|------|-----------|-----------------|------|-------|-------|
| _example: challenge dataset v1_ | `data/raw/...` | _URL / organizer_ | _GB_ | _YYYY-MM-DD_ | _checksum, format_ |
| Challenge bundle (Drive) | `downloads/ws_ai_boost-challenge_1.zip` | Google Drive `AIBoost` folder (organizer bundle) | 14.1 GB | 2026-11-22 | sha256 `9991472d…75591593`. Contents moved out (see below) |
| Grapes dataset zip | `downloads/Grapes_Dataset.zip` | from bundle | 4.95 GB | 2026-11-22 | sha256 `4b262a8f…7ccec4a56` |
| Grapes dataset (unzipped) | `data/raw/Grapes_Dataset/` | from Grapes_Dataset.zip | 4.8 GB | 2026-11-22 | **10,905 imgs** (README says 11,007) + 10,907 YOLO txt. wgsid 300, AI4A 247, wGrape 247, without_Bunches **102** (README says 204), grapevine 10,009 (10,010 labels). Do not modify |
| Frasky simulator folder | `sim/Frasky_Vineyard_simulator/` | from bundle | 9.1 GB | 2026-11-22 | compose.yaml, start_sim.sh, nav/mapping JSONs, my_pkgs/. Small files copied to `docs/source/simulator/` |
| Frasky Docker image | `sim/Frasky_Vineyard_simulator/frasky_test.tar.gz` | from bundle | 9.1 GB | 2026-11-22 | sha256 `4119d460…79076d7`. linux/amd64, ROS Noetic |
| Frasky Apptainer image | `tools/containers/frasky_test.sif` | gunzip → untar OCI layout → `apptainer build … oci://<dir>` (docker-archive/oci-archive readers fail on this Docker-25+ save) | 8.96 GB | 2026-11-22 | Run with `--no-mount home,bind-paths --no-home`, because host /home hides the container's /home/frasky_ws_container |
| Sim files extracted from image | `sim/extracted/` | copied out of the SIF | <1 MB | 2026-11-22 | vineyard.world, keepout yaml, label generator, `grapes_ground_truth.json` (270 grapes, world and map frame) |
| doctools venv (PyMuPDF 1.26.5) | `envs/doctools` | pip | ~60 MB | 2026-11-22 | PDF extraction + gdown 5.2.2 for Drive downloads |

## Leonardo (CINECA) copy

On Leonardo there is no anvme. Heavy data lives in the project work area
`/leonardo_work/AIBST_AGROROBT/ndevrani` (1 TB group quota, not purged; check with `cindata`),
with the same layout as above. The project symlinks `data/` and `sim/` point there.

| Item | Path (under `/leonardo_work/AIBST_AGROROBT/ndevrani`) | Source | Size | Added | Notes |
|------|------|--------|------|-------|-------|
| Challenge bundle | `downloads/ws_ai_boost-challenge_1.zip` | Google Drive folder, direct download | 14.1 GB | 2026-11-29 | sha256 matches anvme copy (`9991472d…75591593`) |
| Grapes dataset zip | `downloads/Grapes_Dataset.zip` | from bundle | 4.95 GB | 2026-11-29 | sha256 matches (`4b262a8f…7ccec4a56`). `unzip` 6.0 falsely reports a zip bomb; extract with Python `zipfile` |
| Grapes dataset (unzipped) | `data/raw/Grapes_Dataset/` | from Grapes_Dataset.zip | 4.2 GB | 2026-11-29 | All CRCs OK. 10,905 imgs + 10,907 txt, same counts as anvme. Do not modify |
| Challenge PDFs | `data/raw/Documents/` | from bundle | 4 MB | 2026-11-29 | Same PDFs as `docs/source/` |
| Frasky simulator folder | `sim/Frasky_Vineyard_simulator/` | from bundle | 8.5 GB | 2026-11-29 | `frasky_test.tar.gz` sha256 matches (`4119d460…79076d7`) |
| Frasky Singularity image | `tools/containers/frasky_test.sif` | `scripts/cluster/build_sif.sbatch` (OCI → sandbox → chmod home a+rwX → SIF) | 8.96 GB | 2026-11-29 | SingularityPRO 4.3. The chmod is needed: root-only `~/.gazebo` crashed gzserver. See `docs/LEONARDO_SETUP.md` |
| Xvfb + x11vnc (Ubuntu 20.04 debs) | `tools/xvfb/{debs,root}` | apt download inside the image, `dpkg-deb -x` | ~12 MB | 2026-11-29 | 19 packages (xvfb 1.20.13, x11vnc, xkbcomp, libs). Bound in at `/opt/xvfb` |
| vLLM venv (planner LLM server) | `envs/vllm` | `scripts/cluster/setup_planner_env.sh` (pip) | 11 GB | 2026-11-29 | vLLM 0.32.0+cu129, torch 2.13.0+cu129, Python 3.11.7. Not the PyPI wheel: Leonardo's driver supports only CUDA 12.2 |
| Qwen3.5-9B weights | `checkpoints/Qwen3.5-9B` | `hf download Qwen/Qwen3.5-9B` | 19 GB | 2026-11-29 | Apache-2.0, bf16 safetensors. Served by `scripts/cluster/planner_server.sbatch` |
| Mistral-7B-Instruct-v0.3 weights | `checkpoints/Mistral-7B-Instruct-v0.3` | `hf download mistralai/Mistral-7B-Instruct-v0.3 --exclude consolidated.safetensors` | 14 GB | 2026-11-29 | Comparison model. Repo was not gated (no token needed). Served with vLLM (job 65552266) and evaluated on the planner set: test KPI1 81.2 %, KPI3 58.8 %, see `results/20261130_0003_planner_eval_mistral/NOTES.md` |
| vLLM 0.35 venv (DeepSeek planner server) | `envs/vllm035` | `scripts/cluster/setup_deepseek_env.sbatch` (pip, job 99558) | 9.5 GB | 2026-12-16 | vLLM 0.35.0 (first release with A100 support for DeepSeek V4.1, PR #66497), torch 2.14.0+cu130, py-spy. CUDA 13: runs only with the compat libs below. Separate from `envs/vllm` (Qwen) |
| CUDA 13 forward-compat libraries | `tools/cuda-compat/cuda-compat-13-{0,5}-*` | NVIDIA rhel8 repo RPMs, extracted with rpm2cpio (same job) | 780 MB | 2026-12-16 | Lets CUDA 13 user-space run on Leonardo's R535 driver. 13.0 passes cuBLAS, Triton and vLLM import on an A100 (`deepseek_gpu_check.sbatch`, job 100886) |
| DeepSeek-V4.1-Flash weights | `checkpoints/DeepSeek-V4.1-Flash` | `scripts/cluster/download_deepseek.sbatch` (job 100704; `hf download deepseek-ai/DeepSeek-V4.1-Flash`, the 1017 checkpoint) | 476 GiB (511 GB) | 2026-12-16 | MIT. 48 safetensors: FP8 dense + FP4 experts (40 layers, ~7.4 GB each), two 101 GB Engram-table files (layers 1 and 14), MTP and vision files. Experiment `20261216_1511_deepseek_planner` |
| HF CLI venv | `envs/hfcli` | `download_deepseek.sbatch` fallback (pip) | ~100 MB | 2026-12-16 | `huggingface_hub[cli,hf_xet]` only, for downloads before `envs/vllm035` exists |
| YOLO training venv | `envs/yolo` | `scripts/cluster/setup_yolo_env.sh` (pip) | 7.9 GB | 2026-12-15 | ultralytics 8.4.174 (same as the simulator container), torch 2.13.0+cu129, albumentations 2.0.8, Python 3.11.7 |
| Grape detector weights | `checkpoints/frasky_yolo/` | organizers' container + ultralytics assets + `results/20261215_0120_yolo_finetune` | 186 MB | 2026-12-15 | `weights_organizers.pt` (YOLOv8m, sha256 `e232f651…68ed70c2`, copied from the simulator container), `yolo11m.pt` (COCO init), `yolo11n.pt` / `yolo26n.pt` (ultralytics AMP check offline), `finetune_init_org.pt` / `finetune_init_coco.pt` (fine-tuned best.pt, class renamed to `grape`, for the simulator) |
| Grape YOLO training set v1 | `data/processed/grapes_yolo_v1` | `src/detector/build_dataset.py` from `data/raw/Grapes_Dataset` (job 1814) | 3.8 GB | 2026-12-15 | split by photo, val = originals; offline augmented train copies; see `results/20261215_0120_yolo_finetune/NOTES.md` |
| Planner eval predictions | `experiments/20261129_2353_planner_eval_qwen/outputs/`, `experiments/20261130_0003_planner_eval_mistral/outputs/` | `src/eval/run_planner_eval.py --pred-out` | 16 MB (Qwen), 7.4 MB (Mistral) | 2026-11-30 | raw `predictions*.json`; metrics stay in `results/` |
| Planner server runs | `experiments/planner_<jobid>/` | `scripts/cluster/planner_server.sbatch` | small | 2026-11-29 | `endpoint` file (host port model) and `vllm.log`. 65549894 works (debug QoS test); 65547842, 65549021, 65549243, 65549627, 65549787 were setup failures |
| Live simulator runs | `experiments/live_<jobid>/` | `scripts/cluster/sim_live.sbatch` | small (2-4 MB each) | 2026-11-29 | 65507207 works (camera 28 Hz, RTF 0.94); 65514131 and 65526502 work (Mesa forced); 65528860 with `MAPPING=1`: YOLO boxes live, about 9 Hz during MAP; 65506057/65506080/65507119/65511980 were setup failures; 65553779, 65555308 (executor), 65556953, 65557885 (instruction box), 65560787 (stop flag) with `PLANNER=1`, see Experiments; 61625, 61631, 61632, 72428-72433, 72905, 72907 with `MAPPING=1 AUTOMAP=1 WEIGHTS=...` (detector comparison) and 72392, 72903 (fresh map, default detector), 140-170 MB each with diag frames; 98297 (spray and monitor re-test with init_coco, `20261216_1500_spray_coco`, ~70 MB) |
| Whisper large-v3 weights | `checkpoints/whisper-large-v3` | `hf download openai/whisper-large-v3` | 2.9 GB | 2026-12-27 | Speech input, the one in use (`src/speech/asr_server.py`) |
| Whisper large-v3-turbo weights | `checkpoints/whisper-large-v3-turbo` | `hf download openai/whisper-large-v3-turbo` | 1.6 GB | 2026-12-27 | Compared with large-v3, less accurate on our test commands, not used |
| Piper voices | `checkpoints/piper` | rhasspy/piper-voices (Hugging Face) | 282 MB | 2026-12-27 | Synthetic speakers for the speech test only. `it_IT-paola` is not used |
| Text-to-speech venv | `envs/tts` | pip | 378 MB | 2026-12-27 | Piper, for `src/speech/make_audio.py` |
| Speech test recordings | `experiments/speech_test/`, `experiments/speech_test_v1/` | `src/speech/make_audio.py` | 30 MB + 29 MB | 2026-12-27 | v1 used voices that read digits badly; kept for its results in `results/20261227_0030_pipeline_v2/speech_v1/` |
| Mapping stage 2 development files | `experiments/mapv2_dev/`, `experiments/spraymap/` | `src/mapping/build_map.py` | 100 MB + 20 MB | 2026-12-27 | `spraymap` = map and grape pictures used by the spray and speech tests |

## Experiments

Rows are appended automatically by `scripts/new_experiment.sh`. Update the status
(`running` → `done` / `failed` / `abandoned`) and fill in the notes file.

| ID | Date | Description | anvme location | Status | Notes |
|----|------|-------------|----------------|--------|-------|
| smoke_5045186 | 2026-11-22 | Headless sim smoke test on a100mig (Xvfb + Mesa) | `experiments/smoke_5045186/`, `experiments/frasky_smoke_5045186.log` | failed: roslaunch could not resolve `localhost` (empty /etc/hosts after `--no-mount bind-paths`) | `scripts/cluster/sim_smoketest.sbatch` |
| smoke_5045806 | 2026-11-22 | Re-run with own /etc/hosts bind and HOME set in-shell | `experiments/smoke_5045806/`, `experiments/frasky_smoke_5045806.log` | ran: 186 topics, all 7 routines, camera 30 Hz, RTF 0.52; frame is untextured grey (open issue) | `scripts/cluster/sim_smoketest.sbatch` |
| 20261123_1948_cluster_map | 2026-11-23 | Task 1 MAP run on a100mig (headless, Xvfb + Mesa, YOLO on MIG) | `/anvme/workspace/v115be23-ai_boost/experiments/20261123_1948_cluster_map` | cancelled (job 5058054): map folder copy ran without anvme bind, fixed | [notes](../results/20261123_1948_cluster_map/NOTES.md) |
| 20261123_1949_cluster_map | 2026-11-23 | Task 1 MAP run on a100mig (headless, Xvfb + Mesa, YOLO on MIG) | `/anvme/workspace/v115be23-ai_boost/experiments/20261123_1949_cluster_map` | done (job 5058055): MAP ran, 0 grapes stored (estimator saved nothing) | [notes](../results/20261123_1949_cluster_map/NOTES.md) |
| 20261123_2033_cluster_map | 2026-11-23 | Task 1 MAP run on a100mig (headless, Xvfb + Mesa, YOLO on MIG) | `/anvme/workspace/v115be23-ai_boost/experiments/20261123_2033_cluster_map` | cancelled (job 5058215): detector crashed at import (cv_bridge) after GPU lib path was prepended; diagnostics in outputs/diag_5min.txt | [notes](../results/20261123_2033_cluster_map/NOTES.md) |
| 20261123_2049_cluster_map | 2026-11-23 | Task 1 MAP run on a100mig (headless, Xvfb + Mesa, YOLO on MIG) | `/anvme/workspace/v115be23-ai_boost/experiments/20261123_2049_cluster_map` | cancelled (job 5058275): detector still on CPU (appended lib path loads wrong libcuda); crop_data had 0 boxes in 64 msgs sampled | [notes](../results/20261123_2049_cluster_map/NOTES.md) |
| 20261123_2105_cluster_map | 2026-11-23 | Task 1 MAP run on a100mig (headless, Xvfb + Mesa, YOLO on MIG) | `/anvme/workspace/v115be23-ai_boost/experiments/20261123_2105_cluster_map` | done (job 5058359): baseline pipeline, 226/270 real grapes (83.7 %), IDs not sim numbers | [notes](../results/20261123_2105_cluster_map/NOTES.md) |
| 20261129_2353_planner_eval_qwen | 2026-11-29 | Text planner KPI eval (Qwen3.5-9B, vLLM), dev/test instruction set | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261129_2353_planner_eval_qwen` | done: test KPI1 100%, KPI3 100%, median 0.80 s | [notes](../results/20261129_2353_planner_eval_qwen/NOTES.md) |
| 20261130_0003_planner_eval_mistral | 2026-11-30 | Text planner KPI eval (Mistral-7B-Instruct-v0.3, vLLM), same set | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261130_0003_planner_eval_mistral` | done: test KPI1 81.2%, KPI3 58.8% (groups), median 0.79 s | [notes](../results/20261130_0003_planner_eval_mistral/NOTES.md) |
| 20261130_0023_sim_executor | 2026-11-30 | Text planner end to end in the sim (job 65553779): plan 'go to grape 12 and spray it' with vLLM in the same job, run with vinepilot.execute | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261130_0023_sim_executor` (links to `live_65553779`, `live_65555308`) | done: plan ok (2.05 s), NAV/SPRAY/capture/BASE_HOME all ok, 180 s wall, 12.png written; store_map checked. Fix round (job 65555308): spray ok 78.5 s; idle stop = cancelGoal only, then go home ok; routine-timeout abort stops the base | [notes](../results/20261130_0023_sim_executor/NOTES.md) |
| live_65556953 | 2026-11-30 | Instruction box on the live page (Task 9), first build: /plan, /execute, progress in status.json | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_65556953` | done: token 403s, refuse plan not runnable (409), 'photograph grape 12' planned in 0.71 s and ran 6/6 steps ok in 164 s; second Run 409 | [notes](../results/20261130_task9_live_box/NOTES.md) |
| live_65557885 | 2026-11-30 | Instruction box, fix round 1: Stop button / POST /stop during a run | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_65557885` | done: /stop during NAV -> run stopped at step 3/6, robot halted (cancelGoal, odom < 1 mm in 16 s), go home ok after; executor's own abort failed (rospy swallowed SIGINT), fixed in 20261130_0146_final_fix_stop | [notes](../results/20261130_task9_live_box/NOTES.md) |
| 20261130_0146_final_fix_stop | 2026-11-30 | Stop flag + executor signal handler live check (final fix wave, job 65560787): page /stop and Ctrl-C halt a CLI executor; flag refuses new runs until cleared | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/live_65560787` (the created `.../20261130_0146_final_fix_stop` stays empty) | done: page /stop during a CLI NAV -> next step 'stopped by stop flag', exit 3, robot still; rerun refused (exit 2) until --clear-stop; SIGINT mid-NAV -> RoutineExit + cancelGoal, exit 3, only with `srun -X` + `exec` (without exec the shell swallowed it); /routine 409 during a page run | [notes](../results/20261130_0146_final_fix_stop/NOTES.md) |
| 20261211_2106_spray_calib | 2026-12-11 | Measure where the SPRAY nozzle lands relative to the base, then re-aim Task 3 (organizers: commanded 15, sprayed 14) | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261211_2106_spray_calib` | done: NAV 0.20 m tolerance is the cause; --align fix | [notes](../results/20261211_2106_spray_calib/NOTES.md) |
| 20261211_2107_map_close | 2026-12-11 | Task 1 MAP on Leonardo with the +x passes moved to ~0.68 m from the vines (configs/routes/husky_nav_close.json), slower sim | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261211_2107_map_close` | done: route change unreliable, not used | [notes](../results/20261211_2107_map_close/NOTES.md) |
| 20261212_0013_monitor_spray | 2026-12-12 | Task 2 monitoring (all IDs) and Task 3 spray on the new map, with post-NAV fine alignment (default NAV stops 0.16-0.18 m off) | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261212_0013_monitor_spray` | done: 246/246 monitored with align, spray 218 on target, video saved | [notes](../results/20261212_0013_monitor_spray/NOTES.md) |
| 20261212_0304_vlm4b_probe | 2026-12-12 | Ultralytics hosted VLM-4B zero-shot grape detection vs organizers' YOLO on sim camera frames | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261212_0304_vlm4b_probe` | waiting for Ultralytics API key; YOLO baseline done | [notes](../results/20261212_0304_vlm4b_probe/NOTES.md) |
| 20261212_1417_map_diag | 2026-12-12 | Logged MAP run: trace each sim grape through view, YOLO box, tracker and map save | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261212_1417_map_diag` | done: all 25 losses are detection on far sides; tracker tuning no gain; C_1 camera_tf shifts positions one spacing | [notes](../results/20261212_1417_map_diag/NOTES.md) |
| 20261215_0107_spray10 | 2026-12-15 | Task 3: fine parking in the vinepilot executor, spray 10 random map grapes, measure nozzle hit vs ground truth | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261215_0107_spray10` | done: fine parking + aim check, 10/10 test grapes sprayed on target; SPRAY aims via detector + C_2 calibration | [notes](../results/20261215_0107_spray10/NOTES.md) |
| 20261215_0120_yolo_finetune | 2026-12-15 | Fine-tune the grape detector on the organizers' dataset (grouped split, offline + online augmentation), compare organizers' init vs COCO init, test on logged sim frames | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261215_0120_yolo_finetune` | done (job 1814): fine-tuned YOLOv8m boxes 265/270 sim grapes at conf 0.7 vs 226 for the organizers' weights, about 2x off-grape boxes; best `runs/init_org/weights/best.pt` (52 MB); MAP run: 261 real grapes vs 243, see 20261215_2136_detector_compare | [notes](../results/20261215_0120_yolo_finetune/NOTES.md) |
| 20261215_2136_detector_compare | 2026-12-15 | Live MAP runs, one per detector (organizers' weights, fine-tuned init_org, fine-tuned init_coco), same route, RTF ~0.4, default tracker, fresh map each | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261215_2136_detector_compare` | done (jobs 61625, 61631, 61632): 3 runs each (16 Dec repeats 72428-72433, 72905, 72907): complete runs organizers 230-243, init_org 261 (x2), init_coco 261-262; init_org got stuck in navigation in 3 of 5 runs, others 0 of 6 (cause unknown); runs in `live_<job>/` | [notes](../results/20261215_2136_detector_compare/NOTES.md) |
| 20261216_0422_map_finetuned | 2026-12-16 | Fresh MAP on the organizers' route with the fine-tuned detector (finetune_init_org.pt, now the default), finalized (duplicates merged, empty poses filled) for monitoring and spraying | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261216_0422_map_finetuned` | done (job 72903; try 1 72392 stuck in navigation): finalized map `results/20261216_0422_map_finetuned/mapping.json`, 268 entries, 261/270 real grapes, 1 duplicate, 6 unmatched, no empty poses | [notes](../results/20261216_0422_map_finetuned/NOTES.md) |
| 20261216_1500_spray_coco | 2026-12-16 | Task 3 re-test: spray the same 10 grapes as spray10 on the finalized init_org map (20261216_0422_map_finetuned), detector init_coco (new default), aim check on | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261216_1500_spray_coco` | done (job 98297): spray 9/10 on target (sim 221 out of reach); 5 nav aborts at x -0.75, y 6.4; fresh sim needs HOMING first; monitor 6/6 photos show the target sign | [notes](../results/20261216_1500_spray_coco/NOTES.md) |
| 20261216_1511_deepseek_planner | 2026-12-16 | DeepSeek V4.1 Flash as the planner LLM on Leonardo (vLLM 0.35, 3 nodes, Engram on host RAM); compare with Qwen3.5-9B on the planner set | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261216_1511_deepseek_planner` | running | [notes](../results/20261216_1511_deepseek_planner/NOTES.md) |
| 20261226_1845_rerun_vs_openai | 2026-12-26 | Rerun simulator: fine-tuned YOLO mapping (job 419370) and Qwen3.5-9B planner (job 419372), then compare with an OpenAI model | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261226_1845_rerun_vs_openai` | done | [notes](../results/20261226_1845_rerun_vs_openai/NOTES.md) |
| 20261227_0030_pipeline_v2 | 2026-12-27 | Second mapping stage, corrected sim camera, recovery, richer planner targets, picking by appearance, speech input | `/leonardo_work/AIBST_AGROROBT/ndevrani/experiments/20261227_0030_pipeline_v2` | done: map 270/270, 270/270 photographed over 9 runs, spray 19/19, 3/3 spoken missions; speech KPI3 82 % / 78 %, below target | [notes](../results/20261227_0030_pipeline_v2/NOTES.md) |
<!-- EXPERIMENTS-END -->

## Auto Inventory (sizes)

Generated by `scripts/update_storage_record.sh`. Do not edit by hand.

<!-- INVENTORY-START -->
_Last refreshed: 2026-11-22 04:44_

```
id: ai_boost
     workspace directory  : /anvme/workspace/v115be23-ai_boost
     remaining time       : 89 days 23 hours
     comment              : AI_Boost hackathon: datasets, ROS/Gazebo, heavy artifacts
     creation time        : Sun Nov 22 04:43:19 2026
     expiration date      : Sat Feb 20 04:43:19 2027
     filesystem name      : anvme
     available extensions : 10
```

| Path | Size | Files |
|------|------|-------|
| `cache` | 36K | 0 |
| `checkpoints` | 4.0K | 0 |
| `data` | 16K | 0 |
| `envs` | 4.0K | 0 |
| `experiments` | 4.0K | 0 |
| `ros_ws` | 20K | 0 |
| `rosbags` | 4.0K | 0 |
| `sim` | 16K | 0 |
| `tools` | 12K | 0 |
| `data/external` | 4.0K | 0 |
| `data/processed` | 4.0K | 0 |
| `data/raw` | 4.0K | 0 |

**Total:** 120K
<!-- INVENTORY-END -->
