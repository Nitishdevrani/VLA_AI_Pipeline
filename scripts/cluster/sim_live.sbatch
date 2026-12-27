#!/bin/bash -l
#SBATCH --job-name=frasky_live
#SBATCH --account=AIBST_AGROROBT
#SBATCH --partition=boost_usr_prod
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# Headless Frasky simulator on a Leonardo Booster node, with a live web view of the cameras.
#   - Xvfb gives Gazebo a display; cameras render with Mesa on the CPU (A100s have no graphics).
#   - live_view.py serves MJPEG streams + status + routine buttons on $PORT.
#   - GZCLIENT=1 also runs the Gazebo GUI on the virtual display, shared by x11vnc on $PORT+1.
#     Off by default: gzclient currently dies on Xvfb with a GLX BadWindow error (29 Nov, open issue).
#   - Xvfb/x11vnc are not in the image or on Leonardo: they come from Ubuntu 20.04 debs unpacked in
#     $HEAVY/tools/xvfb/root (see docs/ANVME_RECORD.md) and are bound in at /opt/xvfb.
#   - MAPPING=1 also starts mapping.launch (YOLO on the GPU), so /robot_frasky/detection_img fills.
#   - PLANNER=1 also starts the planner's vLLM server on the host side (vllm_serve.sh, GPU_UTIL 0.40),
#     ready after ~3-4 min; its URL goes to $OUT/planner_url. Don't combine with MAPPING=1 when the
#     executor (python3 -m vinepilot.execute) should start perception itself.
#     live_view.py then shows an instruction box (plan preview + Run); it reads $OUT/planner_url on each
#     request and $OUT/crop_map_db/test_mapping.json fresh each time; runs go to $OUT/runs/<timestamp>/.
#   - SEED_MAP=<file> copies that mapping JSON over $OUT/crop_map_db/test_mapping.json at job start, so the
#     planner box can be demoed without running MAP first (e.g. results/20261124_0209_laptop_map/test_mapping.json).
#   - ROUTE=<file> replaces the organizers' MAP route (husky_nav_out.json), e.g. configs/routes/husky_nav_close.json.
#   - Detector: by default our fine-tuned YOLO11m from COCO ($HEAVY/checkpoints/frasky_yolo/finetune_init_coco.pt,
#     results/20261215_2136_detector_compare: 261-262/270 real grapes vs 230-243, no stuck navigation in 3 runs) is bound
#     over frasky_detection/config/weights.pt (copied to $OUT/weights.pt, sha256 in the log), for MAPPING=1 and for
#     anything started through $OUT/inctr.sh (executor, mapping.launch). WEIGHTS=<file.pt> picks another file (class 0
#     must be 'grape'), WEIGHTS=init_org the fine-tuned YOLOv8m from the organizers' weights (finetune_init_org.pt),
#     WEIGHTS=organizers the organizers' copy (checkpoints/frasky_yolo/weights_organizers.pt),
#     WEIGHTS=image the image's own file untouched. The node reads $(rospack find frasky_detection)/config/weights.pt.
#   - CALIB: camera calibration bound over autonomous_task/robots/frasky/config/chain.yaml. Default
#     configs/sim_calibration/chain.yaml (matches the simulated camera); CALIB=image keeps the image's own file.
#     Maps made with one calibration must not be sprayed with the other (goals differ by one grape).
#   - AUTOMAP=1 (needs MAPPING=1) runs one unattended mapping pass and ends the job:
#     wait for the detector, `gz physics -u ${PHYS_HZ:-400}` (real-time factor ~0.4), diag_logger.py, HOMING + MAP,
#     stop mapping.launch, copy the map to $OUT/result/, score it with src/eval/score_mapping.py ($OUT/result/metrics.json).
#   - TASK=<file.sh> runs that script in the container once the simulator is up (ROS env, src/ on PYTHONPATH, output
#     folder /out, TASK_ARGS passed on, PLAN=<file> copied to /out/plan.json), then ends the job. E.g. scripts/cluster/task_execute.sh.
#   - $OUT/inctr.sh runs a command in this job's container with the ROS env and src/ on PYTHONPATH:
#     srun -X --jobid=<jobid> --overlap $OUT/inctr.sh "exec python3 -m vinepilot.execute /out/plan.json ..."
#     (-X and exec: one Ctrl-C then reaches the executor, which stops the robot; see docs/LEONARDO_SETUP.md)
# Submit:   sbatch scripts/cluster/sim_live.sbatch            (or: MAPPING=1 / PLANNER=1 sbatch --export=ALL ...)
# Then:     scripts/cluster/live_tunnel.sh <jobid>             prints the ssh tunnel command to run on your laptop
set -uo pipefail
PROJ_DIR=${SLURM_SUBMIT_DIR:-/leonardo/home/userexternal/$USER/Project}
source "$PROJ_DIR/scripts/env.sh"
unset SLURM_EXPORT_ENV

