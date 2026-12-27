"""python -m unittest mapping.tests.test_mapping   (needs numpy and cv2)"""
import math
import unittest

import numpy as np

from mapping import build_map as B
from mapping import geometry as G
from mapping import signs as S

LOOK_POS_Y = [math.sqrt(.5) * v for v in (-1, 0, 0, 1)]  # camera z -> +y, x -> +x, y -> -z
LOOK_NEG_Y = [0, math.sqrt(.5), -math.sqrt(.5), 0]        # camera z -> -y, x -> -x
K = [[337.2, 0, 320.5], [0, 337.2, 240.5], [0, 0, 1]]


def strip(numbers, ppm=400, cut=0):
    """A synthetic row picture: light background, black panels, green digits, one number per 0.225 m."""
    img = np.full((240, int((len(numbers) * .225 + .4) * ppm), 3), 175, np.uint8)
    for i, n in enumerate(numbers):
        cx = int((.3 + i * .225) * ppm)
        img[18:62, cx - 40:cx + 40] = 5
        t = S.render(n, ppm)
        h, w = t.shape
        y, x = 40 - h // 2, cx - w // 2
        img[y:y + h, x:x + w, 1] = np.maximum(img[y:y + h, x:x + w, 1], t.astype(np.uint8))
    valid = np.ones(img.shape[:2], bool)
    if cut:
        img[:cut], valid[:cut] = 0, False
    return img, valid


def entry(y, x=0.0):
    return {"grape_pose": {"position": {"x": x, "y": y, "z": 1.0}}}


class Geometry(unittest.TestCase):
    def test_ray_hits_plane(self):
        x, z = G.pixel_to_plane([1, 0, 1] + LOOK_POS_Y, K, 320.5 + 337.2 * .25, 240.5 + 337.2 * .1, 1.0)
        self.assertAlmostEqual(x, 1.25, 3)
        self.assertAlmostEqual(z, 0.9, 3)
        x, _ = G.pixel_to_plane([1, 0, 1] + LOOK_NEG_Y, K, 320.5 + 337.2 * .25, 240.5, -1.0)
        self.assertAlmostEqual(x, 0.75, 3)
        self.assertIsNone(G.pixel_to_plane([1, 0, 1] + LOOK_POS_Y, K, 320, 240, -1.0))

    def test_planes_and_side(self):
        sides = G.row_planes([entry(0.1 + .001 * i) for i in range(9)] + [entry(1.9)] * 9 + [entry(5)])
        self.assertEqual([round(s, 1) for s in sides], [0.1, 1.9])
        self.assertEqual(G.facing_side([0, 1.0, 1] + LOOK_POS_Y, sides), sides[1])
        self.assertEqual(G.facing_side([0, 1.0, 1] + LOOK_NEG_Y, sides), sides[0])


class Signs(unittest.TestCase):
    def numbers(self, *a, **k):
        img, valid = strip(*a, **k)
        return [s["number"] for s in S.read_row(img, valid, 400)]

    def test_up_down_and_digit_counts(self):
        self.assertEqual(self.numbers(list(range(6, 14))), list(range(6, 14)))
        self.assertEqual(self.numbers(list(range(231, 220, -1))), list(range(231, 220, -1)))

    def test_sequence_repairs_bad_reads(self):
        signs = [{"read": r, "score": .9} for r in (41, 42, 48, 44, 45, 46, 47)]
        self.assertEqual([s["number"] for s in S.number_sequence(signs)], list(range(41, 48)))

    def test_no_sequence_keeps_confident_reads_only(self):
        signs = [{"read": r, "score": c} for r, c in ((5, .9), (90, .9), (17, .3), (33, .9), (2, .9), (71, .9))]
        self.assertEqual([s["number"] for s in S.number_sequence(signs)], [5, 90, None, 33, 2, 71])

    def test_no_signs(self):
        img = np.full((240, 2000, 3), 175, np.uint8)
        self.assertEqual(S.read_row(img, np.ones(img.shape[:2], bool), 400), [])


class Build(unittest.TestCase):
    def test_keep_front_drops_views_from_behind(self):
        fr = [{"side": 1.0, "cam": [i * .5, 0.0]} for i in range(6)] + [{"side": 1.0, "cam": [9, 2.0]}] * 50
        B.keep_front(fr)
        self.assertEqual([f["side"] for f in fr], [1.0] * 6 + [None] * 50)

    def test_votes_go_to_nearest_sign(self):
        groups, free = B.assign([(0.02, 1, .9, 0), (0.15, 1, .9, 1), (0.6, 1, .9, 2)], [0.0, 0.1625])
        self.assertEqual([len(groups[0]), len(groups[1]), len(free)], [1, 1, 1])

    def test_robot_pose_centres_the_camera(self):
        q0, qpi = [0, 0, 0, 1], [0, 0, 1, 0]
        fr = [{"side": 0.0, "cam": [x + .07, .9, 1], "base": [x, 1.1, 0] + q0} for x in (0, .3, .6)]
        p = B.robot_pose(0.5, 0.0, fr)
        self.assertAlmostEqual(p["position"]["x"], 0.43)
        self.assertAlmostEqual(p["position"]["y"], 0.88)
        self.assertAlmostEqual(p["orientation"]["w"], 1.0)
        fr = [{"side": 0.0, "cam": [x - .07, -.5, 1], "base": [x, -.7, 0] + qpi} for x in (0, .3, .6)]
        p = B.robot_pose(0.5, 0.0, fr)
        self.assertAlmostEqual(p["position"]["x"], 0.57)
        self.assertAlmostEqual(p["position"]["y"], -0.88)
        self.assertAlmostEqual(p["orientation"]["z"], 1.0)


if __name__ == "__main__":
    unittest.main()
