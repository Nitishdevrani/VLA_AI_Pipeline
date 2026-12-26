#!/bin/bash -l
#SBATCH --job-name=planner_vllm
#SBATCH --account=AIBST_AGROROBT
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=01:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# OpenAI-compatible vLLM server for the text planner (Qwen3.5-9B by default).
# GPU nodes have no internet: weights come from $HEAVY/checkpoints (see setup_planner_env.sh).
# Writes "host port model" to $EXP/planner_<jobid>/endpoint (and the URL to planner_url) once /v1/models answers.
# The server logic lives in vllm_serve.sh (also used by sim_live.sbatch PLANNER=1).
# Submit:  sbatch scripts/cluster/planner_server.sbatch
#          MODEL_DIR=Mistral-7B-Instruct-v0.3 SERVED=mistral-7b sbatch --export=ALL scripts/cluster/planner_server.sbatch
#          quick test: add  --qos=boost_qos_dbg --time=00:30:00
# Overrides (env vars): MODEL_DIR, SERVED, GPU_UTIL (0.40), MAXLEN (8192), MAXSEQS (16, max concurrent sequences).
# Extra vllm flags: EXTRA_ARGS="..." (default skips the vision tower of Qwen3.5: --language-model-only)
set -uo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-/leonardo/home/userexternal/$USER/Project}
source "$PROJ_DIR/scripts/env.sh"
PORT=$((8000 + SLURM_JOB_ID % 1000 + 500))
OUT=$EXP/planner_${SLURM_JOB_ID}
echo "job $SLURM_JOB_ID on $(hostname), port $PORT, model ${MODEL_DIR:-Qwen3.5-9B} as ${SERVED:-qwen3.5-9b}, outputs in $OUT"
# vllm_serve.sh does the module load / venv / offline flags, waits for /v1/models and writes endpoint + planner_url
exec bash "$PROJ_DIR/scripts/cluster/vllm_serve.sh" "$OUT" "$PORT"