SIMDIR=$HEAVY/sim/Frasky_Vineyard_simulator
OUT=$EXP/live_${SLURM_JOB_ID}
PORT=$((8000 + SLURM_JOB_ID % 1000))
VNCPORT=$((PORT + 1))
GZCLIENT=${GZCLIENT:-0}
mkdir -p "$OUT/ros_home" "$OUT/tmp/.X11-unix"
chmod 1777 "$OUT/tmp/.X11-unix"
( umask 077; head -c 12 /dev/urandom | base64 | tr -d '/+=' > "$OUT/token" )
TOKEN=$(cat "$OUT/token")
CWS=/home/frasky_ws_container/catkin_ws/src
CMDB=$CWS/frasky_ws/frasky_detection/crop_map_db
echo "job $SLURM_JOB_ID on $(hostname), outputs in $OUT"
printf '%s %s %s %s\n' "$(hostname)" "$PORT" "$VNCPORT" "$GZCLIENT" > "$OUT/endpoint"

# own /etc/hosts (the image's is empty once site bind paths are off)
printf '127.0.0.1 localhost %s\n::1 localhost ip6-localhost\n' "$(hostname)" > "$OUT/hosts"

# writable copy of the map database folder, with the organizers' starting files
$CONTAINER exec --no-mount home,bind-paths --no-home -B "$OUT":/out "$SIF" cp -r "$CMDB" /out/crop_map_db 2>&1 | grep -v WARNING
cp "$SIMDIR/test_mapping.json"      "$OUT/crop_map_db/test_mapping.json"
cp "$SIMDIR/mapping_first_row.json" "$OUT/crop_map_db/mapping_first_row.json"
if [ -n "${SEED_MAP:-}" ]; then
  cp "$SEED_MAP" "$OUT/crop_map_db/test_mapping.json" && echo "map seeded from $SEED_MAP" \
    || echo "!!! SEED_MAP $SEED_MAP could not be copied"
  # pictures of the grapes beside the map (mapping.build_map --pictures <folder of the map>/rows)
  [ -d "$(dirname "$SEED_MAP")/rows" ] && cp -r "$(dirname "$SEED_MAP")/rows" "$OUT/crop_map_db/grape_pictures"
fi
# crop_map_db writes a timestamped copy to time/ on every store; the image has no such folder
mkdir -p "$OUT/crop_map_db/time"

ROUTE=${ROUTE:-$SIMDIR/husky_nav_out.json}
[ -f "$ROUTE" ] || { echo "!!! ROUTE $ROUTE not found"; exit 1; }
cp "$ROUTE" "$OUT/route.json"; echo "MAP route: $ROUTE"

