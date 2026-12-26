#!/usr/bin/env python3
"""Log a few TF frames' poses in one fixed frame at ~10 Hz, with the wall clock (evaluation tool).

One JSON line per sample: {"t": wall time, "ros": ROS time, "f": {frame: [x, y, z, qx, qy, qz, qw]}}.
Frames not available at a sample are left out. Runs until killed (SIGINT / SIGTERM).

    python3 tf_logger.py --out /out/tf.jsonl --fixed robot_frasky/world \
        --frames frasky_panda_NE frasky_realsense_optical_frame robot_frasky/base_link
"""
import argparse
import json
import time

import rospy
import tf2_ros


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--fixed", default="robot_frasky/world")
    ap.add_argument("--frames", nargs="+", required=True)
    ap.add_argument("--hz", type=float, default=10.0)
    a = ap.parse_args()
    rospy.init_node("tf_logger", anonymous=True)
    buf = tf2_ros.Buffer(rospy.Duration(30))
    tf2_ros.TransformListener(buf)
    time.sleep(2.0)
    rate = rospy.Rate(a.hz)
    n = 0
    with open(a.out, "a") as f:
        while not rospy.is_shutdown():
            rec = {"t": round(time.time(), 3), "ros": round(rospy.get_time(), 3), "f": {}}
            for fr in a.frames:
                try:
                    t = buf.lookup_transform(a.fixed, fr, rospy.Time(0), rospy.Duration(0.02))
                except Exception:
                    continue
                p, q = t.transform.translation, t.transform.rotation
                rec["f"][fr] = [round(p.x, 4), round(p.y, 4), round(p.z, 4),
                                round(q.x, 5), round(q.y, 5), round(q.z, 5), round(q.w, 5)]
            f.write(json.dumps(rec) + "\n")
            n += 1
            if n % 50 == 0:
                f.flush()
            rate.sleep()


if __name__ == "__main__":
    main()
