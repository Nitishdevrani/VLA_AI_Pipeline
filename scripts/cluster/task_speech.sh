#!/bin/bash
# See task_speech.py. TASK_ARGS="<folder with .wav, below /out>"; PORT comes from the job.
mkdir -p /out/speech_run
python3 /src/frasky_mission/tf_logger.py --out /out/speech_run/tf.jsonl --frames frasky_panda_NE \
  frasky_realsense_optical_frame robot_frasky/C_1 robot_frasky/C_2 base_link >/dev/null 2>&1 & T=$!
python3 /out/task_speech.py "$1" /out/token "$2" /out/speech_run; code=$?
kill -INT $T; sleep 2; kill $T 2>/dev/null
exit $code