WBIND=()
WEIGHTS=${WEIGHTS:-$HEAVY/checkpoints/frasky_yolo/finetune_init_coco.pt}
[ "$WEIGHTS" = init_org ] && WEIGHTS=$HEAVY/checkpoints/frasky_yolo/finetune_init_org.pt
[ "$WEIGHTS" = init_coco ] && WEIGHTS=$HEAVY/checkpoints/frasky_yolo/finetune_init_coco.pt
[ "$WEIGHTS" = organizers ] && WEIGHTS=$HEAVY/checkpoints/frasky_yolo/weights_organizers.pt
if [ "$WEIGHTS" = image ]; then
  echo "detector weights: the image's own frasky_detection/config/weights.pt"
else
  [ -s "$WEIGHTS" ] || { echo "!!! WEIGHTS $WEIGHTS not found"; exit 1; }
  cp "$WEIGHTS" "$OUT/weights.pt"
  WBIND=(-B "$OUT/weights.pt":$CWS/frasky_ws/frasky_detection/config/weights.pt)
  echo "detector weights: $WEIGHTS sha256 $(sha256sum "$OUT/weights.pt" | cut -c1-16)"
fi

CBIND=()
CALIB=${CALIB:-$PROJ_DIR/configs/sim_calibration/chain.yaml}
if [ "$CALIB" != image ]; then
  [ -s "$CALIB" ] || { echo "!!! CALIB $CALIB not found"; exit 1; }
  cp "$CALIB" "$OUT/chain.yaml"
  CBIND=(-B "$OUT/chain.yaml":$CWS/frasky_ws/autonomous_task/robots/frasky/config/chain.yaml)
fi
echo "camera calibration: $CALIB"

# Jobs can share a node (host network): per-job display, ROS master and Gazebo master ports.
# Two jobs on lrdn2674 both took 11311 and the second simulator died (72429/72430, 16 Dec).
DNUM=$((100 + SLURM_JOB_ID % 900))
RPORT=$((20000 + SLURM_JOB_ID % 1000)); GPORT=$((21000 + SLURM_JOB_ID % 1000))
XV=$HEAVY/tools/xvfb/root
CTR=($CONTAINER exec --nv --no-mount home,bind-paths --no-home --writable-tmpfs
  -B "$XV":/opt/xvfb -B "$XV/usr/bin/xkbcomp":/usr/bin/xkbcomp -B "$OUT/tmp":/tmp
  --env PATH=/opt/xvfb/usr/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  # --nv makes libglvnd pick NVIDIA's GLX: it worked on lrdn0064 but crashed gzserver on lrdn0111
  # (X_GLXCreateContext BadValue), and NVIDIA GL froze the camera on the laptop. Force Mesa; CUDA keeps the GPU.
  --env DISPLAY=:$DNUM --env LIBGL_ALWAYS_SOFTWARE=1 --env GALLIUM_DRIVER=llvmpipe --env __GLX_VENDOR_LIBRARY_NAME=mesa
  --env LP_NUM_THREADS=$SLURM_CPUS_PER_TASK
  --env ROS_HOME=/out/ros_home --env ROS_LOG_DIR=/out/ros_home/log
  -B "$OUT":/out -B "$OUT/hosts":/etc/hosts
  -B "$OUT/crop_map_db":$CMDB
  -B "$OUT/route.json":$CWS/frasky_ws/autonomous_task/robots/frasky/tasks/husky_nav_out.json
  -B "$SIMDIR/my_pkgs":$CWS/my_pkgs
  -B "$PROJ_DIR/src":/src
  ${WBIND[@]+"${WBIND[@]}"}
  ${CBIND[@]+"${CBIND[@]}"}
  "$SIF")
# ros.env sets ROS_MASTER_URI to :11311, so the per-job ports are exported after it
ROSENV='export HOME=/home/frasky_ws_container; source /opt/ros/noetic/setup.bash; source $HOME/catkin_ws/devel/setup.bash; source $HOME/catkin_ws/src/ros.env'"; export ROS_MASTER_URI=http://127.0.0.1:$RPORT GAZEBO_MASTER_URI=http://127.0.0.1:$GPORT"
inctr() { "${CTR[@]}" bash -c "$ROSENV; $1"; }
GPUENV='export LD_PRELOAD=/.singularity.d/libs/libcuda.so.1'

