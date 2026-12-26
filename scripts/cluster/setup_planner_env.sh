#!/bin/bash -l
#SBATCH --job-name=planner_setup
#SBATCH --partition=lrd_all_serial
#SBATCH --cpus-per-task=8
#SBATCH --mem=30G
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# One-time setup of the planner LLM backend: vLLM venv + model weights, all under $HEAVY.
# Needs internet (login node or lrd_all_serial). The login node kills processes over 10 min of CPU,
# so submit it as a batch job:    sbatch scripts/cluster/setup_planner_env.sh
# (it also runs directly with bash, but only for a re-check once everything is installed).
# vLLM comes from the GitHub release wheel built for CUDA 12.9 (+cu129) with torch from the cu129 index:
# the PyPI wheels of vLLM 0.33+ default to CUDA 13, and Leonardo's driver only supports CUDA 12.2
# ("NVIDIA driver too old"). CUDA 12.x builds run on it through minor-version compatibility.
# Pin another release with:  VLLM_VERSION=0.31.0 sbatch --export=ALL scripts/cluster/setup_planner_env.sh
set -euo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
source "$PROJ_DIR/scripts/env.sh"
module load python/3.11.7 cuda/12.6
: "${HEAVY:?}"; : "${PIP_CACHE_DIR:?}"; : "${HF_HOME:?}"
mkdir -p "$HEAVY/envs" "$HEAVY/checkpoints" "$PIP_CACHE_DIR" "$HF_HOME"
VENV=$HEAVY/envs/vllm
echo "=== $(date) venv $VENV"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
source "$VENV/bin/activate"
unset PYTHONPATH   # the py-pip module puts its own pip on PYTHONPATH and breaks the venv pip
pip install --upgrade pip
VLLM_VERSION=${VLLM_VERSION:-0.32.0}
pip install "https://github.com/vllm-project/vllm/releases/download/v${VLLM_VERSION}/vllm-${VLLM_VERSION}%2Bcu129-cp38-abi3-manylinux_2_28_x86_64.whl" \
  --extra-index-url https://download.pytorch.org/whl/cu129 "huggingface_hub[cli]"
# PyPI torchcodec is built for CUDA 13 (libnvrtc.so.13) and crashes vLLM at start-up: use the cu129 build
pip install --no-deps --force-reinstall torchcodec --index-url https://download.pytorch.org/whl/cu129
pip list 2>/dev/null | grep -Ei '^(vllm|torch|transformers|huggingface)' || true
echo "=== registry check"
OK=$(python -c "from vllm.model_executor.models.registry import ModelRegistry; print('Qwen3_5ForConditionalGeneration' in ModelRegistry.get_supported_archs())")
echo "$OK"
[ "$OK" = True ] || { echo "!!! vLLM lacks Qwen3_5ForConditionalGeneration: pin a newer release with VLLM_VERSION"; exit 1; }

HFCLI=hf; command -v hf >/dev/null || HFCLI=huggingface-cli
echo "=== $(date) Qwen/Qwen3.5-9B"
$HFCLI download Qwen/Qwen3.5-9B --local-dir "$HEAVY/checkpoints/Qwen3.5-9B"
echo "=== $(date) mistralai/Mistral-7B-Instruct-v0.3 (comparison model)"
# Optional comparison model (repo is not gated, no token is used). A failure is reported at the end but does not fail the setup.
if ! $HFCLI download mistralai/Mistral-7B-Instruct-v0.3 --local-dir "$HEAVY/checkpoints/Mistral-7B-Instruct-v0.3" \
     --exclude "consolidated.safetensors"; then
  echo "!!! Mistral download failed (gated repo without token?). Qwen is the priority; continuing."
fi
du -sh "$HEAVY/checkpoints/"* "$VENV" || true
if ! ls "$HEAVY/checkpoints/Mistral-7B-Instruct-v0.3/"*.safetensors >/dev/null 2>&1; then
  echo "WARNING: Mistral comparison weights missing in $HEAVY/checkpoints/Mistral-7B-Instruct-v0.3"
fi
echo "=== $(date) done"
