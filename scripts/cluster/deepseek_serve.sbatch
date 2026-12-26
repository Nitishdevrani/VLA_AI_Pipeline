#!/bin/bash -l
#SBATCH --job-name=deepseek_vllm
#SBATCH --account=AIBST_AGROROBT
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=3
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=480G
#SBATCH --exclusive
#SBATCH --time=01:30:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# OpenAI-compatible vLLM server for DeepSeek V4.1 Flash as the planner, on 3 Leonardo nodes (12x A100 64 GB).
# Memory: the checkpoint is ~511 GB, of which ~189 GiB are Engram n-gram tables. With
# --engram-config cpu_offload those tables sit in pinned host RAM (502 GB per node) and are read over UVA,
# which leaves ~320 GB of weights for 512 GB of GPU memory. Default layout TP4 inside each node x PP2
# across the two nodes, so tensor-parallel traffic stays on NVLink. TP=8 PP=1 is the layout vLLM's A100
# support was validated with (one 8-GPU node); try it if pipeline parallel fails for this model.
# --no-numa-bind: vLLM 0.35's automatic NUMA binding starts the workers in parallel threads and races on
# multiprocessing's spawn executable (AssertionError, try 2 job 102390; try 1 job 101141 hung 3 of 4 workers).
# --no-swa-bounded-replay: with it, a pipeline stage that starts at layer 20 (the last KV-source layer) runs an
# empty layer range and asserts (vLLM 0.35, job 108856); prefix caching needs it, so that is off too.
# Needs: setup_deepseek_env.sbatch (venv + compat libs), download_deepseek.sbatch (weights),
# deepseek_gpu_check.sbatch PASS (sets which compat dir, if any, to use: COMPAT_LIB).
# Writes "host port model" to $EXP/planner_<jobid>/endpoint and the URL to planner_url once /v1/models answers.
#   sbatch scripts/cluster/deepseek_serve.sbatch
#   quick test: add --qos=boost_qos_dbg --time=00:30:00 (debug qos allows 2 nodes)
# Overrides: MODEL_DIR (DeepSeek-V4.1-Flash), SERVED (deepseek-v4.1-flash), TP (4), PP (2), MAXLEN (8192),
#   MAXSEQS (8), GPU_UTIL (0.90), COMPAT_LIB (compat dir or empty), EXTRA_ARGS.
set -uo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-/leonardo/home/userexternal/$USER/Project}
source "$PROJ_DIR/scripts/env.sh"
MODEL_DIR=${MODEL_DIR:-DeepSeek-V4.1-Flash}
SERVED=${SERVED:-deepseek-v4.1-flash}
TP=${TP:-4}; PP=${PP:-3}
# Layers per pipeline stage. On A100, vLLM 0.35 can only cut DeepSeek V4.1 where no shared KV/index cache crosses
# the cut (no "cross-stage cache relay" without FlashMLA): after layer 1, 2, 8, 14 or 20 (from compress_ratios and
# the kv/index source layers in config.json; 14,14,12 failed in job 106815). 8,12,20 puts the two Engram layers
# (1 and 14) on different nodes, which keeps each node under the 263 GB commit limit (pinned table + staged files).
PP_PARTITION=${PP_PARTITION:-8,12,20}
# CUDA 13 user-space on the R535 driver: deepseek_gpu_check.sbatch passed with the 13.0 compat libs (job 100886)
COMPAT_LIB=${COMPAT_LIB-$HEAVY/tools/cuda-compat/cuda-compat-13-0-580.196.11-1/usr/local/cuda-13.0/compat}
OUT=$EXP/planner_${SLURM_JOB_ID}
PORT=$((8000 + SLURM_JOB_ID % 1000 + 500))
MPORT=$((29500 + SLURM_JOB_ID % 1000))
HEAD=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | head -1)
mkdir -p "$OUT"
[ -d "$HEAVY/checkpoints/$MODEL_DIR" ] || { echo "!!! no weights at $HEAVY/checkpoints/$MODEL_DIR"; exit 1; }
echo "job $SLURM_JOB_ID nodes $SLURM_JOB_NODELIST head $HEAD port $PORT TP$TP x PP$PP, $MODEL_DIR as $SERVED, outputs $OUT"

