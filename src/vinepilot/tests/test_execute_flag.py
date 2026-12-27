"""Stop flag, confirm gating, geofence re-check, grape counts and the signal handler (no ROS needed)."""
import contextlib
import io
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from vinepilot import execute
from vinepilot.execute import (CANCEL_GOAL, EXIT_REFUSED, EXIT_STOPPED, FLAG_STOPPED, ROUTINE_EXIT, STOP_PARAM,
                               DryBackend, RosBackend, StopFlagSet, _Runner, load_steps, main, run_steps)
from vinepilot.tests.test_execute_dry import MAP, SPRAY_12, FakeBackend
from vinepilot.tests.test_execute_stop import FakeServices


class FlagBackend(FakeBackend):
    """FakeBackend with a stop flag; on_routine: name -> callable run when that routine is called."""

    def __init__(self, flag=False, on_routine=None, **kw):
        FakeBackend.__init__(self, **kw)
        self.flag = flag
        self.on_routine = on_routine or {}

    def stop_flag(self):
        return self.flag

    def set_stop_flag(self, value):
        self.calls.append(("set_stop_flag", value))
        self.flag = value

    def routine(self, name, timeout):
        ok = FakeBackend.routine(self, name, timeout)
        if name in self.on_routine:
            self.on_routine[name]()
        return ok

    def stop(self, exit_routine):
        self.flag = True
        return FakeBackend.stop(self, exit_routine)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "out")
        self.map_path = os.path.join(self.tmp.name, "map.json")
        with open(self.map_path, "w") as f:
            json.dump(MAP, f)

    def tearDown(self):
        self.tmp.cleanup()

    def plan_file(self, doc):
        p = os.path.join(self.tmp.name, "plan.json")
        with open(p, "w") as f:
            json.dump(doc, f)
        return p

    def cli(self, argv, backend=None):
        """Runs main(argv + --dry-run); backend replaces the DryBackend main would build."""
        out, err = io.StringIO(), io.StringIO()
        orig = execute.DryBackend
        if backend is not None:
            execute.DryBackend = lambda verbose=False: backend
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    self.assertRaises(SystemExit) as cm:
                main(argv + ["--map", self.map_path, "--out", self.out, "--dry-run"])
        finally:
            execute.DryBackend = orig
        return cm.exception.code, out.getvalue(), err.getvalue()


