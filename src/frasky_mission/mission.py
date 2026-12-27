#!/usr/bin/env python3
"""Run Frasky missions from a mapping JSON: NAV to a grape, then APPROACH (Task 2) or SPRAY (Task 3).

For each selected entry:
  1. target = its robot_pose (map frame). Entries whose robot_pose is all zeros (the estimator
     sometimes leaves it empty) get a pose derived from grape_pose with FACE_POSE: same x, out in
     the corridor, heading along the row so the side camera (base -y) faces the grape.
  2. publish the target continuously on /orchestrator/robot_pose (frame_id "robot_pose"),
     call NAV and wait for routine_status false -> true -> false.
  3. call the action routine and wait. While it runs, keep camera frames; save the one taken
     when the end-effector was furthest from its start pose (the arm's closest look), plus the
     last frame, as <out>/<id>.png and <out>/frames/<id>_*.png.
One JSON line per grape goes to <out>/mission_log.jsonl.

Speed: the CPU YOLO needs a slow sim only while perception runs, so NAV runs at --rtf-nav and the
action at --rtf-act (set with `gz physics -u`). Run inside the simulator container with
navigation.launch already up:

    python3 mission.py --json test_mapping.json --action APPROACH --out /tmp/monitoring --all
    python3 mission.py --json test_mapping.json --action SPRAY --out /tmp/spray --ids 42
"""
import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time

import cv2
import numpy as np
import rospy
from geometry_msgs.msg import PoseStamped
from sensor_msgs.msg import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/, for vinepilot

from routine import StatusWatch, run as run_routine
from vinepilot import parking
from vinepilot.vineyard import goal_pose, FACE_POSE  # noqa: F401

POSE_TOPIC = "/orchestrator/robot_pose"
CAM_TOPIC = "/robot_frasky/camera/color/image_raw"
EE_TOPIC = "/robot_frasky/franka_ee_pose"
SLAM_TOPIC = "/auto2ark/ark_bridge/slam_estimated_pose_stamped"


def target_pose(e):
    """(x, y, qz, qw, how) in the map frame for one mapping entry."""
    g = goal_pose(e)
    if g is None:
        raise ValueError("entry %s has neither a robot_pose nor a grape_pose" % e.get("id"))
    return g


class PosePublisher:
    def __init__(self):
        self.pub = rospy.Publisher(POSE_TOPIC, PoseStamped, queue_size=1)
        self.msg = None
        self.lock = threading.Lock()
        rospy.Timer(rospy.Duration(0.05), self._tick)

    def set(self, x, y, qz, qw):
        m = PoseStamped()
        m.header.frame_id = "robot_pose"
        m.pose.position.x, m.pose.position.y = x, y
        m.pose.orientation.z, m.pose.orientation.w = qz, qw
        with self.lock:
            self.msg = m

    def _tick(self, _):
        with self.lock:
            if self.msg is not None:
                self.msg.header.stamp = rospy.Time.now()
                self.pub.publish(self.msg)


CAM_FRAME = "frasky_realsense_optical_frame"
MAP_FRAME = "robot_frasky/world"
CAM_K = (337.22, 320.5, 240.5)  # focal length and image centre of the simulated camera, px
CUT = (0.13, 0.17)              # m, half width and height of the close-up around a grape


def project(cam, p):
    """(px right of the centre, px below it, distance) of map point p for a camera pose [x y z qx qy qz qw]."""
    x, y, z, w = cam[3:]
    d = [p[i] - cam[i] for i in range(3)]
    R = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    c = [sum(R[i][k] * d[i] for i in range(3)) for k in range(3)]
    if c[2] <= 0.05:
        return None
    return CAM_K[0] * c[0] / c[2], CAM_K[0] * c[1] / c[2], c[2]


def close_up_box(seen, width=640, height=480):
    """(x0, y0, x1, y1) of the close-up for a projected grape, or None if it does not fit into the image."""
    if seen is None:
        return None
    u, v = CAM_K[1] + seen[0], CAM_K[2] + seen[1]
    w, h = CUT[0] * CAM_K[0] / seen[2], CUT[1] * CAM_K[0] / seen[2]
    box = int(u - w), int(v - h), int(u + w), int(v + h)
    return box if box[0] >= 0 and box[1] >= 0 and box[2] <= width and box[3] <= height else None


