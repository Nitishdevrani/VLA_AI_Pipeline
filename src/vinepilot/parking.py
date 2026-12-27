"""Parking arithmetic (standard library only; the driving loop is frasky_mission/mission.py fine_align)."""
import math

SHIFT_ANGLE = math.radians(20)
LANES = (-1.98, 1.02, 4.02, 7.02)  # y of the middle of each lane along the rows, map frame
LANE_ENDS = (-13.5, -1.5)          # x range in which the base is between the vines
HOME_NEAR = 1.0                    # m from the base station: BASE_HOME ends within about 0.6 m


def errors(pose, goal):
    """(along, side, yaw error) of pose (x, y, yaw) in the goal's frame: + = ahead / to the left / turned left."""
    dx, dy, yaw = pose[0] - goal[0], pose[1] - goal[1], goal[2]
    d = pose[2] - yaw
    return (dx * math.cos(yaw) + dy * math.sin(yaw), -dx * math.sin(yaw) + dy * math.cos(yaw),
            math.atan2(math.sin(d), math.cos(d)))


def shift(along, side, angle=SHIFT_ANGLE):
    """(heading offset, signed distance) of the slanted straight move that removes a sideways error.
    It drives toward the goal along the row (forward if already there), so little creeping is left afterwards."""
    direction = -1.0 if along > 0 else 1.0
    return -math.copysign(angle, side) * direction, direction * abs(side) / math.sin(angle)


def way_back(pose, trail, distance=0.6):
    """+1 to drive forward, -1 to reverse: the direction that leads back over the ground just driven. trail = poses
    (x, y, ...) oldest first. The base often drives in reverse, and backing off must then go forward."""
    driven, last = 0.0, pose
    for p in reversed(trail):
        driven += math.dist(p[:2], last[:2]) if hasattr(math, "dist") else math.hypot(p[0] - last[0], p[1] - last[1])
        last = p
        if driven >= distance:
            break
    ahead = (last[0] - pose[0]) * math.cos(pose[2]) + (last[1] - pose[1]) * math.sin(pose[2])
    return 1.0 if ahead > 0 else -1.0


def entrance(goal, near=-1.2, far=-14.2):
    """(x, y, yaw) in the open at the end of the goal's lane, on the goal's side of the field: from there the lane is
    driven straight, without the tight turn around the row end that move_base gets stuck in."""
    return (near if goal[0] > (near + far) / 2 else far), goal[1], goal[2]


def lane_middle(pose, back, run=1.2):
    """(x, y, yaw) in the middle of the lane the base is jammed in, `run` metres back along it, or None if the base is
    not beside a row or already in the middle. back: +1 / -1 as from way_back, taken before the base was moved."""
    if not LANE_ENDS[0] < pose[0] < LANE_ENDS[1]:
        return None
    y = min(LANES, key=lambda v: abs(v - pose[1]))
    yaw = 0.0 if math.cos(pose[2]) > 0 else math.pi
    if not 0.15 < abs(pose[1] - y) < 0.75 or abs(math.sin(pose[2])) > 0.7:
        return None
    return pose[0] + back * math.cos(yaw) * run, y, yaw


def off_goal(pose, goal, max_along=0.35, max_side=0.30):
    """True if NAV left the base too far from its goal to finish by fine parking."""
    if pose is None:
        return True
    along, side, _ = errors(pose, goal)
    return abs(along) > max_along or abs(side) > max_side