class StopFlagTest(Base):
    def test_flag_set_during_nav_stops_before_next_step(self):
        fb = FlagBackend()
        fb.on_routine = {"NAV": lambda: setattr(fb, "flag", True)}  # a Stop from elsewhere, mid-NAV
        recs = run_steps(SPRAY_12, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual(fb.calls[-1], ("routine", "NAV"))
        self.assertNotIn(("routine", "SPRAY"), fb.calls)
        self.assertNotIn(("routine", "BASE_HOME"), fb.calls)
        nav, spray = recs[2], recs[3]
        self.assertTrue(nav["ok"])
        self.assertIn("stop flag was set", nav["note"])
        self.assertEqual((spray["name"], spray["ok"], spray["stopped"], spray["error"]),
                         ("SPRAY", False, True, FLAG_STOPPED))
        self.assertEqual(len(recs), 4)
        self.assertTrue(fb.closed)

    def test_flag_inside_resolve_and_run_stops_the_loop(self):
        fb = FlagBackend()
        fb.on_routine = {"APPROACH": lambda: setattr(fb, "flag", True)}
        steps = [{"op": "resolve_and_run", "action": "APPROACH", "rows": [2], "all": False},
                 {"op": "routine", "name": "BASE_HOME"}]
        recs = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertEqual([c[1] for c in fb.calls if c[0] == "goal"], [4])
        self.assertNotIn(("routine", "BASE_HOME"), fb.calls)
        self.assertTrue(recs[-1]["stopped"])
        self.assertEqual(recs[-1]["op"], "resolve_and_run")

    def test_cli_stopped_exit_code(self):
        fb = FlagBackend()
        fb.on_routine = {"NAV": lambda: setattr(fb, "flag", True)}
        code, out, _ = self.cli([self.plan_file({"steps": SPRAY_12})], fb)
        self.assertEqual(code, EXIT_STOPPED)
        self.assertIn("STOPPED (%s)" % FLAG_STOPPED, out)

    def test_cli_refuses_to_start_while_flag_set(self):
        fb = FlagBackend(flag=True)
        code, _, err = self.cli([self.plan_file({"steps": SPRAY_12})], fb)
        self.assertEqual(code, EXIT_REFUSED)
        self.assertIn(STOP_PARAM, err)
        self.assertIn("--clear-stop", err)
        self.assertEqual(fb.calls, [("start",)])  # nothing moved
        self.assertFalse(os.path.exists(os.path.join(self.out, "execution.jsonl")))
        self.assertTrue(fb.closed)

    def test_cli_clear_stop_runs(self):
        fb = FlagBackend(flag=True)
        code, out, _ = self.cli([self.plan_file({"steps": SPRAY_12}), "--clear-stop"], fb)
        self.assertEqual(code, 0, out)
        self.assertEqual(fb.calls[:2], [("start",), ("set_stop_flag", False)])
        self.assertIn(("routine", "SPRAY"), fb.calls)

    def test_stop_only_plan_runs_while_flag_set(self):
        fb = FlagBackend(flag=True)
        code, _, _ = self.cli([self.plan_file({"steps": [{"op": "stop", "exit_routine": True}]})], fb)
        self.assertEqual(code, 0)
        self.assertIn(("stop", True), fb.calls)

    def test_stop_step_halts_the_rest_of_its_plan(self):
        recs = run_steps([{"op": "stop", "exit_routine": False}, {"op": "routine", "name": "BASE_HOME"}],
                         self.map_path, self.out, dry_run=True)
        self.assertTrue(recs[0]["ok"])
        self.assertEqual((recs[1]["ok"], recs[1]["error"]), (False, FLAG_STOPPED))

    def test_dry_backend_stop_sets_flag(self):
        b = DryBackend()
        self.assertFalse(b.stop_flag())
        b.stop(False)
        self.assertTrue(b.stop_flag())

    def test_unreadable_flag_counts_as_set(self):
        fb = FlagBackend()

        def boom():
            raise RuntimeError("master down")
        fb.stop_flag = boom
        with self.assertRaises(StopFlagSet):
            run_steps(SPRAY_12, self.map_path, self.out, dry_run=True, backend=fb)


class ConfirmTest(Base):
    def doc(self, status):
        return {"status": status, "message": "This sprays 6 grapes. Go ahead?",
                "plan": {"steps": SPRAY_12, "summary": "s"}}

    def test_confirm_needs_yes(self):
        p = self.plan_file(self.doc("confirm"))
        with self.assertRaises(ValueError) as cm:
            load_steps(p)
        self.assertIn("--yes", str(cm.exception))
        self.assertEqual(load_steps(p, yes=True), SPRAY_12)
        code, _, err = self.cli([p])
        self.assertEqual(code, EXIT_REFUSED)
        self.assertIn("needs confirmation", err)
        self.assertFalse(os.path.exists(os.path.join(self.out, "execution.jsonl")))
        self.assertEqual(self.cli([p, "--yes"])[0], 0)

    def test_non_runnable_status_never_runs(self):
        for st in ("clarify", "refuse", "error"):
            p = self.plan_file(self.doc(st))
            with self.assertRaises(ValueError):
                load_steps(p, yes=True)
            self.assertEqual(self.cli([p, "--yes"])[0], EXIT_REFUSED, st)

    def test_ok_status_runs(self):
        self.assertEqual(load_steps(self.plan_file(self.doc("ok"))), SPRAY_12)


class GeofenceTest(Base):
    OUT = {"op": "goal", "grape_id": 99, "x": 20.0, "y": 1.2, "qz": 0.0, "qw": 1.0}

    def test_plan_with_outside_goal_refused_before_start(self):
        fb = FlagBackend()
        steps = SPRAY_12[:1] + [self.OUT] + SPRAY_12[2:]
        with self.assertRaises(ValueError) as cm:
            run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)
        self.assertIn("outside the vineyard boundary", str(cm.exception))
        self.assertEqual(fb.calls, [])
        code, _, err = self.cli([self.plan_file({"steps": steps})], fb)
        self.assertEqual(code, EXIT_REFUSED)
        self.assertIn("grape 99", err)

    def test_goal_step_rechecked(self):
        fb = FlagBackend()
        r = _Runner(fb, self.map_path, self.tmp.name, 10, True, False)
        rec, fatal = r.step(0, self.OUT, None)
        self.assertFalse(rec["ok"])
        self.assertTrue(fatal)
        self.assertIn("outside the vineyard boundary", rec["error"])
        self.assertEqual(fb.calls, [])


