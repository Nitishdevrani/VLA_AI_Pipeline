#!/usr/bin/env python3
"""Log what the mapping pipeline sees, so each missed grape can be traced afterwards.

Writes to --out:
  tracks.jsonl   one line per TrackingData message: stamp, tracker boxes (id, box, conf),
                 camera and base poses in the fixed frame at that stamp
  frames/        every --every-n-th camera image as JPEG, named by stamp, with a line in frames.jsonl
                 (pose as above), to re-run any detector offline on the same views
  camera_info.json  intrinsics and the optical frame id (first message)

    python3 diag_logger.py --out /out/diag --every-n 5
Stops on Ctrl-C / SIGINT.
"""
import argparse
import json
import os

import cv2
import numpy as np
import rospy
import tf2_ros
from frasky_detection.msg import TrackingData
from sensor_msgs.msg import CameraInfo, Image

FIXED = "robot_frasky/world"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--every-n", type=int, default=5, help="save every n-th camera frame")
    ap.add_argument("--tracks", default="/robot_frasky/frasky_detection/crop_data")
    ap.add_argument("--image", default="/robot_frasky/camera/color/image_raw")
    ap.add_argument("--info", default="/robot_frasky/camera/color/camera_info")
    ap.add_argument("--frames", nargs="+", default=["robot_frasky/C_1", "robot_frasky/EE_3"])
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "frames"), exist_ok=True)
    rospy.init_node("diag_logger", anonymous=True)
    buf = tf2_ros.Buffer(rospy.Duration(30))
    tf2_ros.TransformListener(buf)
    ftr = open(os.path.join(a.out, "tracks.jsonl"), "a")
    ffr = open(os.path.join(a.out, "frames.jsonl"), "a")
    st = {"n_img": 0, "n_trk": 0, "info": None, "extra": []}

    def poses(stamp):
        out = {}
        for fr in a.frames + st["extra"]:
            try:
                t = buf.lookup_transform(FIXED, fr, stamp, rospy.Duration(0.2))
            except Exception:
                try:  # fall back to the latest transform, flagged
                    t = buf.lookup_transform(FIXED, fr, rospy.Time(0))
                    out[fr + "@latest"] = True
                except Exception:
                    continue
            p, q = t.transform.translation, t.transform.rotation
            out[fr] = [round(v, 4) for v in (p.x, p.y, p.z, q.x, q.y, q.z, q.w)]
        return out

    def on_info(m):
        if st["info"] is None:
            st["info"] = {"frame_id": m.header.frame_id.lstrip("/"), "width": m.width, "height": m.height,
                          "K": list(m.K), "D": list(m.D), "P": list(m.P)}
            if st["info"]["frame_id"] and st["info"]["frame_id"] not in a.frames:
                st["extra"].append(st["info"]["frame_id"])
            json.dump(st["info"], open(os.path.join(a.out, "camera_info.json"), "w"), indent=1)

    def on_tracks(m):
        t = m.header.stamp if m.header.stamp.to_sec() > 0 else rospy.Time.now()
        boxes = [[b.id, b.p1.x, b.p1.y, b.p2.x, b.p2.y, round(b.conf, 3)] for b in m.bb_list]
        ftr.write(json.dumps({"t": round(t.to_sec(), 3), "counter": m.counter, "boxes": boxes,
                              "tf": poses(t)}) + "\n")
        st["n_trk"] += 1
        if st["n_trk"] % 200 == 0:
            ftr.flush()

    def on_image(m):
        st["n_img"] += 1
        if st["n_img"] % a.every_n:
            return
        img = np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, -1)
        img = img[..., ::-1] if m.encoding.lower().startswith("rgb") else img
        name = "%.3f.jpg" % m.header.stamp.to_sec()
        cv2.imwrite(os.path.join(a.out, "frames", name), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        ffr.write(json.dumps({"t": round(m.header.stamp.to_sec(), 3), "file": name,
                              "tf": poses(m.header.stamp)}) + "\n")
        ffr.flush()

    rospy.Subscriber(a.info, CameraInfo, on_info, queue_size=1)
    rospy.Subscriber(a.tracks, TrackingData, on_tracks, queue_size=50)
    rospy.Subscriber(a.image, Image, on_image, queue_size=5, buff_size=2 ** 26)
    rospy.spin()
    ftr.close()
    ffr.close()
    print("tracks %d, images seen %d" % (st["n_trk"], st["n_img"]))


if __name__ == "__main__":
    main()