cat > "$OUT/node.sh" <<EOF
#!/bin/bash -l
module load python/3.11.7
module load gcc/12.2.0   # tilelang JIT-compiles CUTLASS with nvcc -ccbin=$CXX; the system g++ 8.5 cannot (C++20, job 108856)
export CXX=\$(which g++) CC=\$(which gcc)
source "$HEAVY/envs/vllm035/bin/activate"; unset PYTHONPATH
export PYTHONPATH="$PROJ_DIR/scripts/cluster/deepseek_ro_mmap"   # read-only checkpoint mmaps (see its sitecustomize.py)
export VLLM_PP_LAYER_PARTITION="$PP_PARTITION"
[ -n "${COMPAT_LIB}" ] && export LD_LIBRARY_PATH="${COMPAT_LIB}\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
export VLLM_USE_FLASHINFER_SAMPLER=0      # fails on the Leonardo driver (see vllm_serve.sh)
export NCCL_SOCKET_IFNAME=ib0 GLOO_SOCKET_IFNAME=ib0 NCCL_IB_DISABLE=0
export VLLM_HOST_IP=\$(hostname -i | awk '{print \$1}')
RANK=\$SLURM_NODEID
HL=""; [ "\$RANK" != 0 ] && HL="--headless"
# Stage this node's layer files in node-local RAM (/dev/shm; booster nodes have no tmpfs gres and no local disk). vLLM's lazy mmap reads from Lustre ran
# at ~25 MB/s per worker (tries 3-4, jobs 102545 and 104811: hours), and pre-reading into the page cache did not
# help because the Lustre client keeps only ~37 GB cached. Files are assigned by layer to the pipeline stage that
# owns the layer; files without layer weights go to every node. Files over 50 GB (the two Engram tables, which are
# copied once into pinned host RAM and load fine from Lustre) and other stages' files stay as symlinks to Lustre.
SRC="$HEAVY/checkpoints/$MODEL_DIR"; LOCAL="/dev/shm/dsv41_$SLURM_JOB_ID"; mkdir -p "\$LOCAL"; trap "rm -rf \$LOCAL" EXIT
python3 - "\$SRC" "$PP_PARTITION" \$RANK > "$OUT/stage_files_node\$RANK.txt" <<'PYEOF'
import json, re, sys, os
d, parts, rank = sys.argv[1], [int(x) for x in sys.argv[2].split(",")], int(sys.argv[3])
edges = [sum(parts[:i]) for i in range(len(parts) + 1)]
stage = lambda l: next(i for i in range(len(parts)) if edges[i] <= l < edges[i + 1])
wm = json.load(open(os.path.join(d, "model.safetensors.index.json")))["weight_map"]
files = {}
for k, f in wm.items():
    m = re.match(r"layers\.(\d+)\.", k)
    files.setdefault(f, set()).add(None if m is None else stage(int(m.group(1))))
    if m is None and k.split(".")[0] in ("mtp", "vision", "aligner"):
        files[f].add("skip")   # MTP drafter and vision tower are not loaded (no speculative decoding, --language-model-only)
for f, stages in sorted(files.items()):
    if "skip" not in stages and (None in stages or rank in stages) and os.path.getsize(os.path.join(d, f)) < 50e9:
        print(f)
PYEOF
t0=\$(date +%s)
for f in "\$SRC"/*; do b=\$(basename "\$f"); grep -qxF "\$b" "$OUT/stage_files_node\$RANK.txt" || ln -sfn "\$f" "\$LOCAL/\$b"; done
xargs -a "$OUT/stage_files_node\$RANK.txt" -P 16 -I{} cp "\$SRC/{}" "\$LOCAL/{}"
echo "staged: \$(wc -l < "$OUT/stage_files_node\$RANK.txt") files, \$(du -sb --apparent-size "\$LOCAL" | awk '{printf "%.0f GB", \$1/1e9}') local in \$(( \$(date +%s) - t0 )) s; \$(df -h "\$LOCAL" | tail -1)"
echo "node \$(hostname) rank \$RANK CUDA_VISIBLE_DEVICES=\${CUDA_VISIBLE_DEVICES:-unset} cpus \$(nproc)"; nvidia-smi -L
# watchdog: if the server is not up after 6 min, dump every python stack on this node (try 1 hung in worker start-up)
( sleep 900; [ -f "$OUT/endpoint" ] && exit 0
  for p in \$(pgrep -u \$USER -f python); do echo "--- pid \$p: \$(tr '\0' ' ' < /proc/\$p/cmdline | cut -c1-150)"; timeout 30 py-spy dump --pid \$p 2>&1 | head -60; done > "$OUT/stacks_node\$RANK.txt" 2>&1 ) &
vllm serve "\$LOCAL" --served-model-name "$SERVED" --host 0.0.0.0 --port $PORT \\
  --tensor-parallel-size $TP --pipeline-parallel-size $PP \\
  --nnodes $SLURM_NNODES --node-rank \$RANK --master-addr $HEAD --master-port $MPORT \$HL \\
  --engram-config '{"cpu_offload":true}' --language-model-only --no-numa-bind --no-swa-bounded-replay --no-enable-prefix-caching \\
  --max-model-len ${MAXLEN:-8192} --max-num-seqs ${MAXSEQS:-8} --gpu-memory-utilization ${GPU_UTIL:-0.90} \\
  ${EXTRA_ARGS:-}
EOF
chmod +x "$OUT/node.sh"
rm -f "$OUT/endpoint" "$OUT/planner_url"
srun --ntasks-per-node=1 --kill-on-bad-exit=1 bash -c "\"$OUT/node.sh\" > \"$OUT/vllm_node\$SLURM_NODEID.log\" 2>&1" &
SRUN_PID=$!
cleanup() { kill $SRUN_PID 2>/dev/null; sleep 5; srun --overlap --ntasks-per-node=1 rm -rf "/dev/shm/dsv41_$SLURM_JOB_ID"; }
trap cleanup EXIT TERM INT   # node.sh's own trap does not run if it is killed

for i in $(seq 1 180); do          # loading ~511 GB from /leonardo_work can take a while: up to 60 min
  kill -0 $SRUN_PID 2>/dev/null || { echo "!!! vllm exited early:"; tail -n 40 "$OUT"/vllm_node*.log; exit 1; }
  if curl -sf "http://$HEAD:$PORT/v1/models" >/dev/null; then
    printf '%s %s %s\n' "$HEAD" "$PORT" "$SERVED" > "$OUT/endpoint"
    printf 'http://%s:%s/v1\n' "$HEAD" "$PORT" > "$OUT/planner_url"
    echo "=== $(date) planner ready after $((i*20)) s: $(cat "$OUT/planner_url")"
    break
  fi
  sleep 20
done
[ -f "$OUT/endpoint" ] || { echo "!!! vLLM never became ready"; tail -n 40 "$OUT"/vllm_node*.log; exit 1; }
wait $SRUN_PID
