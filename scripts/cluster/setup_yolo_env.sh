#!/bin/bash -l
#SBATCH --job-name=yolo_setup
#SBATCH --partition=lrd_all_serial
#SBATCH --cpus-per-task=8
#SBATCH --mem=30G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# One-time setup of the YOLO training env: $HEAVY/envs/yolo (ultralytics + albumentations, torch 2.13 cu129,
# the same torch build as envs/vllm, which runs on Leonardo's CUDA 12.2 driver). Needs internet, so it runs
# on lrd_all_serial:    sbatch scripts/cluster/setup_yolo_env.sh
# Also copies the organizers' detector weights out of the simulator container to
# $HEAVY/checkpoints/frasky_yolo/weights_organizers.pt and prints what they were trained with.
set -euo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
source "$PROJ_DIR/scripts/env.sh"
module load python/3.11.7
: "${HEAVY:?}"; : "${PIP_CACHE_DIR:?}"
VENV=$HEAVY/envs/yolo
export YOLO_CONFIG_DIR=$HEAVY/cache/ultralytics  # ultralytics settings off $HOME
echo "=== $(date) venv $VENV"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
source "$VENV/bin/activate"
unset PYTHONPATH   # the py-pip module puts its own pip on PYTHONPATH and breaks the venv pip
pip install --upgrade pip
pip install torch==2.13.0 torchvision==0.28.0 --index-url https://download.pytorch.org/whl/cu129
# same ultralytics as the simulator container, so the trained weights load there (falls back to latest)
ULTRA=${ULTRA:-8.4.174}
pip install "ultralytics==$ULTRA" albumentations opencv-python-headless --extra-index-url https://download.pytorch.org/whl/cu129 \
  || pip install ultralytics albumentations opencv-python-headless --extra-index-url https://download.pytorch.org/whl/cu129
pip list 2>/dev/null | grep -Ei '^(torch|torchvision|ultralytics|albumentations|opencv|numpy) ' || true

W=$HEAVY/checkpoints/frasky_yolo
mkdir -p "$W"
if [ ! -s "$W/weights_organizers.pt" ]; then
  $CONTAINER exec --no-mount home,bind-paths --no-home -B "$W":/w "$SIF" \
    cp /home/frasky_ws_container/catkin_ws/src/frasky_ws/frasky_detection/config/weights.pt /w/weights_organizers.pt
fi
sha256sum "$W/weights_organizers.pt"
python - "$W/weights_organizers.pt" <<'EOF'
import sys
from ultralytics.nn.tasks import torch_safe_load  # maps the old ultralytics.yolo module paths (v8.0)
ck, _ = torch_safe_load(sys.argv[1])
print("keys:", sorted(ck.keys()))
for k in ("date", "version", "license", "epoch", "best_fitness"):
    print(k, ":", ck.get(k))
ta = ck.get("train_args") or {}
for k in ("model", "data", "epochs", "imgsz", "batch", "optimizer", "lr0", "mosaic", "scale", "degrees",
          "hsv_s", "fliplr", "pretrained", "name"):
    print("train_args.%s = %r" % (k, ta.get(k)))
m = ck.get("model") or ck.get("ema")
if m is not None:
    print("yaml:", getattr(m, "yaml", {}).get("yaml_file"), "scale:", getattr(m, "yaml", {}).get("scale"),
          "names:", getattr(m, "names", None), "params: %.2fM" % (sum(p.numel() for p in m.parameters()) / 1e6))
EOF
du -sh "$VENV"
echo "=== $(date) done"
