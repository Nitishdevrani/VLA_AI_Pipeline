#!/bin/bash -l
#SBATCH --job-name=deepseek_setup
#SBATCH --partition=lrd_all_serial
#SBATCH --cpus-per-task=8
#SBATCH --mem=30G
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# DeepSeek V4.1 Flash planner backend, part 1: a separate vLLM venv and the CUDA forward-compat libraries.
# Needs internet, so it runs on lrd_all_serial:   sbatch scripts/cluster/setup_deepseek_env.sbatch
#
# Why a separate venv: A100 (SM80) support for DeepSeek V4.1 first ships in vLLM 0.35.0 (PR #66497), and
# vLLM stopped publishing CUDA 12 wheels after 0.32. 0.35.0 needs CUDA 13 (torch 2.14), while Leonardo's
# kernel driver is R535 (CUDA 12.2). NVIDIA's cuda-compat package lets newer CUDA user-space run on an
# older data-center driver; whether this works with R535 is tested by deepseek_gpu_check.sbatch.
# The Qwen venv ($HEAVY/envs/vllm, vLLM 0.32.0+cu129) is left untouched.
set -euo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
source "$PROJ_DIR/scripts/env.sh"
module load python/3.11.7
: "${HEAVY:?}"; : "${PIP_CACHE_DIR:?}"; : "${HF_HOME:?}"
VENV=$HEAVY/envs/vllm035
COMPAT=$HEAVY/tools/cuda-compat
VLLM_VERSION=${VLLM_VERSION:-0.35.0}
mkdir -p "$HEAVY/envs" "$COMPAT" "$PIP_CACHE_DIR"

echo "=== $(date) venv $VENV (vLLM $VLLM_VERSION)"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
source "$VENV/bin/activate"
unset PYTHONPATH   # the py-pip module puts its own pip on PYTHONPATH and breaks the venv pip
pip install --upgrade pip
pip install "vllm==${VLLM_VERSION}" "huggingface_hub[cli]"
pip list 2>/dev/null | grep -Ei '^(vllm|torch|transformers|huggingface|nvidia-cutlass-dsl|flashinfer)' || true
python - <<'PY'
import torch
print("torch", torch.__version__, "built for CUDA", torch.version.cuda)
from vllm.model_executor.models.registry import ModelRegistry
ok = "DeepseekV41ForCausalLM" in ModelRegistry.get_supported_archs()
print("DeepseekV41ForCausalLM registered:", ok)
raise SystemExit(0 if ok else 1)
PY

echo "=== $(date) CUDA forward-compat libraries -> $COMPAT"
REPO=https://developer.download.nvidia.com/compute/cuda/repos/rhel8/x86_64
TORCH_CUDA=$(python -c "import torch; print(torch.version.cuda)")          # e.g. 13.0
MAJMIN=$(echo "$TORCH_CUDA" | awk -F. '{print $1"-"$2}')
# The compat package matching torch's CUDA minor version, plus the newest 13.x one as a fallback.
for pat in "cuda-compat-${MAJMIN}-" "cuda-compat-13-"; do
  rpm=$(curl -s "$REPO/" | grep -oE "${pat}[0-9][^\"<>]*\.el8\.x86_64\.rpm" | sort -V | tail -1)
  [ -n "$rpm" ] || { echo "no rpm for $pat"; continue; }
  dest=$COMPAT/${rpm%.el8.x86_64.rpm}
  if [ ! -d "$dest" ]; then
    mkdir -p "$dest" && cd "$dest"
    curl -sSfO "$REPO/$rpm"
    rpm2cpio "$rpm" | cpio -idm --quiet
    rm -f "$rpm"; cd - >/dev/null
  fi
  echo "$dest: $(ls "$dest"/usr/local/cuda-*/compat/ 2>/dev/null | tr '\n' ' ')"
done
du -sh "$VENV" "$COMPAT" || true
echo "=== $(date) done"
