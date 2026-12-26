"""Draw the spray nozzle's aim on camera images (a "laser" overlay that only people see).

The nozzle frame frasky_panda_NE points its x axis along the spray. The beam runs from the nozzle to
where that axis meets the nearest row side ahead (row sides = mean y of our map's grape_pose values,
clustered; never the ground truth), and is projected into the camera image with the camera's own TF
frame (frasky_realsense_optical_frame, where the simulator renders the image) and camera_info K.

Drawn on images only: an earlier version put a red beam into Gazebo, and the robot's depth camera saw
it, so the detector's "closest grape" landed on the beam (results/20261215_0107_spray10).
"""
import json
import math

NOZZLE = "frasky_panda_NE"
FIXED = "robot_frasky/world"   # the SLAM map frame in TF
OPTICAL = "frasky_realsense_optical_frame"
MAX_RANGE = 1.2                # m: draw only when the nozzle points at a row side this close
RED = (0, 0, 255)              # BGR


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def qrot(q, v):
    return qmul(qmul(q, (v[0], v[1], v[2], 0.0)), (-q[0], -q[1], -q[2], q[3]))[:3]


def apply(t, p):
    """Point p through a geometry_msgs Transform."""
    q = (t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w)
    r = qrot(q, p)
    return (r[0] + t.translation.x, r[1] + t.translation.y, r[2] + t.translation.z)


def row_planes(map_path, gap=0.3):
    """Mean y of each row side in the map frame, from a mapping JSON's grape_pose y values."""
    ys = sorted(e["grape_pose"]["position"]["y"] for e in json.load(open(map_path))
                if any(abs(e["grape_pose"]["position"][k]) > 1e-9 for k in ("x", "y")))
    if not ys:
        return []
    groups, cur = [], [ys[0]]
    for y in ys[1:]:
        if y - cur[-1] > gap:
            groups.append(cur)
            cur = []
        cur.append(y)
    groups.append(cur)
    return [sum(g) / len(g) for g in groups if len(g) >= 3]


def beam(p0, d, planes, max_range=MAX_RANGE):
    """Range along unit direction d from p0 (map frame) to the first row plane ahead, or None."""
    if abs(d[1]) < 1e-6:
        return None
    ts = [t for t in ((py - p0[1]) / d[1] for py in planes) if t > 0.02]
    return min(ts) if ts and min(ts) <= max_range else None


def project(K, p):
    """Camera-frame point -> pixel (u, v), or None if behind the camera."""
    if p[2] < 0.05:
        return None
    return (K[0] * p[0] / p[2] + K[2], K[4] * p[1] / p[2] + K[5])


class NozzleBeam:
    """Holds a tf2 buffer and the camera K; draw(img) paints the beam onto a BGR image in place."""

    def __init__(self, map_path, info_topic="/robot_frasky/camera/color/camera_info"):
        import rospy
        import tf2_ros
        from sensor_msgs.msg import CameraInfo
        self.rospy = rospy
        self.planes = row_planes(map_path)
        self.buf = tf2_ros.Buffer(rospy.Duration(10))
        tf2_ros.TransformListener(self.buf)
        self.K, self.size = None, None
        rospy.Subscriber(info_topic, CameraInfo, self._info, queue_size=1)

    def _info(self, m):
        self.K, self.size = list(m.K), (m.width, m.height)

    def segment(self):
        """(start pixel or None, hit pixel or None, range m) of the beam in the camera image, or None."""
        if self.K is None or not self.planes:
            return None
        rospy = self.rospy
        try:
            noz = self.buf.lookup_transform(FIXED, NOZZLE, rospy.Time(0), rospy.Duration(0.02)).transform
            cam = self.buf.lookup_transform(OPTICAL, FIXED, rospy.Time(0), rospy.Duration(0.02)).transform
        except Exception:
            return None
        p0 = (noz.translation.x, noz.translation.y, noz.translation.z)
        d = qrot((noz.rotation.x, noz.rotation.y, noz.rotation.z, noz.rotation.w), (1.0, 0.0, 0.0))
        rng = beam(p0, d, self.planes)
        if rng is None:
            return None
        # walk the beam: keep the part in front of the camera
        pts = []
        for k in range(41):
            s = rng * k / 40
            c = apply(cam, tuple(p0[i] + d[i] * s for i in range(3)))
            uv = project(self.K, c)
            if uv is not None:
                pts.append(uv)
        if len(pts) < 2:
            return None
        hit = project(self.K, apply(cam, tuple(p0[i] + d[i] * rng for i in range(3))))
        return pts, hit, rng

    def draw(self, img):
        import cv2
        seg = self.segment()
        if seg is None:
            return
        pts, hit, rng = seg
        sx = img.shape[1] / float(self.size[0]) if self.size else 1.0
        sy = img.shape[0] / float(self.size[1]) if self.size else 1.0
        P = [(int(round(u * sx)), int(round(v * sy))) for u, v in pts]
        for a, b in zip(P, P[1:]):
            cv2.line(img, a, b, RED, 3, cv2.LINE_AA)
        if hit is not None:
            h = (int(round(hit[0] * sx)), int(round(hit[1] * sy)))
            cv2.circle(img, h, 9, RED, -1, cv2.LINE_AA)
            cv2.circle(img, h, 11, (255, 255, 255), 2, cv2.LINE_AA)
        label = "nozzle aim, %.2f m" % rng
        cv2.putText(img, label, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, label, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, RED, 1, cv2.LINE_AA)
