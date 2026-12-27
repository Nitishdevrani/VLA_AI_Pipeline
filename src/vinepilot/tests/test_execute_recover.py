"""Automatic homing, stuck navigation, repeated MAP passes (RosBackend with fakes, no ROS)."""
import contextlib
import io
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from vinepilot import execute as E


class Recover(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch("vinepilot.execute.time.sleep")
        p.start()
        self.addCleanup(p.stop)
        b = self.b = E.RosBackend(self.tmp.name)
        self.calls, self.flag = [], False
        self.spots = []  # poses the base reaches after each NAV
        self.aborts = []  # aborted goals per MAP pass
        self.fail = set()
        self.homes = []  # poses the base reaches after each BASE_HOME
        b.stop_flag = lambda: self.flag
        b.watch = SimpleNamespace(value=False)
        self.goals = []
        b.poses = SimpleNamespace(set=lambda *a: self.goals.append(a[:2]))
        b.robot = SimpleNamespace(get=lambda: list(b.robot.pose), pose=(0.0, 0.0, 0.0))
        b.frames = SimpleNamespace(start=lambda *a: None)
        b._clear_costmaps = lambda: self.calls.append("clear") or True
        b.routine_mod = SimpleNamespace(run=self.run_routine)
        b.mission = SimpleNamespace(
            leave_vines=lambda robot, should_stop=None: self.calls.append("back") or {"backed_off_m": 0.4},
            fine_align=lambda *a, **k: self.calls.append("align") or {"aligned": True, "after": [0.0, 0.0, 0.0]})
        b.aim_guard = False

    def run_routine(self, name, *a):
        self.calls.append(name)
        if name == "NAV" and self.spots:
            self.b.robot.pose = self.spots.pop(0)
        if name == "BASE_HOME" and self.homes:
            self.b.robot.pose = self.homes.pop(0)
        if name == "MAP" and self.aborts:
            self.b.aborts += self.aborts.pop(0)
        return name not in self.fail

    def nav(self):
        self.b.goal(7, -5.0, 4.0, 0.0, 1.0)
        return self.b.routine("NAV", 5)

    def test_homes_once_before_first_grape(self):
        self.spots = [(-5.0, 4.0, 0.0)] * 2
        self.assertTrue(self.nav()["homed_first"])
        self.assertNotIn("homed_first", self.nav())
        self.assertEqual(self.calls, ["HOMING", "NAV", "align", "NAV", "align"])

    def test_no_extra_homing_after_an_explicit_one(self):
        self.b.routine("HOMING", 5)
        self.spots = [(-5.0, 4.0, 0.0)]
        self.nav()
        self.assertEqual(self.calls, ["HOMING", "NAV", "align"])

    def test_homing_timeout_stops_the_robot_and_does_not_drive(self):
        self.fail = {"HOMING"}
        self.b.watch.value = True
        self.b._stop_robot = lambda s: self.calls.append("stop") or {"called": s, "idle_after": True, "ok": True}
        r = self.nav()
        self.assertFalse(r["ok"])
        self.assertTrue(r["aborted"])
        self.assertEqual(self.calls, ["HOMING", "stop"])

    def test_stop_during_automatic_homing_prevents_the_drive(self):
        self.b.routine_mod.run = lambda name, *a: self.calls.append(name) or setattr(self, "flag", True) or True
        r = self.nav()
        self.assertFalse(r["ok"])
        self.assertEqual(self.calls, ["HOMING"])

    def test_stuck_nav_backs_off_and_retries(self):
        self.b.homed = True
        self.spots = [(-0.75, 6.4, 0.6), (-1.2, 4.0, 0.0), (-5.1, 4.0, 0.0)]
        r = self.nav()
        self.assertTrue(r["ok"])
        self.assertEqual(self.calls, ["NAV", "back", "clear", "NAV", "NAV", "align"])  # lane entrance, goal
        self.assertEqual(self.goals, [(-5.0, 4.0), (-1.2, 4.0), (-5.0, 4.0)])
        self.assertEqual(len(r["nav_retries"]), 1)

    def test_stuck_nav_gives_up_after_retries(self):
        self.b.homed = True
        self.spots = [(-0.75, 6.4, 0.6)] * 9
        self.b.mission.fine_align = lambda *a, **k: {"before": [4.2, 2.4, 30], "why": "too far", "aligned": False}
        r = self.nav()
        self.assertFalse(r["ok"])
        self.assertEqual(self.calls.count("NAV"), 1 + 2 * E.NAV_RETRIES)

    def test_stop_while_backing_off(self):
        self.b.homed = True
        self.spots = [(-0.75, 6.4, 0.6)] * 9
        self.b.mission.leave_vines = lambda *a, **k: setattr(self, "flag", True) or {"backed_off_m": 0.1}
        self.nav()
        self.assertEqual(self.calls.count("NAV"), 1)

    def test_map_driven_again_after_aborted_goals(self):
        self.aborts = [3, 0]
        r = self.b.routine("MAP", 5)
        self.assertTrue(r["ok"])
        self.assertEqual(r["aborted_goals_per_pass"], [3, 0])
        self.assertEqual(self.calls, ["MAP", "clear", "BASE_HOME", "MAP"])

    def test_map_passes_are_limited(self):
        self.aborts = [1] * 9
        self.b.routine("MAP", 5)
        self.assertEqual(self.calls.count("MAP"), E.MAP_PASSES)

    def test_base_home_is_tried_again_from_the_middle_of_the_lane(self):
        self.homes = [(-1.9, 0.57, 0.0), (-0.2, 0.3, 0.1)]
        r = self.b.routine("BASE_HOME", 5)
        self.assertTrue(r["ok"])
        self.assertEqual((self.calls, len(r["nav_retries"])), (["BASE_HOME", "back", "clear", "BASE_HOME"], 1))

    def test_base_home_that_never_arrives_is_not_a_success(self):
        self.homes = [(-1.9, 0.57, 0.0)]
        r = self.b.routine("BASE_HOME", 5)
        self.assertEqual((r["ok"], r["not_home"]), (False, True))

    def act(self, deaths, repairs=True):
        """APPROACH with an arm that dies during the first `deaths` tries."""
        b, left = self.b, [deaths]
        b.homed = True
        b.arm = SimpleNamespace(dead=False)

        def repair():
            self.calls.append("repair")
            b.arm.dead = not repairs
            return repairs
        b.arm.repair = repair

        def run(name, *a, **k):
            self.calls.append(name)
            if name == "APPROACH" and left[0]:
                left[0] -= 1
                b.arm.dead = True
                return False
            return True
        b.routine_mod.run = run
        b.frames = SimpleNamespace(start=lambda *a: None)
        return b.routine("APPROACH", 5)

    def test_dead_arm_is_repaired_and_the_action_repeated(self):
        r = self.act(1)
        self.assertTrue(r["ok"])
        self.assertEqual((r["arm_faults"], self.calls), (1, ["APPROACH", "repair", "HOMING", "APPROACH"]))

    def test_arm_dead_twice_fails_but_the_next_grape_can_go_on(self):
        r = self.act(2)
        self.assertEqual((r["ok"], r["arm_ready"], r["arm_faults"]), (False, True, 2))

    def test_arm_that_cannot_be_repaired(self):
        r = self.act(1, repairs=False)
        self.assertEqual((r["ok"], r["arm_ready"]), (False, False))
        self.assertNotIn("HOMING", self.calls)


if __name__ == "__main__":
    unittest.main()
