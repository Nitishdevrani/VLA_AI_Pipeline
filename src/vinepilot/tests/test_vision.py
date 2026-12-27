"""Picking by appearance: probabilities, missing pictures, the planner path (no model needed)."""
import json
import math
import os
import tempfile
import unittest
from unittest import mock

from vinepilot import planner, vision
from vinepilot.targets import fitting
from vinepilot.tests.test_checks import MAP, m, tpl


class VisionTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        for i in (1, 2, 3, 4):
            open(vision.picture_path(self.dir, i), "wb").close()

    def test_yes_probability(self):
        top = [{"token": "Yes", "logprob": math.log(.6)}, {"token": " no", "logprob": math.log(.2)},
               {"token": "x", "logprob": math.log(.2)}]
        self.assertAlmostEqual(vision.yes_probability(top), .75)
        with self.assertRaises(vision.VisionError):
            vision.yes_probability([{"token": "x", "logprob": 0.0}])

    def test_score_needs_pictures_and_all_answers(self):
        ok = lambda *a: 0.5
        self.assertEqual(vision.score([1, 9], "d", self.dir, "u", "m", ask=ok), {1: 0.5})
        with self.assertRaises(vision.VisionError):
            vision.score([9], "d", self.dir, "u", "m", ask=ok)

        def boom(*a):
            raise OSError("x")
        with self.assertRaises(vision.VisionError):
            vision.score([1], "d", self.dir, "u", "m", ask=boom)

    def test_fitting_cuts_between_the_groups(self):
        loose = {i: 0.28 + 0.005 * (i % 5) if i < 40 else 0.46 for i in range(50)}
        self.assertEqual(fitting(loose), set(range(40, 50)))
        self.assertEqual(fitting({i: p * 0.8 for i, p in loose.items()}), set())  # best 0.37: nothing fits
        self.assertEqual(fitting({1: 0.9, 2: 0.6, 3: 0.4}), {1, 2})
        self.assertEqual(fitting({}), set())

    def test_row_wins_over_all(self):
        t = tpl(m("monitor", rows=[1], all_=True))
        with mock.patch("vinepilot.planner.chat", return_value=json.dumps(t)):
            r = planner.plan("every grape on row 1", MAP, "u", "m")
        self.assertEqual(sorted(e["id"] for e in r["check"]["missions"][0]["entries"]), [1, 2])

    def run_plan(self, template, score):
        with mock.patch("vinepilot.planner.chat", return_value=json.dumps(template)), \
                mock.patch("vinepilot.vision.score", side_effect=score) as s:
            return planner.plan("x", MAP, "u", "m", pictures=self.dir), s

    def test_planner_sprays_the_chosen_grapes_after_confirmation(self):
        r, s = self.run_plan(tpl(m("spray", rows=[1], desc="loose")), lambda ids, *a: {i: float(i == 2) for i in ids})
        self.assertEqual(sorted(s.call_args[0][0]), [1, 2])  # only row 1 is looked at
        self.assertEqual(r["status"], "confirm")
        self.assertEqual([x["grape_id"] for x in r["plan"]["steps"] if x["op"] == "goal"], [2])

    def test_vision_failure_asks_instead_of_guessing(self):
        r, _ = self.run_plan(tpl(m("spray", desc="loose")), vision.VisionError("down"))
        self.assertEqual((r["status"], r["plan"], r["vision_error"]), ("clarify", None, "down"))


if __name__ == "__main__":
    unittest.main()