class FrameKeeper:
    """Keeps the latest camera frame; during an action, remembers the frame at max EE excursion. With a target
    (the grape's map position), it instead cuts a close-up of that grape from the closest frame that shows all of it:
    the camera sits ~15 cm beside the nozzle, so at full reach it looks at the neighbour."""

    def __init__(self):
        self.latest = None
        self.ee = None
        self.recording = False
        self.best = None
        self.best_d = -1.0
        self.start_ee = None
        self.n = 0
        self.target, self.target_best, self.target_d, self.tf = None, None, None, None
        rospy.Subscriber(CAM_TOPIC, Image, self._img, queue_size=1, buff_size=2 ** 24)
        rospy.Subscriber(EE_TOPIC, PoseStamped, self._ee, queue_size=1)

    def _img(self, m):
        a = np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, -1)
        self.latest = a[..., ::-1].copy() if m.encoding.lower().startswith("rgb") else a.copy()
        if self.recording and self.ee is not None:
            self.n += 1
            if self.start_ee is None:
                self.start_ee = self.ee
            d = math.dist(self.ee, self.start_ee)
            if d > self.best_d:
                self.best_d, self.best = d, self.latest
            self._see_target(m.header.stamp)

    def _see_target(self, stamp):
        if self.target is None:
            return
        try:
            t = self.tf.lookup_transform(MAP_FRAME, CAM_FRAME, stamp, rospy.Duration(0.05)).transform
        except Exception:  # this frame is not judged
            return
        v, q = t.translation, t.rotation
        s = project([v.x, v.y, v.z, q.x, q.y, q.z, q.w], self.target)
        box = close_up_box(s, self.latest.shape[1], self.latest.shape[0])
        if box and (self.target_d is None or s[2] < self.target_d):
            x0, y0, x1, y1 = box
            self.target_d = s[2]
            self.target_best = cv2.resize(self.latest[y0:y1, x0:x1], (int(480 * CUT[0] / CUT[1]), 480),
                                          interpolation=cv2.INTER_CUBIC)

    def _ee(self, m):
        p = m.pose.position
        self.ee = (p.x, p.y, p.z)

    def start(self, target=None):
        if target is not None and self.tf is None:
            import tf2_ros
            self.tf = tf2_ros.Buffer(rospy.Duration(10))
            self.tf_listener = tf2_ros.TransformListener(self.tf)
        self.target, self.target_best, self.target_d = target, None, None
        self.best, self.best_d, self.start_ee, self.n = None, -1.0, None, 0
        self.recording = True

    def stop(self):
        self.recording = False
        return self.best if self.target_best is None else self.target_best, self.best_d, self.latest, self.n


class RobotPose:
    """The base's estimated map pose, to log where the robot actually stopped."""

    def __init__(self):
        self.pose = None
        self.trail = []  # poses every 5 cm, oldest first
        rospy.Subscriber(SLAM_TOPIC, PoseStamped, self._cb, queue_size=1)

    def _cb(self, m):
        p, q = m.pose.position, m.pose.orientation
        self.pose = (p.x, p.y, 2 * math.atan2(q.z, q.w))
        if not self.trail or math.hypot(p.x - self.trail[-1][0], p.y - self.trail[-1][1]) > 0.05:
            self.trail = self.trail[-200:] + [self.pose]

    def get(self):
        if self.pose is None:
            return None
        x, y, yaw = self.pose
        yaw = math.degrees(math.atan2(math.sin(yaw), math.cos(yaw)))
        return [round(x, 3), round(y, 3), round(yaw, 1)]


def set_nav_tolerance(xy, yaw=0.0):
    """Tighten move_base's DWA goal tolerance at runtime (organizers' default: 0.20 m, 0.10-0.15 rad).

    Grapes are 0.225 m apart, so the default lets NAV stop almost one grape off the goal; that is why
    the Nov Task 3 spray on grape 15 landed toward 14 (results/20261211_2106_spray_calib).
    """
    if xy <= 0:
        return None
    from dynamic_reconfigure.client import Client
    cfg = {"xy_goal_tolerance": xy}  # DWA has no dynamic latch_xy_goal_tolerance
    if yaw > 0:
        cfg["yaw_goal_tolerance"] = yaw
    new = Client("/move_base/DWAPlannerROS", timeout=30).update_configuration(cfg)
    rospy.loginfo("DWA goal tolerance now xy %.3f m, yaw %.3f rad", new["xy_goal_tolerance"], new["yaw_goal_tolerance"])
    return new