# wrapper for running commands in this job's container from outside (srun --jobid=... --overlap)
{
  echo '#!/bin/bash'
  echo "# Job $SLURM_JOB_ID: run \$1 in the simulator container (ROS env, src/ on PYTHONPATH, /out = $OUT)."
  echo "#   srun --jobid=$SLURM_JOB_ID --overlap $OUT/inctr.sh 'rostopic list'"
  printf 'exec %q' "$(command -v "$CONTAINER")"; printf ' %q' "${CTR[@]:1}"
  printf ' bash -c %q"$1"\n' "$ROSENV; export PYTHONPATH=/src:\$PYTHONPATH; "
} > "$OUT/inctr.sh"
chmod +x "$OUT/inctr.sh"

# --- virtual display. Only Xvfb/x11vnc get the extra libraries: on everything else
# LD_LIBRARY_PATH must stay the image's own (it carries the ROS paths).
XLIB=/opt/xvfb/usr/lib/x86_64-linux-gnu:/opt/xvfb/lib/x86_64-linux-gnu
"${CTR[@]}" env LD_LIBRARY_PATH=$XLIB Xvfb :$DNUM -screen 0 1600x900x24 -nolisten tcp -xkbdir /usr/share/X11/xkb \
  >"$OUT/xvfb.log" 2>&1 &
XVFB_PID=$!
sleep 3
kill -0 $XVFB_PID 2>/dev/null || { echo "!!! Xvfb failed:"; cat "$OUT/xvfb.log"; exit 1; }

cleanup() {
  echo "=== $(date) shutting down"
  kill ${PLAN_PID:-} ${ASR_PID:-} 2>/dev/null   # TERM: background jobs of a script ignore SIGINT, and vllm_serve.sh traps TERM
  kill -INT ${MAPL_PID:-} ${LIVE_PID:-} ${GZC_PID:-} ${VNC_PID:-} $SIM_PID 2>/dev/null; sleep 15
  kill -9 ${MAPL_PID:-} ${LIVE_PID:-} ${GZC_PID:-} ${VNC_PID:-} ${PLAN_PID:-} $SIM_PID 2>/dev/null
  kill $XVFB_PID 2>/dev/null
}
trap cleanup EXIT TERM

if [ "${PLANNER:-0}" = 1 ]; then
  PPORT=$((PORT + 500))
  echo "=== $(date) planner (vLLM) on $(hostname):$PPORT, log $OUT/planner.log"
  EXTRA_ARGS="${EXTRA_ARGS-}" MAXSEQS="${MAXSEQS:-64}" ENDPOINT_FILE="$OUT/planner_endpoint" \
    bash "$PROJ_DIR/scripts/cluster/vllm_serve.sh" "$OUT" "$PPORT" >"$OUT/planner.log" 2>&1 &
  PLAN_PID=$!
  echo "=== $(date) speech to text (Whisper) on $(hostname):$((PPORT + 1)), log $OUT/speech.log"
  "$HEAVY/envs/vllm/bin/python" "$PROJ_DIR/src/speech/asr_server.py" --model "$HEAVY/checkpoints/whisper-large-v3" \
    --port $((PPORT + 1)) --url-file "$OUT/speech_url" >"$OUT/speech.log" 2>&1 &
  ASR_PID=$!
fi

echo "=== $(date) simulator"
inctr "roslaunch frasky_simulation frasky_simulation.launch gui:=false rviz:=false joystick:=false" \
  >"$OUT/sim_roslaunch.log" 2>&1 &
