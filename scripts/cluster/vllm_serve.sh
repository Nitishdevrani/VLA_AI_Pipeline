#!/bin/bash
# Start the planner's vLLM server on this (GPU) node and wait until it answers.
# Shared by planner_server.sbatch and sim_live.sbatch (PLANNER=1). Runs on the host, not in the container.
#   vllm_serve.sh OUT_DIR PORT
# Writes OUT_DIR/vllm.log, then once /v1/models answers: $ENDPOINT_FILE (default OUT_DIR/endpoint; "host port model")
# and OUT_DIR/planner_url ("http://host:port/v1"). Stays in the foreground until vLLM exits.
# Overrides (env vars): MODEL_DIR (Qwen3.5-9B), SERVED (qwen3.5-9b), GPU_UTIL (0.40), MAXLEN (8192),
# ENDPOINT_FILE (sim_live.sbatch sets it so the live view's own OUT_DIR/endpoint is left alone), MAXSEQS (16), EXTRA_ARGS (default --language-model-only for Qwen3.5: skips the vision tower).
set -uo pipefail
OUT=${1:?usage: vllm_serve.sh OUT_DIR PORT}
PORT=${2:?usage: vllm_serve.sh OUT_DIR PORT}
[ -n "${HEAVY:-}" ] || { echo "!!! HEAVY not set (source scripts/env.sh first)"; exit 1; }
module load python/3.11.7 cuda/12.6
source "$HEAVY/envs/vllm/bin/activate"
unset PYTHONPATH
MODEL_DIR=${MODEL_DIR:-Qwen3.5-9B}
SERVED=${SERVED:-qwen3.5-9b}
GPU_UTIL=${GPU_UTIL:-0.40}   # 0.35 leaves no KV cache for Qwen3.5-9B (model 16.7 GiB)
MAXLEN=${MAXLEN:-8192}
if [ -z "${EXTRA_ARGS+x}" ]; then
  case "$MODEL_DIR" in Qwen3.5*) EXTRA_ARGS="--language-model-only";; *) EXTRA_ARGS="";; esac
fi
[ -x "$HEAVY/envs/vllm/bin/vllm" ] || { echo "!!! no vLLM venv at $HEAVY/envs/vllm (run setup_planner_env.sh)"; exit 1; }
[ -d "$HEAVY/checkpoints/$MODEL_DIR" ] || { echo "!!! no weights at $HEAVY/checkpoints/$MODEL_DIR"; exit 1; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
# the flashinfer top-k sampler kernel fails on the Leonardo driver ("device kernel image is invalid")
export VLLM_USE_FLASHINFER_SAMPLER=0
ENDPOINT_FILE=${ENDPOINT_FILE:-$OUT/endpoint}
mkdir -p "$OUT"
rm -f "$ENDPOINT_FILE" "$OUT/planner_url"
echo "=== $(date) vLLM: $MODEL_DIR as $SERVED on $(hostname):$PORT, gpu util $GPU_UTIL"

vllm serve "$HEAVY/checkpoints/$MODEL_DIR" --served-model-name "$SERVED" --host 0.0.0.0 --port "$PORT" \
  --max-model-len "$MAXLEN" --max-num-seqs "${MAXSEQS:-16}" --gpu-memory-utilization "$GPU_UTIL" $EXTRA_ARGS \
  >"$OUT/vllm.log" 2>&1 &
VLLM_PID=$!
trap 'kill $VLLM_PID 2>/dev/null' EXIT TERM INT

for i in $(seq 1 120); do          # up to 20 min for load + CUDA graph capture
  kill -0 $VLLM_PID 2>/dev/null || { echo "!!! vllm exited early:"; tail -40 "$OUT/vllm.log"; exit 1; }
  if curl -sf "http://127.0.0.1:$PORT/v1/models" >/dev/null; then
    printf '%s %s %s\n' "$(hostname)" "$PORT" "$SERVED" > "$ENDPOINT_FILE"
    printf 'http://%s:%s/v1\n' "$(hostname)" "$PORT" > "$OUT/planner_url"
    echo "=== $(date) planner ready after $((i*10)) s: $(cat "$OUT/planner_url")"
    break
  fi
  sleep 10
done
[ -f "$ENDPOINT_FILE" ] || { echo "!!! vLLM never became ready"; tail -40 "$OUT/vllm.log"; exit 1; }
wait $VLLM_PID