def back_off(robot, distance=0.4, speed=0.12, timeout=30.0, should_stop=None):
    """Drive slowly back over the ground just driven (forward if the base came in reverse), to free a base that move_base gave up on. Returns metres moved."""
    from geometry_msgs.msg import Twist
    pub = rospy.Publisher("/cmd_vel", Twist, queue_size=1)
    rate, t0, start, moved = rospy.Rate(20), time.time(), robot.pose, 0.0
    if start is None:
        return 0.0
    cmd = Twist()
    cmd.linear.x = speed * parking.way_back(start, list(robot.trail))
    try:
        while not rospy.is_shutdown() and moved < distance and time.time() - t0 < timeout:
            if should_stop is not None and should_stop():
                break
            pub.publish(cmd)
            rate.sleep()
            moved = math.hypot(robot.pose[0] - start[0], robot.pose[1] - start[1])
    finally:
        for _ in range(5):
            pub.publish(Twist())
            rate.sleep()
    return round(moved, 3)


def leave_vines(robot, should_stop=None):
    """Free a jammed base: back off straight, then, between the rows, a slanted move to the middle of the lane (backing
    off alone leads straight back into the same vine). Returns log fields."""
    back = parking.way_back(robot.pose, list(robot.trail)) if robot.pose else 1.0
    out = {"backed_off_m": back_off(robot, should_stop=should_stop)}
    spot = parking.lane_middle(robot.pose, back) if robot.pose else None
    if spot and not (should_stop is not None and should_stop()):
        out["to_middle"] = fine_align(robot, spot[0], spot[1], spot[2], tol=0.10, tol_yaw_deg=4.0, max_along=1.6,
                                      max_side=0.8, timeout=60.0, should_stop=should_stop, fix_side=0.10)
    return out


def fine_align(robot, x, y, yaw, tol=0.015, tol_yaw_deg=1.5, max_along=0.35, max_side=0.30, timeout=90.0,
               should_stop=None, fix_side=0.05):
    """After NAV: turn in place to the goal heading, then creep along it until within `tol` of the goal.

    The organizers' NAV (move_base, DWA, xy_goal_tolerance 0.20 m) stops 0.16-0.18 m from the goal
    along the row in every test (results/20261211_2106_spray_calib), which is most of a grape spacing
    (0.225 m). Tightening the DWA tolerance made the base spin and get stuck, so the last few cm are
    done here instead: short, straight moves along the corridor, closed-loop on the SLAM pose.
    A sideways error above fix_side is removed first by one slanted move (parking.shift), at most twice;
    fix_side=None leaves it. Returns a dict for the log; refuses to move if the base is not near the goal (max_along / max_side).
    should_stop: optional callable checked every cycle (e.g. the executor's stop flag); True ends the
    alignment at once. The base is always sent a zero velocity on the way out, even on an exception.
    """
    from geometry_msgs.msg import Twist
    pub = rospy.Publisher("/cmd_vel", Twist, queue_size=1)
    rate = rospy.Rate(20)

    def errors():
        px, py, pyaw = robot.pose
        dx, dy = px - x, py - y
        along = dx * math.cos(yaw) + dy * math.sin(yaw)
        side = -dx * math.sin(yaw) + dy * math.cos(yaw)
        dyaw = math.atan2(math.sin(pyaw - yaw), math.cos(pyaw - yaw))
        return along, side, dyaw

    def stop():
        for _ in range(5):
            pub.publish(Twist())
            rate.sleep()

    if robot.pose is None:
        return {"aligned": False, "why": "no SLAM pose"}
    a0, s0, y0 = errors()
    rec = {"before": [round(a0, 3), round(s0, 3), round(math.degrees(y0), 1)]}
    if abs(a0) > max_along or abs(s0) > max_side:
        rec.update(aligned=False, why="too far from goal to align safely")
        return rec
    t0 = time.time()
    phase, turn, legs, leg_from = "yaw", 0.0, 0, None
    try:
        while not rospy.is_shutdown() and time.time() - t0 < timeout:
            if should_stop is not None and should_stop():
                rec["stopped"] = True
                break
            along, side, dyaw = errors()
            cmd = Twist()
            if phase == "slant":  # straight move at the slanted heading until the sideways error is gone
                gone = math.hypot(robot.pose[0] - leg_from[0], robot.pose[1] - leg_from[1])
                if gone >= abs(leg) or abs(side) <= 0.01:
                    stop(); time.sleep(0.5); phase, turn = "yaw", 0.0; continue
                cmd.linear.x = math.copysign(max(0.04, min(0.12, abs(leg) - gone)), leg)
                pub.publish(cmd)
                rate.sleep()
                continue
            dyaw = math.atan2(math.sin(dyaw - turn), math.cos(dyaw - turn))
            if phase == "yaw":
                if abs(math.degrees(dyaw)) <= tol_yaw_deg:
                    stop(); time.sleep(0.5)
                    if turn:
                        phase, leg_from = "slant", robot.pose
                    elif fix_side is not None and abs(side) > fix_side and legs < 2:
                        turn, leg = parking.shift(along, side)
                        legs += 1
                    else:
                        phase = "along"
                    continue
                w = max(0.06, min(0.25, 1.2 * abs(dyaw)))
                cmd.angular.z = -math.copysign(w, dyaw)
            else:
                if abs(along) <= tol:
                    break
                if abs(math.degrees(dyaw)) > 3 * tol_yaw_deg:
                    stop(); time.sleep(0.5); phase = "yaw"; continue
                v = max(0.025, min(0.08, 0.8 * abs(along)))
                cmd.linear.x = -math.copysign(v, along)
            pub.publish(cmd)
            rate.sleep()
    finally:
        stop()
    time.sleep(1.0)
    a1, s1, y1 = errors()
    rec.update(after=[round(a1, 3), round(s1, 3), round(math.degrees(y1), 1)],
               aligned=abs(a1) <= 2 * tol and abs(math.degrees(y1)) <= 2 * tol_yaw_deg,
               side_moves=legs, align_wall_s=round(time.time() - t0, 1))
    return rec


