"""RosBackend stop / abort logic with the ROS service layer faked (no rospy needed)."""
import contextlib
import io
import tempfile
import unittest
from types import SimpleNamespace

from vinepilot.execute import CANCEL_GOAL, ROUTINE_EXIT, RosBackend


class FakeServices:
    """Stands in for _wait_service / _call. on_wait / on_call: srv -> callable run at that moment."""

    def __init__(self, backend, on_wait=None, on_call=None):
        self.b = backend
        self.on_wait = on_wait or {}
        self.on_call = on_call or {}
        self.waited, self.called = [], []
        backend._wait_service = self.wait
        backend._call = self.call

    def wait(self, srv):
        self.waited.append(srv)
        if srv in self.on_wait:
            self.on_wait[srv]()

    def call(self, srv):
        self.called.append(srv)
        if srv in self.on_call:
            self.on_call[srv]()


def raise_(exc):
    def f():
        raise exc
    return f


class StopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.b = RosBackend(self.tmp.name)
        self.b.homed = True
        self.b.IDLE_WAIT, self.b.POLL_S, self.b.SETTLE_S = 0.05, 0.01, 0.0
        self.b.watch = SimpleNamespace(value=None)
        self.flags = []
        self.b.set_stop_flag = self.flags.append
        self.err = io.StringIO()

    def tearDown(self):
        self.tmp.cleanup()

    def stop(self, exit_routine):
        with contextlib.redirect_stderr(self.err):
            return self.b.stop(exit_routine)

    def idle(self):
        self.b.watch.value = False

    def test_busy_routine_exit_then_cancel(self):
        self.b.watch.value = True
        fs = FakeServices(self.b, on_call={ROUTINE_EXIT: self.idle})
        r = self.stop(False)
        self.assertEqual(fs.called, [ROUTINE_EXIT, CANCEL_GOAL])
        self.assertEqual((r["ok"], r["idle_after"], r["busy"]), (True, True, True))

    def test_idle_cancel_only(self):
        self.b.watch.value = False
        fs = FakeServices(self.b)
        r = self.stop(True)
        self.assertEqual(fs.called, [CANCEL_GOAL])
        self.assertTrue(r["ok"])

    def test_routine_exit_raising_still_cancels(self):
        self.b.watch.value = True
        fs = FakeServices(self.b, on_call={ROUTINE_EXIT: raise_(RuntimeError("service down"))})
        r = self.stop(False)
        self.assertEqual(fs.called, [ROUTINE_EXIT, CANCEL_GOAL])
        self.assertEqual(r["called"], [CANCEL_GOAL])
        self.assertIn("service down", r["errors"][ROUTINE_EXIT])
        self.assertFalse(r["ok"])
        self.assertIn("RoutineExit failed", self.err.getvalue())

    def test_routine_exit_wait_timeout_still_cancels(self):
        self.b.watch.value = True
        fs = FakeServices(self.b, on_wait={ROUTINE_EXIT: raise_(TimeoutError("no service"))})
        r = self.stop(False)
        self.assertEqual(fs.called, [CANCEL_GOAL])
        self.assertIn(ROUTINE_EXIT, r["errors"])
        self.assertFalse(r["ok"])

    def test_cancel_goal_error_fails_step(self):
        self.b.watch.value = False
        FakeServices(self.b, on_call={CANCEL_GOAL: raise_(RuntimeError("x"))})
        r = self.stop(False)
        self.assertFalse(r["ok"])
        self.assertIn(CANCEL_GOAL, r["errors"])

    def test_not_idle_after_routine_exit_fails_step(self):
        self.b.watch.value = True  # never drops
        fs = FakeServices(self.b)
        r = self.stop(False)
        self.assertEqual(fs.called, [ROUTINE_EXIT, CANCEL_GOAL])
        self.assertEqual((r["ok"], r["idle_after"]), (False, False))
        self.assertIn("still running", self.err.getvalue())

    def test_busy_turns_idle_before_call_skips_routine_exit(self):
        self.b.watch.value = True  # busy when the stop starts ...
        fs = FakeServices(self.b, on_wait={ROUTINE_EXIT: self.idle})  # ... idle by the time of the call
        r = self.stop(False)
        self.assertEqual(fs.called, [CANCEL_GOAL])
        self.assertEqual(r["skipped"], [ROUTINE_EXIT])
        self.assertTrue(r["ok"])

    def test_routine_timeout_abort_error_keeps_record(self):
        self.b.watch.value = True
        self.b.routine_mod = SimpleNamespace(run=lambda *a: False)  # timed out, still running
        self.b.robot = SimpleNamespace(get=lambda: [1.0, 2.0, 3.0], pose=(1.0, 2.0, 0.05))
        fs = FakeServices(self.b, on_call={ROUTINE_EXIT: raise_(RuntimeError("boom"))})
        with contextlib.redirect_stderr(self.err):
            r = self.b.routine("NAV", 5)
        self.assertEqual(fs.called, [ROUTINE_EXIT, CANCEL_GOAL])
        self.assertFalse(r["ok"])
        self.assertTrue(r["aborted"])
        self.assertEqual(r["abort_calls"], [CANCEL_GOAL])
        self.assertIn(ROUTINE_EXIT, r["abort_errors"])
        self.assertEqual(r["pose_after"], [1.0, 2.0, 3.0])


if __name__ == "__main__":
    unittest.main()
