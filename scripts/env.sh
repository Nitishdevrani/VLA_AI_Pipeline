# Source this in every shell / job script:   source <project>/scripts/env.sh
# Points every cache and heavy-output location at the cluster's large storage,
# so nothing large lands in $HOME.
#   Leonardo (CINECA): /leonardo_work/AIBST_AGROROBT/$USER
#   Alex (NHR@FAU):    anvme workspace "ai_boost"

export PROJ=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

if [ -d /leonardo_work ]; then
  export CLUSTER=leonardo
  export HEAVY=/leonardo_work/AIBST_AGROROBT/$USER
  export SBATCH_ACCOUNT=AIBST_AGROROBT SLURM_ACCOUNT=AIBST_AGROROBT
  # Leonardo ships SingularityPRO, not apptainer
  export CONTAINER=singularity
  export SINGULARITY_CACHEDIR=$HEAVY/cache/singularity
  export SINGULARITY_TMPDIR=$HEAVY/cache/tmp
else
  export CLUSTER=alex
  export HEAVY=$(ws_find -F anvme ai_boost 2>/dev/null || echo /anvme/workspace/v115be23-ai_boost)
  export CONTAINER=apptainer
fi

if [ ! -d "$HEAVY" ]; then
  echo "[env.sh] WARNING: heavy storage $HEAVY not found" >&2
fi

# Python / ML caches
export PIP_CACHE_DIR=$HEAVY/cache/pip
export HF_HOME=$HEAVY/cache/hf
export TORCH_HOME=$HEAVY/cache/torch
export CONDA_PKGS_DIRS=$HEAVY/cache/conda_pkgs
export XDG_CACHE_HOME=$HEAVY/cache

# Containers (images for ROS/Gazebo live in tools/containers)
export APPTAINER_CACHEDIR=$HEAVY/cache/apptainer
export APPTAINER_TMPDIR=$HEAVY/cache/tmp

# ROS / Gazebo
export ROS_LOG_DIR=$HEAVY/cache/ros_logs
export ROS_HOME=$HEAVY/cache/ros_home
export GAZEBO_MODEL_PATH=$HEAVY/sim/models${GAZEBO_MODEL_PATH:+:$GAZEBO_MODEL_PATH}
export GZ_SIM_RESOURCE_PATH=$HEAVY/sim/models:$HEAVY/sim/worlds${GZ_SIM_RESOURCE_PATH:+:$GZ_SIM_RESOURCE_PATH}

# Convenience paths
export DATA=$HEAVY/data
export ROS_WS=$HEAVY/ros_ws
export EXP=$HEAVY/experiments
export CKPT=$HEAVY/checkpoints
export SIF=$HEAVY/tools/containers/frasky_test.sif

mkdir -p "$ROS_HOME" "$HEAVY/cache/tmp" "$EXP" "$HEAVY/tools/containers" 2>/dev/null
