#!/bin/bash
# Restart the Gazebo GUI (VNC view) inside a running sim_live job without touching the simulator.
#   srun --jobid=<J> --overlap -n1 -c1 scripts/cluster/restart_gzclient.sh <J>
source /leonardo/home/userexternal/ndevrani/Project/scripts/env.sh
J=$1; O=$EXP/live_$J; SIMDIR=$HEAVY/sim/Frasky_Vineyard_simulator; XV=$HEAVY/tools/xvfb/root
CWS=/home/frasky_ws_container/catkin_ws/src; DNUM=$((90 + J % 50))
pkill -u $USER -x gzclient; sleep 2
nohup singularity exec --nv --no-mount home,bind-paths --no-home --writable-tmpfs \
 -B $XV:/opt/xvfb -B $XV/usr/bin/xkbcomp:/usr/bin/xkbcomp -B $O/tmp:/tmp \
 --env PATH=/opt/xvfb/usr/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
 --env DISPLAY=:$DNUM --env LIBGL_ALWAYS_SOFTWARE=1 --env GALLIUM_DRIVER=llvmpipe --env __GLX_VENDOR_LIBRARY_NAME=mesa --env vblank_mode=0 --env QT_XCB_GL_INTEGRATION=none --env QT_X11_NO_MITSHM=1 \
 --env ROS_HOME=/out/ros_home --env ROS_LOG_DIR=/out/ros_home/log \
 -B $O:/out -B $O/hosts:/etc/hosts -B $SIMDIR/my_pkgs:$CWS/my_pkgs $SIF \
 bash -c 'export HOME=/home/frasky_ws_container; source /opt/ros/noetic/setup.bash; source $HOME/catkin_ws/devel/setup.bash; source $HOME/catkin_ws/src/ros.env; export GAZEBO_MODEL_PATH=$HOME/catkin_ws/src/frasky_ws/frasky_simulation/worlds/vine_models:$GAZEBO_MODEL_PATH; exec rosrun gazebo_ros gzclient --verbose' \
 > $O/gzclient2.log 2>&1 < /dev/null &
disown
sleep 45
echo "mesh errors: $(grep -ciE 'does not exist|No mesh' $O/gzclient2.log)"
pgrep -u $USER -x gzclient >/dev/null && echo "gzclient running" || { echo "gzclient NOT running"; tail -5 $O/gzclient2.log; }