def composite(close, home, entry_id, action):
    """Side by side: the arm's closest view, and the home-pose view where the number sign is readable."""
    h = max(close.shape[0], home.shape[0])
    pad = lambda im: cv2.copyMakeBorder(im, 0, h - im.shape[0], 0, 0, cv2.BORDER_CONSTANT)
    out = np.hstack([pad(close), np.full((h, 8, 3), 255, np.uint8), pad(home)])
    for x, text in [(8, "%s: close-up" % action), (close.shape[1] + 16, "after %s (sign view)" % action)]:
        cv2.putText(out, text, (x, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
        cv2.putText(out, text, (x, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    cv2.putText(out, "grape %s" % entry_id, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 3)
    cv2.putText(out, "grape %s" % entry_id, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1)
    return out


def set_rtf(rtf):
    if rtf:
        subprocess.run(["gz", "physics", "-u", str(int(round(rtf * 1000)))], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--action", default="APPROACH", choices=["APPROACH", "SPRAY", "NONE"])
    ap.add_argument("--out", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--ids", type=int, nargs="+", help="entry ids from the JSON")
    g.add_argument("--all", action="store_true", help="every entry, in file order")
    ap.add_argument("--start", type=int, default=0, help="skip the first N selected entries (resume)")
    ap.add_argument("--max", type=int, default=0, help="stop after N entries (0 = no limit)")
    ap.add_argument("--rtf-nav", type=float, default=0.0, help="sim speed while driving (0 = unchanged)")
    ap.add_argument("--rtf-act", type=float, default=0.0, help="sim speed during the action")
    ap.add_argument("--timeout", type=float, default=900, help="wall seconds per routine")
    ap.add_argument("--base-home", action="store_true", help="call BASE_HOME at the end")
    ap.add_argument("--xy-tol", type=float, default=0.0,
                    help="set move_base DWA xy_goal_tolerance (m) before driving; 0 = leave the 0.20 m default")
    ap.add_argument("--yaw-tol", type=float, default=0.0, help="DWA yaw_goal_tolerance (rad); 0 = unchanged")
    ap.add_argument("--align", action="store_true",
                    help="after NAV, fine-align the base on the goal (turn, then creep along the heading)")
    ap.add_argument("--spray-shift", type=float, default=0.0,
                    help="for SPRAY, shift the goal this far along the base heading (m), from the calibration")
    a = ap.parse_args()

    entries = json.load(open(a.json))
    if a.ids:
        by_id = {e["id"]: e for e in entries}
        missing = [i for i in a.ids if i not in by_id]
        if missing:
            raise SystemExit("ids not in %s: %s" % (a.json, missing))
        sel = [by_id[i] for i in a.ids]
    else:
        sel = entries
    sel = sel[a.start:]
    if a.max:
        sel = sel[:a.max]
    os.makedirs(os.path.join(a.out, "frames"), exist_ok=True)
    log_path = os.path.join(a.out, "mission_log.jsonl")

    rospy.init_node("frasky_mission", anonymous=True)
    rospy.wait_for_service("/robot_frasky/Routine", timeout=120)
    watch = StatusWatch()
    poses = PosePublisher()
    frames = FrameKeeper()
    robot = RobotPose()
    time.sleep(2)
    set_nav_tolerance(a.xy_tol, a.yaw_tol)

    for k, e in enumerate(sel):
        x, y, qz, qw, how = target_pose(e)
        if a.action == "SPRAY" and a.spray_shift:
            gyaw = 2 * math.atan2(qz, qw)
            x, y = x + a.spray_shift * math.cos(gyaw), y + a.spray_shift * math.sin(gyaw)
        rec = {"id": e["id"], "target": [round(x, 3), round(y, 3), round(qz, 4), round(qw, 4)], "target_from": how}
        t0 = time.time()
        rospy.loginfo("[%d/%d] id %s -> NAV to (%.2f, %.2f) [%s]", k + 1, len(sel), e["id"], x, y, how)
        poses.set(x, y, qz, qw)
        time.sleep(1.0)
        set_rtf(a.rtf_nav)
        t_nav = time.time()
        rec["nav"] = run_routine("NAV", watch, a.timeout, "")
        rec["nav_wall_s"] = round(time.time() - t_nav, 1)
        time.sleep(1.0)  # let the SLAM pose settle
        rec["pose_after_nav"] = robot.get()  # [x, y, yaw_deg] in the map frame
        if rec["pose_after_nav"]:
            px, py, _ = rec["pose_after_nav"]
            yaw = 2 * math.atan2(qz, qw)
            rec["nav_err_along_m"] = round((px - x) * math.cos(yaw) + (py - y) * math.sin(yaw), 3)
            rec["nav_err_side_m"] = round(-(px - x) * math.sin(yaw) + (py - y) * math.cos(yaw), 3)
        if rec["nav"] and a.align:
            rec["align"] = fine_align(robot, x, y, 2 * math.atan2(qz, qw))
            rec["pose_after_align"] = robot.get()
        if rec["nav"] and a.action != "NONE":
            set_rtf(a.rtf_act)
            time.sleep(1.0)
            frames.start()
            t_act, s_act = time.time(), rospy.get_time()
            rec["action"] = run_routine(a.action, watch, a.timeout, "")
            rec["action_wall_s"] = round(time.time() - t_act, 1)
            rec["action_sim_s"] = round(rospy.get_time() - s_act, 1)
            time.sleep(1.0)  # arm is back home: this frame shows the grape with its number sign
            best, best_d, last, n = frames.stop()
            rec["pose_at_photo"] = robot.get()
            rec["frames_seen"] = n
            rec["ee_excursion_m"] = round(best_d, 3)
            if best is not None:
                cv2.imwrite(os.path.join(a.out, "frames", "%s_closest.png" % e["id"]), best)
            if last is not None:
                cv2.imwrite(os.path.join(a.out, "frames", "%s_last.png" % e["id"]), last)
            if best is not None and last is not None:
                cv2.imwrite(os.path.join(a.out, "%s.png" % e["id"]), composite(best, last, e["id"], a.action))
        rec["wall_s"] = round(time.time() - t0, 1)
        with open(log_path, "a") as f:
            f.write(json.dumps(rec) + "\n")
        rospy.loginfo("%s", rec)
        if not rec["nav"]:
            rospy.logwarn("NAV failed for id %s, moving on", e["id"])

    if a.base_home:
        set_rtf(a.rtf_nav)
        run_routine("BASE_HOME", watch, a.timeout, "")


if __name__ == "__main__":
    main()