SIM_PID=$!
up=0
for i in $(seq 1 60); do
  sleep 10
  kill -0 $SIM_PID 2>/dev/null || { echo "!!! simulator exited early, tail of sim_roslaunch.log:"; tail -30 "$OUT/sim_roslaunch.log"; exit 1; }
  if inctr "rostopic list 2>/dev/null | grep -q /robot_frasky/camera/color/image_raw" 2>/dev/null; then
    echo "=== camera up after $((i*10)) s"; up=1; break; fi
done
[ $up = 1 ] || { echo "!!! camera topic never appeared"; exit 1; }

echo "=== $(date) live view on http://$(hostname):$PORT/"
inctr "python3 /src/frasky_mission/live_view.py --port $PORT --token $TOKEN" >"$OUT/live_view.log" 2>&1 &
LIVE_PID=$!

if [ "$GZCLIENT" = 1 ]; then
  echo "=== $(date) Gazebo GUI on the virtual display, VNC on $(hostname):$VNCPORT"
  # the launch file adds vine_models to the model path only for gzserver
  inctr "export GAZEBO_MODEL_PATH=\$HOME/catkin_ws/src/frasky_ws/frasky_simulation/worlds/vine_models:\$GAZEBO_MODEL_PATH; rosrun gazebo_ros gzclient --verbose" >"$OUT/gzclient.log" 2>&1 &
  GZC_PID=$!
  "${CTR[@]}" env LD_LIBRARY_PATH=$XLIB x11vnc -storepasswd "$TOKEN" /out/vncpass >/dev/null 2>&1
  "${CTR[@]}" env LD_LIBRARY_PATH=$XLIB x11vnc -display :$DNUM -rfbport $VNCPORT -rfbauth /out/vncpass \
    -forever -shared -noxdamage -quiet >"$OUT/x11vnc.log" 2>&1 &
  VNC_PID=$!
fi

if [ "${MAPPING:-0}" = 1 ]; then
  echo "=== $(date) mapping.launch (YOLO)"
  inctr "$GPUENV; roslaunch --screen frasky_detection mapping.launch" >"$OUT/mapping_launch.log" 2>&1 &
  MAPL_PID=$!
fi

