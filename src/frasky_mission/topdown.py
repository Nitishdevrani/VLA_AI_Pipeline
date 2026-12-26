"""Live top-down map for the live view: the navigation map with the robot, its goal, path and the grapes.

Layers (all in the "map" frame, so they line up):
  - /map (nav_msgs/OccupancyGrid): white = free, dark = obstacle (vine rows, posts), grey = unknown
  - our mapping JSON: one dot per map entry at its grape_pose (green), the current target in red; with a
    sign table (map id -> simulator sign, from the ground truth, for people only) each dot also shows its
    sign number above and its map id below, and the target reads "sign 15 (map 355)"
  - /move_base/NavfnROS/plan: the planned path (orange)
  - /orchestrator/robot_pose: the current goal (red cross with heading)
  - /auto2ark/ark_bridge/slam_estimated_pose_stamped: the robot (blue arrow) and its trail
The view is cropped to the vineyard (grapes + margin, widened to keep the robot in view).
render() returns a BGR image; at most one render per --min-period seconds is done, the rest reuse it.
"""
import json
import math
import threading
import time

import cv2
import numpy as np

MARGIN_M = 1.5
TRAIL_S = 600.0


class TopDown:
    def __init__(self, map_json, width=900, min_period=0.5, signs=None):
        import rospy
        from geometry_msgs.msg import PoseStamped
        from nav_msgs.msg import OccupancyGrid, Path
        self.width, self.min_period = width, min_period
        self.lock = threading.Lock()
        self.grid = None      # (BGR image of the whole grid, resolution, origin x, origin y)
        self.robot = None     # (x, y, yaw)
        self.goal = None
        self.plan = []
        self.trail = []       # [(t, x, y)]
        self.grapes = []      # [(id, x, y)]
        self.target = None    # grape id the robot is working on (set by the caller)
        self.signs = signs or {}  # map id -> simulator sign number (ground truth; for people only)
        self.cache, self.cache_t = None, 0.0
        try:
            for e in json.load(open(map_json)):
                p = e["grape_pose"]["position"]
                if abs(p["x"]) > 1e-9 or abs(p["y"]) > 1e-9:
                    self.grapes.append((e["id"], p["x"], p["y"]))
        except (OSError, ValueError, KeyError):
            pass
        # row sides: grape lines clustered by y, north (largest y) first = side 1, as on the sign sheet
        ys = sorted({round(g[2], 3) for g in self.grapes}, reverse=True)
        self.sides = []
        for y in ys:
            if self.sides and self.sides[-1][-1] - y <= 0.3:
                self.sides[-1].append(y)
            else:
                self.sides.append([y])
        self.sides = [s for s in self.sides if len(s) >= 3]
        rospy.Subscriber("/map", OccupancyGrid, self._map, queue_size=1)
        rospy.Subscriber("/auto2ark/ark_bridge/slam_estimated_pose_stamped", PoseStamped, self._pose, queue_size=1)
        rospy.Subscriber("/orchestrator/robot_pose", PoseStamped, self._goal, queue_size=1)
        rospy.Subscriber("/move_base/NavfnROS/plan", Path, self._plan, queue_size=1)

    @staticmethod
    def _yaw(q):
        return 2 * math.atan2(q.z, q.w)

    def _map(self, m):
        a = np.array(m.data, dtype=np.int16).reshape(m.info.height, m.info.width)
        img = np.full(a.shape + (3,), 205, np.uint8)            # unknown
        img[a == 0] = (250, 250, 250)                           # free
        occ = a > 50
        img[occ] = (60, 60, 60)                                 # obstacle
        with self.lock:
            self.grid = (img, m.info.resolution, m.info.origin.position.x, m.info.origin.position.y)

    def _pose(self, m):
        p = m.pose.position
        now = time.time()
        with self.lock:
            self.robot = (p.x, p.y, self._yaw(m.pose.orientation))
            if not self.trail or math.hypot(p.x - self.trail[-1][1], p.y - self.trail[-1][2]) > 0.05:
                self.trail.append((now, p.x, p.y))
            self.trail = [t for t in self.trail if now - t[0] < TRAIL_S]

    def _goal(self, m):
        p = m.pose.position
        with self.lock:
            self.goal = (p.x, p.y, self._yaw(m.pose.orientation))

    def _plan(self, m):
        with self.lock:
            self.plan = [(s.pose.position.x, s.pose.position.y) for s in m.poses[::4]]

    def render(self):
        now = time.time()
        if self.cache is not None and now - self.cache_t < self.min_period:
            return self.cache
        with self.lock:
            grid, robot, goal = self.grid, self.robot, self.goal
            plan, trail, grapes, target = list(self.plan), list(self.trail), list(self.grapes), self.target
        F = self.width / 900.0  # line widths and fonts scale with the image width
        if grid is None:
            img = np.full((int(200 * F), self.width, 3), 30, np.uint8)
            cv2.putText(img, "waiting for /map ...", (20, int(110 * F)), cv2.FONT_HERSHEY_SIMPLEX, 0.8 * F,
                        (220, 220, 220), 2)
            return img
        gimg, res, ox, oy = grid
        xs = [g[1] for g in grapes] + ([robot[0]] if robot else []) + ([goal[0]] if goal else [])
        ys = [g[2] for g in grapes] + ([robot[1]] if robot else []) + ([goal[1]] if goal else [])
        if not xs:
            xs, ys = [ox, ox + gimg.shape[1] * res], [oy, oy + gimg.shape[0] * res]
        x0, x1 = min(xs) - MARGIN_M, max(xs) + MARGIN_M
        y0, y1 = min(ys) - MARGIN_M, max(ys) + MARGIN_M
        # crop the grid (row index grows with y; flip so north (+y) is up)
        c0, c1 = int((x0 - ox) / res), int((x1 - ox) / res)
        r0, r1 = int((y0 - oy) / res), int((y1 - oy) / res)
        H, W = gimg.shape[:2]
        c0, c1, r0, r1 = max(c0, 0), min(c1, W), max(r0, 0), min(r1, H)
        crop = gimg[r0:r1, c0:c1][::-1].copy()
        s = self.width / float(crop.shape[1])
        img = cv2.resize(crop, (self.width, int(crop.shape[0] * s)), interpolation=cv2.INTER_NEAREST)
        px_m = s / res
        cx0, cy1 = ox + c0 * res, oy + r1 * res   # map coords of the top-left corner
        FONT = cv2.FONT_HERSHEY_SIMPLEX

        def P(x, y):
            return int(round((x - cx0) * px_m)), int(round((cy1 - y) * px_m))

        def text(t, org, scale, col, th=1, centre=False, bg=None):
            (w, h), _ = cv2.getTextSize(t, FONT, scale, th)
            x, y = (org[0] - w // 2, org[1]) if centre else org
            if bg is not None:
                cv2.rectangle(img, (x - 3, y - h - 4), (x + w + 3, y + 5), bg, -1)
            cv2.putText(img, t, (x, y), FONT, scale, col, th, cv2.LINE_AA)
            return w

        lw = max(1, int(round(2 * F)))
        for a, b in zip(trail, trail[1:]):
            cv2.line(img, P(a[1], a[2]), P(b[1], b[2]), (230, 170, 90), lw, cv2.LINE_AA)
        for a, b in zip(plan, plan[1:]):
            cv2.line(img, P(*a), P(*b), (0, 140, 255), lw, cv2.LINE_AA)
        # grapes: dot, sign number above (dark green), map id below (grey)
        # stagger sign numbers and map ids on two levels along each line so 3-digit neighbours never touch
        level = {}
        for side in self.sides:
            line = sorted((g for g in grapes if min(side) - 0.01 <= g[2] <= max(side) + 0.01), key=lambda g: g[1])
            for k, g in enumerate(line):
                level[g[0]] = k % 2
        for gid, x, y in grapes:
            u, v = P(x, y)
            cv2.circle(img, (u, v), max(2, int(round(3 * F))), (60, 160, 60), -1, cv2.LINE_AA)
            if self.signs:
                sg = self.signs.get(gid)
                text(str(sg) if sg is not None else "-", (u, v - int((6 + 10 * level.get(gid, 0)) * F)), 0.3 * F,
                     (30, 100, 30), 1, True)
                text(str(gid), (u, v + int((14 + 10 * level.get(gid, 0)) * F)), 0.24 * F, (110, 110, 110), 1, True)
        if not self.signs:
            # end labels: the simulator numbers each row side 45 signs from its east end (largest x)
            for k, side in enumerate(self.sides[:6]):
                line = [g for g in grapes if min(side) - 0.01 <= g[2] <= max(side) + 0.01]
                if not line:
                    continue
                ym = sum(g[2] for g in line) / len(line)
                east, west = max(g[1] for g in line), min(g[1] for g in line)
                for x, t, dx in ((east, "%d" % (45 * k + 1), 8), (west, "%d" % (45 * k + 45), -8)):
                    u, v = P(x, ym)
                    w = cv2.getTextSize(t, FONT, 0.5 * F, 1)[0][0]
                    text(t, (u + int(dx * F) if dx > 0 else u + int(dx * F) - w, v + 5), 0.5 * F, (40, 110, 40))
        if goal:
            g = P(goal[0], goal[1])
            cv2.drawMarker(img, g, (0, 0, 230), cv2.MARKER_TILTED_CROSS, int(16 * F), lw)
            e = P(goal[0] + 0.4 * math.cos(goal[2]), goal[1] + 0.4 * math.sin(goal[2]))
            cv2.arrowedLine(img, g, e, (0, 0, 230), lw, cv2.LINE_AA, tipLength=0.3)
        if robot:
            x, y, yaw = robot
            # body ~0.9 x 0.65 m, nose along the heading
            pts = []
            for bx, by in ((0.5, 0.0), (-0.4, 0.32), (-0.4, -0.32)):
                pts.append(P(x + bx * math.cos(yaw) - by * math.sin(yaw), y + bx * math.sin(yaw) + by * math.cos(yaw)))
            cv2.fillPoly(img, [np.array(pts, np.int32)], (200, 90, 20), cv2.LINE_AA)
            cv2.polylines(img, [np.array(pts, np.int32)], True, (255, 255, 255), 1, cv2.LINE_AA)
        target_txt = None
        if target is not None:
            sg = self.signs.get(target)
            target_txt = ("sign %s  (map %s)" % (sg, target)) if sg is not None else "map %s" % target
            for gid, x, y in grapes:
                if gid == target:
                    u, v = P(x, y)
                    cv2.circle(img, (u, v), int(14 * F), (0, 0, 230), lw + 1, cv2.LINE_AA)
                    text(target_txt, (u + int(18 * F), v - int(16 * F)), 0.55 * F, (0, 0, 200), max(1, lw),
                         bg=(255, 255, 255))
        # legend, target banner, scale bar
        items = [((200, 90, 20), "robot"), ((230, 170, 90), "trail"), ((0, 140, 255), "planned path"),
                 ((0, 0, 230), "goal / target"), ((60, 160, 60), "mapped grapes")]
        lx, ly = int(8 * F), int(20 * F)
        for col, t in items:
            cv2.rectangle(img, (lx, ly - int(12 * F)), (lx + int(12 * F), ly), col, -1)
            lx += int(16 * F) + text(t, (lx + int(16 * F), ly - 1), 0.45 * F, (20, 20, 20)) + int(16 * F)
        if target_txt:
            text("TARGET: " + target_txt, (int(8 * F), int(48 * F)), 0.7 * F, (0, 0, 200), max(1, lw),
                 bg=(255, 255, 255))
        h = img.shape[0]
        bar = int(round(1.0 * px_m))
        cv2.line(img, (10, h - int(12 * F)), (10 + bar, h - int(12 * F)), (20, 20, 20), lw + 1)
        text("1 m", (14 + bar, h - int(8 * F)), 0.45 * F, (20, 20, 20))
        note = ("green number above a dot = sign in the simulator (ground truth, viewing only); grey below = our map id"
                if self.signs else "green numbers = first / last sign of each row side (sign 1 is at the east end)")
        text(note, (10, h - int(48 * F)), 0.45 * F, (40, 110, 40))
        if robot:
            text("robot x %.2f  y %.2f  heading %.0f deg" % (robot[0], robot[1], math.degrees(robot[2])),
                 (10, h - int(30 * F)), 0.45 * F, (20, 20, 20))
        self.cache, self.cache_t = img, now
        return img
