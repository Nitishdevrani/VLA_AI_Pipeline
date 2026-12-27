import math
import unittest

from vinepilot import parking as P
from vinepilot.execute import better_map
from vinepilot.vineyard import drive_order


def drive(along, side):
    """Pose in the goal frame after the slanted move."""
    turn, leg = P.shift(along, side)
    return along + leg * math.cos(turn), side + leg * math.sin(turn)


class WayBack(unittest.TestCase):
    def test_forward_after_reversing_and_back(self):
        from vinepilot.parking import entrance, way_back
        trail = [(0.0, 0.0), (-0.4, 0.0), (-0.8, 0.0)]
        self.assertEqual(way_back((-0.9, 0.0, 0.0), trail), 1.0)       # came in reverse: drive forward
        self.assertEqual(way_back((-0.9, 0.0, math.pi), trail), -1.0)  # came nose first: reverse
        self.assertEqual(way_back((0.0, 0.0, 0.0), []), -1.0)
        self.assertEqual(entrance((-2.7, 4.0, 0.0)), (-1.2, 4.0, 0.0))
        self.assertEqual(entrance((-12.0, 4.0, 0.0))[0], -14.2)


class Parking(unittest.TestCase):
    def test_errors_in_goal_frame(self):
        a, s, y = P.errors((-5.1, 4.2, math.pi), (-5.0, 4.0, math.pi))
        self.assertAlmostEqual(a, 0.1)
        self.assertAlmostEqual(s, -0.2)
        self.assertAlmostEqual(y, 0.0)

    def test_shift_removes_side_error_and_drives_toward_goal(self):
        for along in (0.15, 0.0, -0.15):
            for side in (0.12, -0.12):
                a, s = drive(along, side)
                self.assertAlmostEqual(s, 0.0)
                self.assertLessEqual(P.shift(along, side)[1] * along, 0)
                self.assertLess(abs(a), 0.35)

    def test_off_goal(self):
        g = (-5.0, 4.0, 0.0)
        self.assertFalse(P.off_goal((-5.18, 4.1, 0.1), g))
        self.assertTrue(P.off_goal((-0.75, 6.4, 0.6), g))
        self.assertTrue(P.off_goal(None, g))


class Order(unittest.TestCase):
    def entry(self, i, x, y, yaw, side):
        return {"id": i, "grape_pose": {"position": {"x": x, "y": y, "z": 1}, "orientation": {}},
                "robot_pose": {"position": {"x": x, "y": y + side, "z": 0},
                               "orientation": {"x": 0, "y": 0, "z": math.sin(yaw / 2), "w": math.cos(yaw / 2)}}}

    def test_one_continuous_drive(self):
        es = [self.entry(1, -3, 1.9, math.pi, -.88), self.entry(2, -9, 1.9, math.pi, -.88),
              self.entry(3, -3, 0.1, 0, .88), self.entry(4, -9, 0.1, 0, .88),
              self.entry(5, -3, -1.1, math.pi, -.88), self.entry(6, -9, -1.1, math.pi, -.88)]
        self.assertEqual([e["id"] for e in drive_order(es)], [5, 6, 4, 3, 1, 2])

    def test_unusable_entries_last(self):
        z = {"x": 0, "y": 0, "z": 0}
        bad = {"id": 9, "grape_pose": {"position": z}, "robot_pose": {"position": z, "orientation": z}}
        self.assertEqual([e["id"] for e in drive_order([bad, self.entry(1, -3, 1.9, 0, .8)])], [1, 9])


class Refined(unittest.TestCase):
    def test_raw_map_kept_when_refinement_failed(self):
        raw = [{"id": i} for i in range(100)]
        self.assertIs(better_map(raw, []), raw)
        self.assertIs(better_map(raw, raw[:50]), raw)
        new = raw[:97]
        self.assertIs(better_map(raw, new), new)


class LaneMiddle(unittest.TestCase):
    def test_reverses_out_toward_the_middle(self):
        x, y, yaw = P.lane_middle((-2.28, 0.59, -0.05), -1.0)
        self.assertAlmostEqual(x, -3.48)
        self.assertEqual((y, yaw), (1.02, 0.0))
        self.assertAlmostEqual(P.lane_middle((-6.0, 3.6, math.pi), 1.0)[0], -7.2)

    def test_only_beside_a_row_and_off_the_middle(self):
        self.assertIsNone(P.lane_middle((-0.9, 0.3, -0.3), -1.0))
        self.assertIsNone(P.lane_middle((-5.0, 1.0, 0.0), -1.0))
        self.assertIsNone(P.lane_middle((-5.0, 0.6, 1.5), -1.0))


if __name__ == "__main__":
    unittest.main()
