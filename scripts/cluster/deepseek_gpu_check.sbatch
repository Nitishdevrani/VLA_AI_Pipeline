#!/bin/bash -l
#SBATCH --job-name=deepseek_gpucheck
#SBATCH --account=AIBST_AGROROBT
#SBATCH --partition=boost_usr_prod
#SBATCH --qos=boost_qos_dbg
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=00:15:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# Does the CUDA 13 stack of the vLLM 0.35 venv run on Leonardo's R535 driver, with or without the
# cuda-compat libraries from setup_deepseek_env.sbatch? Tries: no compat, then each compat dir found.
# Prints PASS/FAIL per variant; the first PASS is the LD_LIBRARY_PATH deepseek_serve.sbatch should use.
#   sbatch scripts/cluster/deepseek_gpu_check.sbatch
set -uo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-/leonardo/home/userexternal/$USER/Project}
source "$PROJ_DIR/scripts/env.sh"
module load python/3.11.7
source "$HEAVY/envs/vllm035/bin/activate"; unset PYTHONPATH
cat /proc/driver/nvidia/version | head -1
TEST='
import torch, triton, triton.language as tl
print("torch", torch.__version__, "cuda", torch.version.cuda, "available", torch.cuda.is_available())
x = torch.randn(4096, 4096, device="cuda", dtype=torch.bfloat16); y = (x @ x).float().sum().item()
print("cuBLAS bf16 matmul ok", torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0))
@triton.jit
def add(a, b, o, n, B: tl.constexpr):
    i = tl.program_id(0) * B + tl.arange(0, B); m = i < n
    tl.store(o + i, tl.load(a + i, mask=m) + tl.load(b + i, mask=m), mask=m)
a = torch.ones(1000, device="cuda"); o = torch.empty_like(a); add[(4,)](a, a, o, 1000, B=256)
assert o.sum().item() == 2000; print("triton JIT kernel ok")
import vllm; print("vllm", vllm.__version__, "imports")
'
TESTPY=$(mktemp --suffix=.py); printf '%s\n' "$TEST" > "$TESTPY"   # triton @jit needs a real source file
run() { echo "=== variant: $1"; if LD_LIBRARY_PATH="$2${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" timeout 300 python "$TESTPY"; then echo "PASS $1"; else echo "FAIL $1"; fi; }
run "no compat" ""
for d in "$HEAVY"/tools/cuda-compat/cuda-compat-*/usr/local/cuda-*/compat; do
  [ -d "$d" ] && run "$d" "$d"
done
