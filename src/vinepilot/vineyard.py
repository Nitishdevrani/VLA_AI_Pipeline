"""Vineyard geometry shared by the mission runner and the plan checks (standard library only)."""
import json
import math
import os

# Row side (grape map y) -> (robot y offset from the grape, robot yaw), the medians of the valid
# robot_poses in the 24 Nov laptop MAP run. The camera looks along base -y, so the robot stands
# above the row facing +x, or below it facing -x.
FACE_POSE = {6.1: (0.97, 0.0), 4.9: (-0.68, math.pi), 3.1: (1.12, 0.0),
             1.9: (-0.72, math.pi), 0.1: (1.10, 0.0), -1.1: (-0.66, math.pi)}

# (x_min, x_max, y_min, y_max) in the map frame
GEOFENCE = (-13.5, -1.5, -2.5, 7.5)

ROBOT_TO_GRAPE_Y = 0.9


def is_zero(d):
    return all(abs(v) < 1e-9 for v in d.values())


def _valid_robot(e):
    rp = e.get("robot_pose", {})
    p, q = rp.get("position", {}), rp.get("orientation", {})
    return bool(p and not is_zero(p) and q and not is_zero(q))


def _valid_grape(e):
    p = e.get("grape_pose", {}).get("position", {})
    return bool(p and not is_zero(p))


def goal_pose(entry):
    """(x, y, qz, qw, how) in the map frame for one mapping entry, or None if both poses are empty."""
    if _valid_robot(entry):
        rp = entry["robot_pose"]
        p, q = rp["position"], rp["orientation"]
        n = math.sqrt(sum(v * v for v in q.values()))
        return p["x"], p["y"], q["z"] / n, q["w"] / n, "robot_pose"
    if not _valid_grape(entry):
        return None
    g = entry["grape_pose"]["position"]
    face = min(FACE_POSE, key=lambda f: abs(f - g["y"]))
    dy, yaw = FACE_POSE[face]
    return g["x"], g["y"] + dy, math.sin(yaw / 2), math.cos(yaw / 2), "from_grape_pose"


def grape_y(entry):
    """Map y of the grape: its own pose if set, else inferred from the robot pose (None if neither)."""
    if _valid_grape(entry):
        return entry["grape_pose"]["position"]["y"]
    if _valid_robot(entry):
        rp = entry["robot_pose"]
        q = rp["orientation"]
        yaw = 2 * math.atan2(q["z"], q["w"])
        side = -ROBOT_TO_GRAPE_Y if math.cos(yaw) > 0 else ROBOT_TO_GRAPE_Y
        return rp["position"]["y"] + side
    return None


def row_of(entry):
    """Vine row 1 (y > 4), 2 (1 < y <= 4) or 3 (y <= 1); None if the entry has no usable pose."""
    y = grape_y(entry)
    if y is None:
        return None
    if y > 4.0:
        return 1
    if y > 1.0:
        return 2
    return 3


def drive_order(entries):
    """Entries in the order of one continuous drive: row side by row side across the field, each side driven forward
    (the robot faces -x on one side of a lane and +x on the other). Entries without a usable pose come last."""
    def key(item):
        i, e = item
        pose, y = goal_pose(e), grape_y(e)
        if pose is None or y is None:
            return (1, 0.0, 0.0, i)
        side = min(FACE_POSE, key=lambda f: abs(f - y))
        ahead = 1.0 if pose[3] ** 2 > pose[2] ** 2 else -1.0  # heading along +x or -x
        return (0, side, ahead * pose[0], i)
    return [e for _, e in sorted(enumerate(entries), key=key)]


def in_geofence(x, y):
    x_min, x_max, y_min, y_max = GEOFENCE
    return x_min <= x <= x_max and y_min <= y <= y_max


def load_map(path):
    """The mapping JSON as a list of entries; [] if the file is missing or empty."""
    if not os.path.isfile(path):
        return []
    with open(path) as f:
        text = f.read().strip()
    return json.loads(text) if text else []