class GrapeCountTest(Base):
    def test_all_skipped_resolve_is_not_plain_success(self):
        fb = FlagBackend()
        sparse = os.path.join(self.tmp.name, "bad.json")
        with open(sparse, "w") as f:
            json.dump([m for m in MAP if m["id"] in (6, 8)], f)  # no usable pose, outside the fence
        steps = [{"op": "resolve_and_run", "action": "SPRAY", "rows": [], "all": True}]
        recs = run_steps(steps, sparse, self.out, dry_run=True, backend=fb)
        rr = recs[-1]
        self.assertEqual((rr["grapes_done"], rr["grapes_total"]), (0, 2))
        self.assertTrue(rr["note"].startswith("0 of 2 grapes done: 2 unreachable (grape 8: outside"))
        self.assertIn("grape 6: no usable pose", rr["note"])
        code, out, _ = self.cli([self.plan_file({"steps": steps})], FlagBackend())  # the full MAP
        self.assertEqual(code, 0)
        self.assertIn("done: ", out)
        self.assertIn("6 of 8 grapes done", out)  # 'all' selects 8; 6 and 8 are unreachable

    def test_counts_with_nav_failure(self):
        fb = FlagBackend(fail={"NAV": {1}})
        steps = [{"op": "resolve_and_run", "action": "APPROACH", "rows": [2], "all": False}]
        rr = run_steps(steps, self.map_path, self.out, dry_run=True, backend=fb)[-1]
        self.assertEqual((rr["grapes_done"], rr["grapes_total"]), (1, 2))
        self.assertIn("NAV failed for grape 4", rr["note"])


class FakeRospy:
    def __init__(self):
        self.params = {}

    def get_param(self, k, default=None):
        return self.params.get(k, default)

    def set_param(self, k, v):
        self.params[k] = v

    def signal_shutdown(self, reason):
        self.shutdown = reason

    def get_time(self):
        return 0.0