if [ "${AUTOMAP:-0}" = 1 ]; then
  [ "${MAPPING:-0}" = 1 ] || { echo "!!! AUTOMAP=1 needs MAPPING=1"; exit 1; }
  mkdir -p "$OUT/result"
  ( while kill -0 $SIM_PID 2>/dev/null; do inctr "timeout 5 gz stats -p 2>/dev/null | tail -1" 2>/dev/null | grep -v WARNING >>"$OUT/gzstats.log"; sleep 60; done ) &
  ready=0
  for i in $(seq 1 30); do
    sleep 10
    grep -q Traceback "$OUT/mapping_launch.log" && { echo "!!! detector crashed:"; grep -A12 Traceback "$OUT/mapping_launch.log" | head -30; exit 1; }
    if inctr "timeout 8 rostopic echo -n1 /robot_frasky/frasky_detection/crop_data >/dev/null 2>&1"; then ready=1; break; fi
  done
  if [ $ready = 1 ]; then echo "=== $(date) detector publishing after $((i*10)) s"
  else echo "!!! no crop_data message in 5 min, starting MAP anyway; tail of mapping_launch.log:"; tail -15 "$OUT/mapping_launch.log"; fi
  inctr "export PYTHONPATH=/src:\$PYTHONPATH; cd /src/frasky_mission && python3 diag_logger.py --out /out/diag --every-n 2" >"$OUT/diag_logger.log" 2>&1 &
  DIAG_PID=$!
  sleep 15
  echo "=== $(date) HOMING + MAP (physics ${PHYS_HZ:-400} Hz)"
  inctr "gz physics -u ${PHYS_HZ:-400}; sleep 2; cd /src/frasky_mission && python3 routine.py HOMING MAP --timeout 10800 --log /out/routines.jsonl" \
    >"$OUT/map_routines.log" 2>&1
  echo "=== $(date) routines done:"; cat "$OUT/routines.jsonl"
  # MAP reports "done" even when move_base gave up on a goal and a lane was never driven: drive again (the frames of
  # all passes are combined by mapping.build_map), at most MAP_PASSES passes
  NAB=$(grep -ac "goal finished with state: ABORTED" "$OUT/sim_roslaunch.log"); LAST=0; PASS=1
  while [ "$NAB" -gt "$LAST" ] && [ $PASS -lt ${MAP_PASSES:-3} ]; do
    PASS=$((PASS + 1)); LAST=$NAB
    echo "!!! $(date) navigation aborted $NAB goal(s): MAP pass $PASS"
    inctr "rosservice call /move_base/clear_costmaps '{}' >/dev/null; cd /src/frasky_mission && python3 routine.py BASE_HOME MAP --timeout 10800 --log /out/routines.jsonl" \
      >>"$OUT/map_routines.log" 2>&1
    NAB=$(grep -ac "goal finished with state: ABORTED" "$OUT/sim_roslaunch.log")
  done
  echo "move_base goals aborted during the run: $NAB, MAP passes: $PASS"; echo "$NAB" > "$OUT/result/nav_aborts.txt"
  sleep 5
  inctr "pkill -INT -f diag_logger.py; pkill -INT -f mapping.launch" 2>/dev/null
  sleep 30; kill ${DIAG_PID:-} 2>/dev/null
  cp "$OUT"/crop_map_db/test_mapping*.json "$OUT/result/" 2>/dev/null
  cp "$OUT"/crop_map_db/testMap.json "$OUT/result/" 2>/dev/null
  PY=$HEAVY/envs/yolo/bin/python; [ -x "$PY" ] || PY=python3
  module load python/3.11.7 >/dev/null 2>&1
  "$PY" "$PROJ_DIR/src/eval/score_mapping.py" "$OUT/result/test_mapping.json" --json "$OUT/result/metrics.json" | tee "$OUT/result/score.txt"
  # second stage: grapes from every logged frame, ids read from the number signs
  ( cd "$PROJ_DIR/src" && "$PY" -m mapping.build_map --diag "$OUT/diag" --raw "$OUT/result/test_mapping.json" \
      --weights "$OUT/weights.pt" --pictures "$OUT/result/rows" --out "$OUT/result/mapping.json" ) 2>&1 | tee "$OUT/result/build_map.log"
  "$PY" "$PROJ_DIR/src/eval/score_map_ids.py" "$OUT/result/mapping.json" | tee -a "$OUT/result/score.txt"
  echo "=== $(date) AUTOMAP finished"
  exit 0
fi

if [ -n "${TASK:-}" ]; then
  cp "$TASK" "$OUT/task.sh"
  if [ -n "${SPOKEN:-}" ]; then   # folder with recordings: the whole pipeline by voice (task_speech.sh)
    cp -r "$SPOKEN" "$OUT/spoken"; cp "$PROJ_DIR/scripts/cluster/task_speech.py" "$OUT/"; TASK_ARGS="$PORT /out/spoken"
  fi
  [ -z "${PLAN:-}" ] || cp "$PLAN" "$OUT/plan.json"
  echo "=== $(date) task $TASK ${TASK_ARGS:-}"
  inctr "export PYTHONPATH=/src:\$PYTHONPATH; bash /out/task.sh ${TASK_ARGS:-}" >"$OUT/task.log" 2>&1
  echo "=== $(date) task ended with $?"; tail -5 "$OUT/task.log"
  exit 0
fi

# speed log every minute; keep the job alive until the time limit or scancel
while kill -0 $SIM_PID 2>/dev/null; do
  inctr "timeout 5 gz stats -p 2>/dev/null | tail -1" 2>/dev/null | grep -v WARNING >>"$OUT/gzstats.log"
  sleep 60
done
echo "!!! simulator exited, tail of sim_roslaunch.log:"; tail -30 "$OUT/sim_roslaunch.log"
