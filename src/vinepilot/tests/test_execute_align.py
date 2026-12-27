"""Fine parking after NAV in RosBackend, with rospy, the routine and fine_align faked."""
import contextlib
import io
import os
import tempfile
import unittest
from types import SimpleNamespace

import time

import vinepilot.execute as ex
from vinepilot.execute import RosBackend, run_steps

GOAL = {"op": "goal", "grape_id": 3, "x": -5.0, "y": 4.2, "qz": 0.0, "qw": 1.0}


class AlignTest(unittest.TestCase):
    def setUp(self):
        self.saved = ex.AIM_WAIT_S, ex.AIM_HOLD_S
        ex.AIM_WAIT_S, ex.AIM_HOLD_S = 0.4, 0.1
        self.addCleanup(lambda: setattr(ex, "AIM_WAIT_S", self.saved[0]) or setattr(ex, "AIM_HOLD_S", self.saved[1]))

    @staticmethod
    def pick(x):
        return (time.time() + 1e6, [x, 0.0, 0.8])  # stamped in the future: stays "fresh" for the whole test

    def backend(self, align_rec, nav_ok=True, align=True, pick_x=0.02):
        out = tempfile.mkdtemp()
        b = RosBackend(out, align=align)
        b.homed = True
        b.SETTLE_S = 0.0
        b.calls = []
        b.watch = SimpleNamespace(value=False)
        b.robot = SimpleNamespace(get=lambda: [-5.0, 4.2, 0.0], pose=(-5.0, 4.2, 0.0))
        b.poses = SimpleNamespace(set=lambda *a: b.calls.append(("goal",) + a))
        b.routine_mod = SimpleNamespace(run=lambda name, *a: b.calls.append(("routine", name)) or
                                        (nav_ok if name == "NAV" else True))

        def fine_align(robot, x, y, yaw, should_stop=None):
            b.calls.append(("align", x, y, yaw))
            return dict(align_rec)
        b.mission = SimpleNamespace(fine_align=fine_align)
        b.closest = self.pick(pick_x) if pick_x is not None else None
        b.frames = SimpleNamespace(start=lambda *a: None)
        b.stop_flag = lambda: False
        b.start = lambda: None
        b.close = lambda: None
        return b, out

    def run_plan(self, b, out, steps):
        with contextlib.redirect_stdout(io.StringIO()):
            return run_steps(steps, os.path.join(out, "map.json"), out, backend=b)

    def test_parks_after_nav_to_goal(self):
        b, out = self.backend({"before": [0.18, 0.0, 1.0], "after": [0.01, 0.0, 0.2], "aligned": True})
        recs = self.run_plan(b, out, [GOAL, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"}])
        self.assertIn(("align", -5.0, 4.2, 0.0), b.calls)
        self.assertTrue(all(r["ok"] for r in recs))
        self.assertEqual(recs[1]["align"]["after"][0], 0.01)
        self.assertIn(("routine", "SPRAY"), b.calls)
        self.assertIn("t_start", recs[0])

    def test_far_after_parking_fails_nav_and_skips_spray(self):
        b, out = self.backend({"before": [0.40, 0.0, 1.0], "aligned": False, "why": "too far from goal to align safely"})
        recs = self.run_plan(b, out, [GOAL, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"}])
        self.assertFalse(recs[-1]["ok"])
        self.assertIn("too far", recs[-1]["error"])
        self.assertNotIn(("routine", "SPRAY"), b.calls)

    def test_no_parking_without_goal_or_when_off(self):
        b, out = self.backend({"after": [0.0, 0.0, 0.0]})
        self.run_plan(b, out, [{"op": "routine", "name": "NAV"}])
        b2, out2 = self.backend({"after": [0.0, 0.0, 0.0]}, align=False)
        self.run_plan(b2, out2, [GOAL, {"op": "routine", "name": "NAV"}])
        self.assertFalse([c for c in b.calls + b2.calls if c[0] == "align"])

    def test_failed_nav_is_not_parked(self):
        b, out = self.backend({"after": [0.0, 0.0, 0.0]}, nav_ok=False)
        self.run_plan(b, out, [GOAL, {"op": "routine", "name": "NAV"}])
        self.assertFalse([c for c in b.calls if c[0] == "align"])


    def test_off_centre_pick_skips_spray_after_nudges(self):
        b, out = self.backend({"before": [0.18, 0.0, 1.0], "after": [0.01, 0.0, 0.2], "aligned": True}, pick_x=0.21)
        recs = self.run_plan(b, out, [GOAL, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"}])
        self.assertNotIn(("routine", "SPRAY"), b.calls)
        self.assertTrue(recs[-1]["aim_failed"])
        self.assertIn("+0.21", recs[-1]["error"])
        self.assertEqual([round(c[1], 2) for c in b.calls if c[0] == "align"], [-5.0, -4.96, -5.04])

    def test_off_centre_pick_in_loop_goes_on_to_next_grape(self):
        b, out = self.backend({"after": [0.01, 0.0, 0.2], "aligned": True}, pick_x=0.21)
        g2 = dict(GOAL, grape_id=4, x=-5.2)
        steps = [GOAL, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"},
                 {"op": "capture", "grape_id": 3, "action": "SPRAY"},
                 g2, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"},
                 {"op": "capture", "grape_id": 4, "action": "SPRAY"}]
        recs = self.run_plan(b, out, steps)
        self.assertEqual(sum(1 for c in b.calls if c == ("goal", -5.2, 4.2, 0.0, 1.0)), 1)  # reached grape 4
        self.assertFalse([r for r in recs if r.get("fatal")])

    def test_no_pick_skips_spray(self):
        b, out = self.backend({"after": [0.01, 0.0, 0.2], "aligned": True}, pick_x=None)
        recs = self.run_plan(b, out, [GOAL, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"}])
        self.assertIn("no detector pick", recs[-1]["error"])

    def test_aim_guard_off_sprays_anyway(self):
        b, out = self.backend({"after": [0.01, 0.0, 0.2], "aligned": True}, pick_x=0.21)
        b.aim_guard = False
        self.run_plan(b, out, [GOAL, {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"}])
        self.assertIn(("routine", "SPRAY"), b.calls)


if __name__ == "__main__":
    unittest.main()
