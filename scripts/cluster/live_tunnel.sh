#!/usr/bin/env bash
# Print the command to view a running sim_live job in your laptop's browser.
# Usage (on Leonardo):  scripts/cluster/live_tunnel.sh [jobid]   (default: your newest frasky_live job)
set -euo pipefail
source "$(dirname "$0")/../env.sh"
job=${1:-$(squeue -u "$USER" -h -n frasky_live -o %i | sort -n | tail -1)}
[ -n "$job" ] || { echo "no running frasky_live job"; exit 1; }
ep="$EXP/live_${job}/endpoint"
[ -f "$ep" ] || { echo "job $job has not started yet (squeue -j $job)"; exit 1; }
read -r node port vncport gz < "$ep"
token=$(cat "$EXP/live_${job}/token")
echo "Job $job: simulator on $node, live view on port $port"
echo
echo "On your laptop run:"
echo "  ssh -N -L 8080:${node}:${port} -L 5901:${node}:${vncport} ${USER}@login.leonardo.cineca.it"
echo
echo "Robot cameras + routine buttons:  http://localhost:8080/?t=${token}"
[ "$gz" = 1 ] && echo "Gazebo 3D view (VNC viewer):      localhost:5901   password: ${token:0:8}"
