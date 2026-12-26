#!/usr/bin/env python3
"""Log every PoseStamped on one topic with the wall clock, as JSON lines (evaluation tool).

    python3 pose_logger.py --topic /robot_frasky/frasky_detection/closest_grape_pose --out /out/closest.jsonl
"""
import argparse
import json
import time

import rospy
from geometry_msgs.msg import PoseStamped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rospy.init_node("pose_logger", anonymous=True)
    f = open(a.out, "a")

    def cb(m):
        p, q = m.pose.position, m.pose.orientation
        f.write(json.dumps({"t": round(time.time(), 3), "stamp": round(m.header.stamp.to_sec(), 3),
                            "frame": m.header.frame_id, "p": [round(p.x, 4), round(p.y, 4), round(p.z, 4)],
                            "q": [round(q.x, 5), round(q.y, 5), round(q.z, 5), round(q.w, 5)]}) + "\n")
        f.flush()
    rospy.Subscriber(a.topic, PoseStamped, cb, queue_size=10)
    rospy.spin()


if __name__ == "__main__":
    main()
