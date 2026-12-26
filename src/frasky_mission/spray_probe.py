#!/usr/bin/env python3
"""Measure where an arm routine (SPRAY / APPROACH) puts the arm, in the map frame.

For one mapping entry: publish a base goal (the entry's own goal, optionally shifted along the
base heading), NAV, then run the action while sampling every TF frame's pose in the map frame
at about 10 Hz. Writes <out>/probe_<id>_<tag>.json with the base pose after NAV and, for every
frame, its pose at each sample, plus the camera frames at max end-effector excursion and after.
Evaluation tool only: nothing here reads the simulator ground truth.

    python3 spray_probe.py --json map.json --id 355 --out /out/probe              # entry's robot_pose
    python3 spray_probe.py --json map.json --id 355 --along 0.20 --out /out/probe # 20 cm further ahead
    python3 spray_probe.py --json map.json --id 355 --goal x y yaw_deg --out ...   # explicit goal
"""
import argparse
import json
import math
import os
import sys
import time

import cv2
import rospy
import tf2_ros

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mission import PosePublisher, FrameKeeper, RobotPose, target_pose, set_nav_tolerance, fine_align  # noqa: E402
from routine import StatusWatch, run as run_routine  # noqa: E402


def sample(buf, fixed):
    out = {}
    try:
        frames = buf._getFrameStrings()
    except Exception:
        frames = []
    for f in frames:
        if f == fixed:
            continue
        try:
            t = buf.lookup_transform(fixed, f, rospy.Time(0), rospy.Duration(0.05))
        except Exception:
            continue
        p, q = t.transform.translation, t.transform.rotation
        out[f] = [round(p.x, 4), round(p.y, 4), round(p.z, 4),
                  round(q.x, 5), round(q.y, 5), round(q.z, 5), round(q.w, 5)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--along", type=float, default=0.0, help="shift the goal along the base heading (m)")
    ap.add_argument("--goal", type=float, nargs=3, metavar=("X", "Y", "YAW_DEG"))
    ap.add_argument("--action", default="SPRAY")
    ap.add_argument("--fixed", default="map")
    ap.add_argument("--tag", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--xy-tol", type=float, default=0.0, help="DWA xy_goal_tolerance (m); 0 = unchanged")
    ap.add_argument("--align", action="store_true", help="fine-align the base on the goal after NAV")
    a = ap.parse_args()

    e = {x["id"]: x for x in json.load(open(a.json))}[a.id]
    if a.goal:
        x, y, yaw = a.goal[0], a.goal[1], math.radians(a.goal[2])
        qz, qw, how = math.sin(yaw / 2), math.cos(yaw / 2), "explicit"
    else:
        x, y, qz, qw, how = target_pose(e)
        yaw = 2 * math.atan2(qz, qw)
    x += a.along * math.cos(yaw)
    y += a.along * math.sin(yaw)
    os.makedirs(a.out, exist_ok=True)
    tag = a.tag or ("along%+.2f" % a.along)

    rospy.init_node("spray_probe", anonymous=True)
    buf = tf2_ros.Buffer(rospy.Duration(30))
    tf2_ros.TransformListener(buf)
    rospy.wait_for_service("/robot_frasky/Routine", timeout=120)
    watch, poses, frames, robot = StatusWatch(), PosePublisher(), FrameKeeper(), RobotPose()
    time.sleep(2)
    set_nav_tolerance(a.xy_tol)

    rec = {"id": a.id, "goal": [round(x, 4), round(y, 4), round(math.degrees(yaw), 2)], "goal_from": how,
           "along": a.along, "xy_tol": a.xy_tol, "action": a.action, "grape_pose": e.get("grape_pose", {}).get("position")}
    poses.set(x, y, qz, qw)
    time.sleep(1.0)
    rec["nav"] = run_routine("NAV", watch, a.timeout, "")
    time.sleep(2.0)
    rec["base_after_nav"] = robot.get()
    if rec["nav"] and a.align:
        rec["align"] = fine_align(robot, x, y, yaw)
        rec["base_after_align"] = robot.get()
    rec["tf_after_nav"] = sample(buf, a.fixed)

    samples = []
    frames.start()
    call_t = time.time()
    import threading
    done = {"v": None}
    th = threading.Thread(target=lambda: done.__setitem__("v", run_routine(a.action, watch, a.timeout, "")))
    th.start()
    while th.is_alive():
        samples.append({"t": round(time.time() - call_t, 2), "ee": frames.ee, "tf": sample(buf, a.fixed)})
        time.sleep(0.1)
    th.join()
    rec["action_ok"] = done["v"]
    time.sleep(1.0)
    best, best_d, last, n = frames.stop()
    rec["ee_excursion_m"] = round(best_d, 3)
    rec["base_after_action"] = robot.get()
    rec["samples"] = samples
    stem = os.path.join(a.out, "probe_%d_%s" % (a.id, tag))
    if best is not None:
        cv2.imwrite(stem + "_closest.png", best)
    if last is not None:
        cv2.imwrite(stem + "_last.png", last)
    json.dump(rec, open(stem + ".json", "w"))
    rospy.loginfo("probe %s: nav %s action %s, %d samples, excursion %.2f m",
                  stem, rec["nav"], rec["action_ok"], len(samples), best_d)


if __name__ == "__main__":
    main()
