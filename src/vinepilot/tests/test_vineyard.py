import json
import math
import os
import tempfile
import unittest

from vinepilot.vineyard import goal_pose, grape_y, row_of, in_geofence, load_map, FACE_POSE, GEOFENCE

ENTRY1 = {
    "id": 1,
    "confidence": 0.8275190758836137,
    "grape_pose": {
        "position": {"x": -2.416842487592493, "y": 0.09608236374145647, "z": 1.1951054382231254},
        "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 0.0},
    },
    "robot_pose": {
        "position": {"x": -2.550684308788287, "y": 1.0818147547357952, "z": -8.947484885335477e-06},
        "orientation": {"x": 6.72527202524125e-06, "y": -6.180899221627273e-07,
                        "z": -0.0734965993705475, "w": 0.9972954676701152},
    },
}


def pose(x=0.0, y=0.0, z=0.0, qx=0.0, qy=0.0, qz=0.0, qw=0.0):
    return {"position": {"x": x, "y": y, "z": z},
            "orientation": {"x": qx, "y": qy, "z": qz, "w": qw}}


def entry(grape=None, robot=None):
    return {"id": 99, "grape_pose": grape or pose(), "robot_pose": robot or pose()}


class GoalPoseTest(unittest.TestCase):
    def test_uses_robot_pose(self):
        x, y, qz, qw, how = goal_pose(ENTRY1)
        self.assertEqual(how, "robot_pose")
        self.assertAlmostEqual(x, -2.5507, places=3)
        self.assertAlmostEqual(y, 1.0818, places=3)
        self.assertAlmostEqual(math.hypot(qz, qw), 1.0, places=6)

    def test_from_grape_pose(self):
        x, y, qz, qw, how = goal_pose(entry(grape=pose(x=-3.0, y=4.9)))
        self.assertEqual(how, "from_grape_pose")
        self.assertAlmostEqual(x, -3.0, places=3)
        self.assertAlmostEqual(y, 4.22, places=3)
        self.assertAlmostEqual(qz, 1.0, places=3)
        self.assertAlmostEqual(qw, 0.0, places=3)

    def test_both_zero(self):
        self.assertIsNone(goal_pose(entry()))
        self.assertIsNone(row_of(entry()))
        self.assertIsNone(grape_y(entry()))

    def test_face_pose_values(self):
        self.assertEqual(FACE_POSE[6.1], (0.97, 0.0))
        self.assertEqual(len(FACE_POSE), 6)


class RowTest(unittest.TestCase):
    def test_rows_from_grape_y(self):
        for y, row in [(6.1, 1), (3.1, 2), (-1.1, 3)]:
            self.assertEqual(row_of(entry(grape=pose(x=-3.0, y=y))), row)

    def test_boundaries(self):
        self.assertEqual(row_of(entry(grape=pose(x=-3.0, y=4.0))), 2)
        self.assertEqual(row_of(entry(grape=pose(x=-3.0, y=1.0))), 3)

    def test_from_robot_pose_facing_plus_x(self):
        e = entry(robot=pose(x=-3.0, y=4.22, qz=0.0, qw=1.0))
        self.assertAlmostEqual(grape_y(e), 3.32, places=3)
        self.assertEqual(row_of(e), 2)

    def test_from_robot_pose_facing_minus_x(self):
        e = entry(robot=pose(x=-3.0, y=4.22, qz=1.0, qw=0.0))
        self.assertAlmostEqual(grape_y(e), 5.12, places=3)
        self.assertEqual(row_of(e), 1)


class GeofenceTest(unittest.TestCase):
    def test_in_geofence(self):
        self.assertEqual(GEOFENCE, (-13.5, -1.5, -2.5, 7.5))
        self.assertTrue(in_geofence(-7.0, 2.0))
        self.assertFalse(in_geofence(0.0, 2.0))
        self.assertFalse(in_geofence(-7.0, 8.0))


class LoadMapTest(unittest.TestCase):
    def test_missing(self):
        self.assertEqual(load_map("/nonexistent"), [])

    def test_empty_list_and_empty_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "m.json")
            with open(p, "w") as f:
                f.write("[]")
            self.assertEqual(load_map(p), [])
            with open(p, "w") as f:
                f.write("")
            self.assertEqual(load_map(p), [])

    def test_entries(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "m.json")
            with open(p, "w") as f:
                json.dump([ENTRY1], f)
            self.assertEqual(load_map(p)[0]["id"], 1)


if __name__ == "__main__":
    unittest.main()
