#!/bin/bash -l
#SBATCH --job-name=frasky_build_sif
#SBATCH --partition=lrd_all_serial
#SBATCH --cpus-per-task=8
#SBATCH --mem=30G
#SBATCH --time=02:00:00
#SBATCH --output=/leonardo_work/AIBST_AGROROBT/%u/experiments/%x_%j.log
#
# Convert the organizers' Docker save (frasky_test.tar.gz, an OCI layout) into a SIF.
# docker-archive/oci-archive readers fail on this Docker-25+ save, so unpack the OCI layout
# and build from oci://<dir> instead.   Submit:  sbatch scripts/cluster/build_sif.sbatch
set -euo pipefail
source "${SLURM_SUBMIT_DIR:-$PWD}/scripts/env.sh"
TGZ=$HEAVY/sim/Frasky_Vineyard_simulator/frasky_test.tar.gz
OCI=$HEAVY/cache/tmp/frasky_oci
echo "=== $(date) unpacking $TGZ"
rm -rf "$OCI"; mkdir -p "$OCI"
tar xzf "$TGZ" -C "$OCI"
cat "$OCI/index.json"; echo
echo "=== $(date) building $SIF"
# Some folders in the image (e.g. ~/.gazebo) are root-owned with mode 700/744, so they cannot be
# entered as a normal user. Go through a sandbox (owned by us after a rootless build) and open them up.
SBX=$HEAVY/cache/tmp/frasky_sandbox
rm -rf "$SBX"
$CONTAINER build --force --sandbox "$SBX" "oci://$OCI"
rm -rf "$OCI"
# Gazebo also writes run files into ~/.gazebo (through --writable-tmpfs), which needs write permission
# on the folder itself, so the container home is made world-writable.
chmod -R a+rwX "$SBX/home" 2>/dev/null || true
chmod -R u+rwX,go+rX "$SBX/root" 2>/dev/null || true
echo "unreadable paths left under /home: $(find "$SBX/home" ! -perm -o+r 2>/dev/null | wc -l)"
$CONTAINER build --force "$SIF.new" "$SBX"
mv -f "$SIF.new" "$SIF"
chmod -R u+w "$SBX"; rm -rf "$SBX"
ls -l "$SIF"
echo "=== check for X tools inside the image"
$CONTAINER exec "$SIF" bash -c 'for b in Xvfb x11vnc xvfb-run gzserver gzclient roslaunch python3; do printf "%-10s %s\n" $b "$(command -v $b || echo MISSING)"; done; python3 -c "import cv2; print(\"cv2\", cv2.__version__)"'
echo "=== $(date) done"