class SignalTest(Base):
    """RosBackend's SIGINT / SIGTERM handler with rospy and the services faked."""

    def setUp(self):
        Base.setUp(self)
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        b = RosBackend(self.out)
        b.homed = True
        b.IDLE_WAIT, b.POLL_S, b.SETTLE_S = 2.0, 0.01, 0.0
        b.rospy = FakeRospy()
        b.watch = SimpleNamespace(value=False)
        b.robot = SimpleNamespace(get=lambda: [0.0, 0.0, 0.0])
        b.start = b.install_signals
        self.b = b

    def busy_routine(self, sig):
        """A routine that runs (status True) until RoutineExit; the signal arrives while it runs."""
        b = self.b

        def run(name, watch, timeout, log):
            watch.value = True
            threading.Timer(0.2, os.kill, (os.getpid(), sig)).start()
            t0 = time.time()
            while watch.value and time.time() - t0 < 10:
                time.sleep(0.02)
            return True
        b.routine_mod = SimpleNamespace(run=run)
        return FakeServices(b, on_call={ROUTINE_EXIT: lambda: setattr(b.watch, "value", False)})

    def check_stopped(self, sig, name):
        launch = subprocess.Popen(["sleep", "60"], start_new_session=True)
        self.addCleanup(lambda: launch.poll() is None and launch.kill())
        self.b.proc, self.b.mode = launch, "navigation"
        fs = self.busy_routine(sig)
        steps = [{"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"},
                 {"op": "routine", "name": "BASE_HOME"}]
        with contextlib.redirect_stderr(io.StringIO()):
            recs = run_steps(steps, self.map_path, self.out, backend=self.b)
        self.assertEqual(fs.called, [ROUTINE_EXIT, CANCEL_GOAL])
        self.assertIs(self.b.rospy.params[STOP_PARAM], True)
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual((r["name"], r["ok"], r["stopped"], r["error"]), ("NAV", False, True, "stopped by " + name))
        self.assertEqual(r["stop"]["called"], [ROUTINE_EXIT, CANCEL_GOAL])
        self.assertEqual(r["stop"]["in_routine"], "NAV")
        self.assertEqual(r["stop"]["launch"]["stopped"], "navigation")
        self.assertIsNotNone(launch.poll())  # the perception launch was stopped
        self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)  # a second signal cannot cut cleanup

    def test_sigint_mid_routine_stops_robot_and_exits(self):
        self.check_stopped(signal.SIGINT, "SIGINT")

    def test_sigterm_mid_routine_stops_robot_and_exits(self):
        self.check_stopped(signal.SIGTERM, "SIGTERM")

    def signal_in_routine(self, status):
        b = self.b
        b.watch.value = status
        fs = FakeServices(b, on_call={ROUTINE_EXIT: lambda: setattr(b.watch, "value", False)})
        b.routine_mod = SimpleNamespace(run=lambda *a: (os.kill(os.getpid(), signal.SIGINT), time.sleep(2))[1])
        with contextlib.redirect_stderr(io.StringIO()):
            recs = run_steps([{"op": "routine", "name": "BASE_HOME"}, {"op": "routine", "name": "MAP"}],
                             self.map_path, self.out, backend=b)
        self.assertEqual(len(recs), 1)
        self.assertTrue(recs[0]["stopped"])
        return fs.called

    def test_signal_when_known_idle_cancels_only(self):
        # routine_status says idle: RoutineExit now would abort the NEXT routine
        self.assertEqual(self.signal_in_routine(False), [CANCEL_GOAL])

    def test_signal_with_unknown_status_in_routine_exits_it(self):
        self.assertEqual(self.signal_in_routine(None), [ROUTINE_EXIT, CANCEL_GOAL])

    def test_signal_between_steps(self):
        b = self.b
        fs = FakeServices(b)
        b.poses = SimpleNamespace(set=lambda *a: os.kill(os.getpid(), signal.SIGINT))
        with contextlib.redirect_stderr(io.StringIO()):
            recs = run_steps([{"op": "goal", "grape_id": 3, "x": -5.0, "y": 4.2, "qz": 0.0, "qw": 1.0},
                              {"op": "routine", "name": "NAV"}], self.map_path, self.out, backend=b)
        self.assertEqual(fs.called, [CANCEL_GOAL])  # not in a routine, status idle
        self.assertEqual((recs[-1]["op"], recs[-1]["stopped"]), ("goal", True))

    def test_stop_step_sets_flag_first(self):
        order = []
        b = self.b
        b.set_stop_flag = lambda v: order.append(("flag", v))
        FakeServices(b, on_call={CANCEL_GOAL: lambda: order.append(("call", CANCEL_GOAL))})
        self.assertTrue(b.stop(False)["ok"])
        self.assertEqual(order, [("flag", True), ("call", CANCEL_GOAL)])


if __name__ == "__main__":
    unittest.main()
