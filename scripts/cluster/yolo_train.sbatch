#!/bin/bash -l
#SBATCH --job-name=yolo_train
#SBATCH --account=AIBST_AGROROBT
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:2
#SBATCH --cpus-per-task=32
#SBATCH --mem=200G
#SBATCH --time=16:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# Grape detector fine-tuning, two runs side by side (one A100 each), then a comparison:
#   init_org  : from the organizers' weights (the detector the simulator uses now)
#   init_coco : from a COCO-pretrained model ($COCO in $HEAVY/checkpoints/frasky_yolo, e.g. yolo11m.pt)
# Steps: build the dataset if $DATA has no data.yaml (src/detector/build_dataset.py), train both
# (src/detector/train.py), then for each run's best.pt and the organizers' weights: val on the
# held-out photos and offline recall on the logged simulator frames (src/eval/offline_recall.py).
#   EXP=$HEAVY/experiments/<run> COCO=yolo11m.pt [YOLO_DATA=<dataset dir>] sbatch --export=ALL scripts/cluster/yolo_train.sbatch
set -euo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
# env.sh exports EXP and DATA as the top-level folders, and a shell that sourced it passes them in:
# the dataset is therefore YOLO_DATA, and EXP must be one run's folder, not experiments/ itself.
: "${EXP:?set EXP to the experiment folder}"
RUN_EXP=${EXP%/}
source "$PROJ_DIR/scripts/env.sh"
EXP=$RUN_EXP
[ "$EXP" != "$HEAVY/experiments" ] || { echo "EXP is the experiments root; pass one run folder"; exit 2; }
: "${COCO:?set COCO to the COCO-pretrained weights name, e.g. yolo11m.pt}"
module load python/3.11.7
source "$HEAVY/envs/yolo/bin/activate"
unset PYTHONPATH
export YOLO_CONFIG_DIR=$HEAVY/cache/ultralytics  # settings + font cache off $HOME
export YOLO_OFFLINE=1 HF_HUB_OFFLINE=1           # compute nodes have no internet
mkdir -p "$YOLO_CONFIG_DIR"
DATA=${YOLO_DATA:-$HEAVY/data/processed/grapes_yolo_v1}
ORG=$HEAVY/checkpoints/frasky_yolo/weights_organizers.pt
COCO_PT=$HEAVY/checkpoints/frasky_yolo/$COCO
DIAG=${DIAG:-$HEAVY/experiments/20261212_1417_map_diag/outputs/run1_diag}
GT=$PROJ_DIR/docs/source/simulator/grapes_ground_truth.json
RUNS=$EXP/runs
mkdir -p "$RUNS" "$EXP/eval"
nvidia-smi --query-gpu=name,memory.total --format=csv

if [ ! -s "$DATA/data.yaml" ]; then
  echo "=== $(date) building $DATA"
  python "$PROJ_DIR/src/detector/build_dataset.py" --src "$HEAVY/data/raw/Grapes_Dataset" --out "$DATA" \
    --workers "$SLURM_CPUS_PER_TASK"
fi
cat "$DATA/stats.json" | head -30

echo "=== $(date) training"
cd "$HEAVY/checkpoints/frasky_yolo"  # ultralytics' AMP check loads yolo26n.pt from here (no internet)
python "$PROJ_DIR/src/detector/train.py" --data "$DATA/data.yaml" --model "$ORG" --project "$RUNS" \
  --name init_org --device 0 --workers 14 >"$EXP/train_init_org.log" 2>&1 &
P1=$!
python "$PROJ_DIR/src/detector/train.py" --data "$DATA/data.yaml" --model "$COCO_PT" --project "$RUNS" \
  --name init_coco --device 1 --workers 14 >"$EXP/train_init_coco.log" 2>&1 &
P2=$!
S1=0; S2=0
wait $P1 || S1=$?
wait $P2 || S2=$?
echo "=== $(date) training exit codes: init_org $S1, init_coco $S2"
for f in "$EXP/train_init_org.log" "$EXP/train_init_coco.log"; do echo "== $f"; tr "\r" "\n" <"$f" | tail -n 3; done || true

echo "=== $(date) evaluation"
for W in "$ORG" "$RUNS/init_org/weights/best.pt" "$RUNS/init_coco/weights/best.pt"; do
  [ -s "$W" ] || { echo "missing $W"; continue; }
  case "$W" in "$ORG") T=organizers ;; *) T=$(basename "$(dirname "$(dirname "$W")")") ;; esac
  python - "$W" "$DATA/data.yaml" "$EXP/eval/val_$T.json" <<'EOF'
import json, sys
from ultralytics import YOLO
m = YOLO(sys.argv[1]).val(data=sys.argv[2], split="val", imgsz=640, batch=32, device=0, plots=False, verbose=False)
d = {k: float(v) for k, v in m.results_dict.items()}
json.dump(d, open(sys.argv[3], "w"), indent=1)
print(sys.argv[1], d)
EOF
  python "$PROJ_DIR/src/eval/offline_recall.py" --diag "$DIAG" --gt "$GT" --weights "$W" \
    --out "$EXP/eval/sim_recall_$T.json" | grep -v "^frame"
done
echo "=== $(date) done"
