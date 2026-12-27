"""Camera geometry for row mapping: poses are [x, y, z, qx, qy, qz, qw] in the map frame (z of the camera
frame forward, x right, y down)."""
import math

import numpy as np


def rot(q):
    x, y, z, w = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def yaw_of(q):
    x, y, z, w = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def pixel_to_plane(pose, K, u, v, y_plane):
    """(x, z) where the ray through pixel (u, v) meets the vertical plane y = y_plane, or None behind the camera."""
    ray = rot(pose[3:]) @ np.array([(u - K[0][2]) / K[0][0], (v - K[1][2]) / K[1][1], 1.0])
    if abs(ray[1]) < 1e-6:
        return None
    s = (y_plane - pose[1]) / ray[1]
    if s <= 0:
        return None
    return float(pose[0] + s * ray[0]), float(pose[2] + s * ray[2])


def facing_side(pose, sides, min_frontal=0.93, max_dist=1.6):
    """The row plane (y value) the camera squarely looks at, or None. sides = plane y values."""
    fw = rot(pose[3:])[1, 2]
    if abs(fw) < min_frontal:
        return None
    ahead = [y for y in sides if (y - pose[1]) * fw > 0 and 0.3 < abs(y - pose[1]) < max_dist]
    return min(ahead, key=lambda y: abs(y - pose[1])) if ahead else None


def row_planes(entries, gap=0.3, min_n=5):
    """Median grape y of each row side, from the organizers' raw map (camera calibration does not shift y)."""
    ys = sorted(e["grape_pose"]["position"]["y"] for e in entries if any(e["grape_pose"]["position"].values()))
    groups = []
    for y in ys:
        if groups and y - groups[-1][-1] < gap:
            groups[-1].append(y)
        else:
            groups.append([y])
    return [float(np.median(g)) for g in groups if len(g) >= min_n]
