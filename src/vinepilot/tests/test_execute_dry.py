import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from vinepilot.compile import compile_plan
from vinepilot.execute import descendants, expand, load_steps, main, resolve, run_steps, stop_calls


def pose(x=0.0, y=0.0, qz=0.0, qw=0.0):
    return {"position": {"x": x, "y": y, "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": qz, "w": qw}}


def ent(i, x, y):
    return {"id": i, "confidence": 0.9, "grape_pose": pose(x, y, 0.0, 1.0),
            "robot_pose": pose()}


# same fixture as test_checks: rows y > 4 -> 1, 1 < y <= 4 -> 2, y <= 1 -> 3
MAP = [
    ent(1, -3.0, 6.1),
    ent(2, -4.0, 6.1),
    ent(3, -5.0, 3.1),
    ent(4, -6.0, 3.1),
    ent(5, -7.0, 0.1),
    {"id": 6, "confidence": 0.5, "grape_pose": pose(), "robot_pose": pose()},  # both zero
    ent(7, -8.0, 0.1),
    ent(8, 20.0, 0.1),  # outside the geofence
]

SPRAY_12 = [
    {"op": "perception", "mode": "navigation"},
    {"op": "goal", "grape_id": 12, "x": -2.921, "y": 1.1966, "qz": 0.0, "qw": 1.0},
    {"op": "routine", "name": "NAV"},
    {"op": "routine", "name": "SPRAY"},
    {"op": "capture", "grape_id": 12, "action": "SPRAY"},
    {"op": "routine", "name": "BASE_HOME"},
]


class FakeBackend:
    """Records every call; routines listed in fail (name -> set of call numbers, 1-based) return False."""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}
        self.count = {}
        self.closed = False

    def start(self):
        self.calls.append(("start",))

    def sim_time(self):
        return 100.0 + len(self.calls)

    def perception(self, mode):
        self.calls.append(("perception", mode))
        return True

    def goal(self, grape_id, x, y, qz, qw):
        self.calls.append(("goal", grape_id))

    def routine(self, name, timeout):
        self.calls.append(("routine", name))
        self.count[name] = self.count.get(name, 0) + 1
        return self.count[name] not in self.fail.get(name, ())

    def capture(self, grape_id, action, out_dir):
        self.calls.append(("capture", grape_id, action))
        return {"ok": True, "image": os.path.join(out_dir, "%s.png" % grape_id)}

    map_file = None  # set to make store_map report a freshly stored map file

    def store_map(self, map_path):
        self.calls.append(("store_map",))
        return {"ok": True, "map_file": self.map_file} if self.map_file else True

    def stop(self, exit_routine):
        self.calls.append(("stop", exit_routine))
        return True

    def close(self):
        self.closed = True


class ExecuteDryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "out")
        self.map_path = os.path.join(self.tmp.name, "map.json")
        with open(self.map_path, "w") as f:
            json.dump(MAP, f)

    def tearDown(self):
        self.tmp.cleanup()

    def log(self):
        with open(os.path.join(self.out, "execution.jsonl")) as f:
            return [json.loads(line) for line in f]

    def test_no_rospy_at_import(self):
        self.assertNotIn("rospy", sys.modules)

    def test_spray_plan_calls_in_order(self):
        fb = FakeBackend()
        recs = run_steps(SPRAY_12, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls, [("start",), ("perception", "navigation"), ("goal", 12),
                                    ("routine", "NAV"), ("routine", "SPRAY"),
                                    ("capture", 12, "SPRAY"), ("routine", "BASE_HOME")])
        self.assertTrue(fb.closed)
        self.assertEqual([r["op"] for r in recs], [s["op"] for s in SPRAY_12])
        self.assertTrue(all(r["ok"] for r in recs))
        for r in recs:
            self.assertIn("wall_s", r)
            self.assertIn("sim_s", r)
        self.assertEqual(self.log(), recs)
        self.assertEqual(recs[3]["name"], "SPRAY")
        self.assertEqual(recs[4]["grape_id"], 12)

    def test_resolve_and_run_row_2(self):
        fb = FakeBackend()
        steps = [{"op": "perception", "mode": "navigation"},
                 {"op": "resolve_and_run", "action": "APPROACH", "rows": [2], "all": False},
                 {"op": "routine", "name": "BASE_HOME"}]
        recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        goals = [c[1] for c in fb.calls if c[0] == "goal"]
        self.assertEqual(goals, [4, 3])  # driving order
        self.assertEqual(fb.calls[1:], [("perception", "navigation"),
                                        ("goal", 4), ("routine", "NAV"), ("routine", "APPROACH"),
                                        ("capture", 4, "APPROACH"),
                                        ("goal", 3), ("routine", "NAV"), ("routine", "APPROACH"),
                                        ("capture", 3, "APPROACH"),
                                        ("routine", "BASE_HOME")])
        rr = next(r for r in recs if r["op"] == "resolve_and_run")
        self.assertEqual(rr["ids"], [4, 3])
        self.assertTrue(rr["ok"])

    def test_resolve_and_run_all_skips_unusable(self):
        fb = FakeBackend()
        steps = [{"op": "resolve_and_run", "action": "SPRAY", "rows": [], "all": True}]
        recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        goals = [c[1] for c in fb.calls if c[0] == "goal"]
        self.assertEqual(sorted(goals), [1, 2, 3, 4, 5, 7])
        rr = next(r for r in recs if r["op"] == "resolve_and_run")
        self.assertEqual(sorted(s["id"] for s in rr["skipped"]), [6, 8])

    def test_nav_failure_in_loop_continues(self):
        fb = FakeBackend(fail={"NAV": {1}})
        steps = [{"op": "resolve_and_run", "action": "APPROACH", "rows": [2], "all": False},
                 {"op": "routine", "name": "BASE_HOME"}]
        recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls[1:], [("goal", 4), ("routine", "NAV"),
                                        ("goal", 3), ("routine", "NAV"), ("routine", "APPROACH"),
                                        ("capture", 3, "APPROACH"), ("routine", "BASE_HOME")])
        nav = [r for r in recs if r.get("name") == "NAV"]
        self.assertEqual([r["ok"] for r in nav], [False, True])

    def test_nav_failure_single_grape_stops(self):
        fb = FakeBackend(fail={"NAV": {1}})
        recs = run_steps(SPRAY_12, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls[-1], ("routine", "NAV"))
        self.assertFalse(recs[-1]["ok"])
        self.assertTrue(fb.closed)

    def test_action_failure_stops(self):
        fb = FakeBackend(fail={"APPROACH": {1}})
        steps = [{"op": "resolve_and_run", "action": "APPROACH", "rows": [2], "all": False},
                 {"op": "routine", "name": "BASE_HOME"}]
        run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls[-1], ("routine", "APPROACH"))
        self.assertNotIn(("routine", "BASE_HOME"), fb.calls)

    def test_explicit_multi_grape_loop_nav_failure_continues(self):
        fb = FakeBackend(fail={"NAV": {1}})
        g = lambda i: [{"op": "goal", "grape_id": i, "x": -3.0, "y": 1.2, "qz": 0.0, "qw": 1.0},
                       {"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"},
                       {"op": "capture", "grape_id": i, "action": "SPRAY"}]
        steps = g(1) + g(2) + [{"op": "routine", "name": "BASE_HOME"}]
        run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls[1:], [("goal", 1), ("routine", "NAV"),
                                        ("goal", 2), ("routine", "NAV"), ("routine", "SPRAY"),
                                        ("capture", 2, "SPRAY"), ("routine", "BASE_HOME")])

    def test_map_and_stop_steps(self):
        fb = FakeBackend()
        steps = [{"op": "perception", "mode": "mapping"}, {"op": "routine", "name": "HOMING"},
                 {"op": "routine", "name": "MAP"}, {"op": "store_map"},
                 {"op": "stop", "exit_routine": False}]
        run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls[1:], [("perception", "mapping"), ("routine", "HOMING"),
                                        ("routine", "MAP"), ("store_map",), ("stop", False)])

    def test_default_dry_backend(self):
        recs = run_steps(SPRAY_12, self.map_path, self.out, dry_run=True)
        self.assertTrue(all(r["ok"] for r in recs))
        self.assertTrue(all(r.get("dry_run") for r in recs))

    def test_failed_ids_after_nav_failure_in_loop(self):
        fb = FakeBackend(fail={"NAV": {1}})
        steps = [{"op": "resolve_and_run", "action": "SPRAY", "rows": [2], "all": False}]
        recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        rr = recs[-1]
        self.assertEqual((rr["op"], rr["ok"], rr["ids"], rr["failed_ids"]), ("resolve_and_run", True, [4, 3], [4]))

    def test_store_map_switches_resolve_to_stored_map(self):
        fresh = os.path.join(self.tmp.name, "fresh.json")
        with open(fresh, "w") as f:
            json.dump([ent(30, -5.0, 3.1), ent(31, -6.0, 6.1), ent(32, -7.0, 3.1)], f)
        fb = FakeBackend()
        fb.map_file = fresh
        steps = [{"op": "store_map"},
                 {"op": "resolve_and_run", "action": "APPROACH", "rows": [2], "all": False}]
        recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual([c[1] for c in fb.calls if c[0] == "goal"], [32, 30])
        self.assertEqual(recs[-1]["map"], fresh)

    def test_sim_time_error_does_not_crash(self):
        fb = FakeBackend()

        def boom():
            raise RuntimeError("no clock")
        fb.sim_time = boom
        recs = run_steps(SPRAY_12, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertTrue(all(r["ok"] for r in recs))
        self.assertIsNone(recs[0]["sim_s"])

    def test_cli_exit_codes(self):
        p = os.path.join(self.tmp.name, "plan.json")
        for steps, code in ((SPRAY_12, 0), (SPRAY_12[:2] + [{"op": "fly"}] + SPRAY_12[2:], 1)):
            with open(p, "w") as f:
                json.dump({"steps": steps}, f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                main([p, "--map", self.map_path, "--out", self.out, "--dry-run"])
            self.assertEqual(cm.exception.code, code)
        self.assertIn("FAILED", out.getvalue())
        last = self.log()[-1]
        self.assertEqual((last["op"], last["ok"], last["fatal"]), ("fly", False, True))

    def test_stop_calls(self):
        ex, cg = "/robot_frasky/RoutineExit", "/auto2ark/cancelGoal"
        self.assertEqual(stop_calls(False, None), [cg])
        self.assertEqual(stop_calls(False, False), [cg])
        self.assertEqual(stop_calls(True, False), [cg])  # known idle: RoutineExit would abort the next routine
        self.assertEqual(stop_calls(True, None), [ex, cg])
        self.assertEqual(stop_calls(False, True), [ex, cg])

    def test_deferred_ids_need_sign_numbers(self):
        steps = [{"op": "store_map"}, {"op": "resolve_and_run", "action": "SPRAY", "rows": [], "all": False,
                                       "ids": [3, 99]}]
        for used, goals in (("refined", [3]), ("raw", [])):
            fb = FakeBackend()
            fb.map_file = self.map_path
            store = fb.store_map
            fb.store_map = lambda p, store=store, used=used: dict(store(p), refine={"used": used})
            recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
            self.assertEqual([c[1] for c in fb.calls if c[0] == "goal"], goals)
            self.assertEqual(recs[-1]["ok"], used == "refined")
        # rows do not depend on the numbering
        fb.calls = []
        run_steps([steps[0], {"op": "resolve_and_run", "action": "SPRAY", "rows": [2], "all": False}],
                  self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual([c[1] for c in fb.calls if c[0] == "goal"], [4, 3])

    def test_expand_matches_compile(self):
        posed, skipped = resolve(MAP, {"rows": [2]})
        self.assertEqual(skipped, [])
        m = {"intent": "spray", "entries": [e for e, _ in posed], "rows": [], "all": False,
             "return_home": False}
        compiled = compile_plan([m])["steps"][1:]  # after the perception step
        self.assertEqual(expand("SPRAY", posed), compiled)

    def test_descendants(self):
        p = subprocess.Popen(["sh", "-c", "sleep 30 & sleep 30 & wait"], start_new_session=True)
        try:
            kids = []
            for _ in range(50):
                kids = descendants(p.pid)
                if len(kids) >= 2:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(len(kids), 2)
        finally:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()

    def test_load_steps_formats(self):
        p = os.path.join(self.tmp.name, "plan.json")
        for doc in (SPRAY_12, {"steps": SPRAY_12}, {"status": "ok", "plan": {"steps": SPRAY_12}}):
            with open(p, "w") as f:
                json.dump(doc, f)
            self.assertEqual(load_steps(p), SPRAY_12)
        with open(p, "w") as f:
            json.dump({"status": "clarify", "message": "Which grapes?", "plan": None}, f)
        with self.assertRaises(ValueError):
            load_steps(p)


if __name__ == "__main__":
    unittest.main()
