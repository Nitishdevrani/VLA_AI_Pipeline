#!/bin/bash -l
#SBATCH --job-name=deepseek_download
#SBATCH --partition=lrd_all_serial
#SBATCH --cpus-per-task=8
#SBATCH --mem=16G
#SBATCH --time=04:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# DeepSeek V4.1 Flash planner backend, part 2: the weights (about 511 GB, FP8 dense + FP4 experts +
# FP8 Engram tables, MIT licence) into $HEAVY/checkpoints. The 4 h limit of lrd_all_serial may cut it:
# hf download resumes, so just submit it again until it prints "complete".
#   sbatch scripts/cluster/download_deepseek.sbatch
# REPO defaults to deepseek-ai/DeepSeek-V4.1-Flash (the 1017 checkpoint, the one vLLM 0.35's A100
# support was validated with); REPO=deepseek-ai/DeepSeek-V4.1-Flash-1214 gets the December one.
set -euo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
source "$PROJ_DIR/scripts/env.sh"
module load python/3.11.7
: "${HEAVY:?}"; : "${HF_HOME:?}"
REPO=${REPO:-deepseek-ai/DeepSeek-V4.1-Flash}
DEST=$HEAVY/checkpoints/${REPO#*/}
VENV=$HEAVY/envs/vllm035
if [ -x "$VENV/bin/hf" ]; then HFCLI=$VENV/bin/hf; else
  # the venv may not exist yet (setup job still running): use a tiny one just for the CLI
  [ -x "$HEAVY/envs/hfcli/bin/hf" ] || { python3 -m venv "$HEAVY/envs/hfcli"; unset PYTHONPATH;
    "$HEAVY/envs/hfcli/bin/pip" install -q "huggingface_hub[cli,hf_xet]"; }
  HFCLI=$HEAVY/envs/hfcli/bin/hf
fi
unset PYTHONPATH
echo "=== $(date) $REPO -> $DEST"
"$HFCLI" download "$REPO" --local-dir "$DEST" --max-workers 8 --exclude "assets/*" --exclude "*.pdf"
n=$(ls "$DEST"/*.safetensors | wc -l); idx=$(python3 -c "import json;print(len(set(json.load(open('$DEST/model.safetensors.index.json'))['weight_map'].values())))")
du -sh "$DEST"
echo "safetensors files: $n of $idx in the index"
[ "$n" = "$idx" ] && echo "=== $(date) complete" || echo "!!! incomplete: submit again"
