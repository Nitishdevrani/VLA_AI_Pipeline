import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from vinepilot.planbox import MAX_TEXT, PlanBox

STEPS = [{"op": "routine", "name": "NAV"}, {"op": "routine", "name": "SPRAY"}]


def result(status, plan=True):
    return {"instruction": "x", "status": status, "message": "m", "latency_s": 0.1, "template": None,
            "check": None, "plan": {"steps": STEPS, "summary": "s"} if plan else None}


class FakePopen:
    cmds = []
    release = threading.Event()

    def __init__(self, cmd, **kw):
        FakePopen.cmds.append(cmd)
        self.cmd = cmd

    def poll(self):
        return None if not FakePopen.release.is_set() else 0

    def wait(self, timeout=None):
        FakePopen.release.wait(5)
        return 0


class PlanBoxTest(unittest.TestCase):
    def box(self, res, url="http://x/v1", **kw):
        FakePopen.release.clear()
        self.addCleanup(FakePopen.release.set)
        self.tmp = tempfile.mkdtemp()
        return PlanBox("/nonexistent_map.json", self.tmp, os.getcwd(), url, os.path.join(self.tmp, "none"),
                       planner=lambda *a, **k: res, popen=FakePopen, **kw)

    def test_length_and_empty(self):
        b = self.box(result("ok"))
        self.assertEqual(b.plan("a" * (MAX_TEXT + 1))[0], 400)
        self.assertEqual(b.plan("  ")[0], 400)

    def test_planner_not_ready(self):
        code, body = self.box(result("ok"), url="").plan("spray grape 1")
        self.assertEqual((code, body["status"]), (200, "error"))
        self.assertIn("not ready", body["message"])
        self.assertIn("PLANNER=1", body["message"])

    def test_url_read_lazily_from_file(self):
        b = self.box(result("ok"), url="")
        with open(b.llm_url_file, "w") as f:
            f.write("http://y/v1\n")
        self.assertEqual(b.plan("spray grape 1")[1]["status"], "ok")

    def test_only_runnable_plans_run(self):
        for st, plan in (("clarify", False), ("refuse", False), ("error", False)):
            b = self.box(result(st, plan))
            b.plan("t")
            self.assertEqual(b.execute(b.pending["plan_id"])[0], 409, st)
        b = self.box(result("ok"))
        self.assertEqual(b.execute(1)[0], 409)  # nothing planned yet

    def test_confirm_needs_flag(self):
        b = self.box(result("confirm"))
        b.plan("t")
        self.assertEqual(b.execute(b.pending["plan_id"])[0], 409)
        self.assertEqual(b.execute(b.pending["plan_id"], confirm=True)[0], 200)

    def test_run_and_one_at_a_time(self):
        b = self.box(result("ok"))
        b.plan("t")
        code, body = b.execute(b.pending["plan_id"])
        self.assertEqual(code, 200)
        self.assertEqual(b.execute(b.pending["plan_id"])[0], 409)
        self.assertTrue(os.path.exists(os.path.join(body["started"], "plan.json")))
        self.assertIn("vinepilot.execute", FakePopen.cmds[-1])

    def test_progress_from_log(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.execute(b.pending["plan_id"])
        with open(os.path.join(b.run["dir"], "execution.jsonl"), "w") as f:
            f.write(json.dumps({"i": 0, "op": "routine", "name": "NAV", "ok": True}) + "\n")
        st = b.status()
        self.assertEqual((st["step"], st["of"], st["op"]), (2, 2, "routine SPRAY"))

    def test_run_clears_stop_flag_and_yes_only_for_confirm(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.execute(b.pending["plan_id"])
        self.assertIn("--clear-stop", FakePopen.cmds[-1])
        self.assertNotIn("--yes", FakePopen.cmds[-1])
        b = self.box(result("confirm"))
        b.plan("t")
        b.execute(b.pending["plan_id"], confirm=True)
        self.assertIn("--clear-stop", FakePopen.cmds[-1])
        self.assertIn("--yes", FakePopen.cmds[-1])

    def test_stop_sets_flag_first_even_when_idle(self):
        calls = []
        b = self.box(result("ok"), set_stop=lambda: calls.append(len(FakePopen.cmds)))
        FakePopen.release.set()
        n = len(FakePopen.cmds)
        code, body = b.stop()
        self.assertEqual(code, 200)
        self.assertEqual(calls, [n])  # before the stop executor was started
        self.assertNotIn("--clear-stop", FakePopen.cmds[-1])

    def test_stop_flag_error_does_not_block_stop(self):
        def boom():
            raise RuntimeError("no master")
        b = self.box(result("ok"), set_stop=boom)
        FakePopen.release.set()
        code, body = b.stop()
        self.assertEqual(code, 200)
        self.assertIn("no master", body["flag_error"])

    def test_exit_code_stopped_shows_stopped(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.execute(b.pending["plan_id"])

        run = dict(b.run, proc=SimpleNamespace(wait=lambda: 3))  # EXIT_STOPPED: the stop flag halted it
        b._wait(run, open(os.path.join(self.tmp, "l2.log"), "w"))
        self.assertEqual(run["state"], "stopped")
        run = dict(b.run, proc=SimpleNamespace(wait=lambda: 1))
        b._wait(run, open(os.path.join(self.tmp, "l3.log"), "w"))
        self.assertEqual(run["state"], "failed")

    def test_kill_loop_exception_still_resets_state(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.execute(b.pending["plan_id"])

        def boom():
            raise OSError("poll failed")
        b.run["proc"].poll = boom
        with self.assertRaises(OSError):
            b.stop(grace=0.1)
        self.assertEqual(b.stopping, 0)
        self.assertEqual(b.run["state"], "stopped")

    def test_status_grape_counts(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.execute(b.pending["plan_id"])
        b.run["steps"] = [{"op": "resolve_and_run", "action": "SPRAY", "rows": [2], "all": False}]
        with open(os.path.join(b.run["dir"], "execution.jsonl"), "w") as f:
            f.write(json.dumps({"i": 0, "op": "resolve_and_run", "ok": True, "grapes_total": 3,
                                "grapes_done": 0, "ids": [], "skipped": []}) + "\n")
        b.run["state"] = "done"
        st = b.status()
        self.assertEqual((st["grapes_done"], st["grapes_total"]), (0, 3))

    def test_plan_id_mismatch(self):
        b = self.box(result("ok"))
        b.plan("t")
        self.assertEqual(b.execute(b.pending["plan_id"] - 1)[0], 409)
        self.assertEqual(b.execute(None)[0], 409)

    def test_unreadable_map(self):
        b = self.box(result("ok"))
        b.map_path = os.path.join(self.tmp, "bad.json")
        with open(b.map_path, "w") as f:
            f.write("{not json")
        code, body = b.plan("t")
        self.assertEqual(body["status"], "error")
        self.assertIn("map file unreadable", body["message"])

    def _stop_case(self, script, grace, expect_slow):
        """Runs `script` (bash) as the executor in a real process group and stops it."""
        pidfile = os.path.join(tempfile.mkdtemp(), "child.pid")
        b = self.box(result("ok"), busy=lambda: True)
        real = subprocess.Popen

        def popen(cmd, **kw):
            if "_stop" not in cmd[4]:  # cmd = [python, -u, -m, vinepilot.execute, PLAN, ...]
                return real(["bash", "-c", script.replace("PIDFILE", pidfile)], **kw)
            return FakePopen(cmd)
        b.popen = popen
        b.plan("t")
        self.assertEqual(b.execute(b.pending["plan_id"])[0], 200)
        proc = b.run["proc"]
        def read_pid():
            try:
                with open(pidfile) as f:
                    return f.read().strip()
            except OSError:
                return ""
        for _ in range(100):  # wait for the script to start its child
            if read_pid():
                break
            time.sleep(0.05)
        child = int(read_pid())
        self.assertIsNone(proc.poll())
        FakePopen.release.set()  # the stop executor returns at once
        t0 = time.time()
        code, body = b.stop(grace=grace)
        took = time.time() - t0
        self.assertEqual((code, body["stopped"]), (200, True))
        self.assertEqual(took >= grace, expect_slow, took)
        self.assertIsNotNone(proc.poll())
        for _ in range(100):  # the grandchild is dead (or a zombie waiting for init)
            try:
                dead = open("/proc/%d/stat" % child).read().rsplit(")", 1)[1].split()[0] == "Z"
            except OSError:
                dead = True
            if dead:
                break
            time.sleep(0.05)
        self.assertTrue(dead, "child %d of the executor survived" % child)
        self.assertEqual(b.run["state"], "stopped")
        with open(os.path.join(body["run_dir"], "plan.json")) as f:
            self.assertEqual(json.load(f)["steps"], [{"op": "stop", "exit_routine": True}])
        self.assertEqual(b.status()["state"], "stopped")
        self.assertEqual(b.stop()[1]["stopped"], False)  # idle: only the stop step

    def test_stop_kills_process_group_then_runs_stop_step(self):
        self._stop_case("sleep 60 & echo $! > PIDFILE; wait", 3, False)

    def test_stop_escalates_to_sigterm_when_sigint_is_ignored(self):
        # SIGINT ignored by the executor and its child: only SIGTERM to the group ends them
        self._stop_case("trap '' INT; sleep 60 & echo $! > PIDFILE; wait", 0.5, True)

    def test_execute_refused_while_stopping(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.stopping = 1
        self.assertEqual(b.execute(b.pending["plan_id"]), (409, {"error": "stop in progress"}))

    def test_stop_executor_timeout(self):
        class Hang(FakePopen):
            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("x", timeout)

            def kill(self):
                Hang.killed = True
        b = self.box(result("ok"))
        b.popen = lambda cmd, **kw: Hang(cmd)
        code, body = b.stop(stop_timeout=0.1)
        self.assertEqual((code, body["stopped"]), (500, False))
        self.assertTrue(Hang.killed)

    def test_stop_only_plan_bypasses_409(self):
        b = self.box(result("ok"))
        b.plan("t")
        b.execute(b.pending["plan_id"])
        self.assertEqual(b.execute(b.pending["plan_id"])[0], 409)
        b.pending = dict(result("ok"), plan_id=9)
        b.pending["plan"]["steps"] = [{"op": "stop", "exit_routine": True}]
        FakePopen.release.set()
        code, body = b.execute(9)
        self.assertEqual((code, body["stopped"]), (200, True))
        self.assertEqual(b.run["state"], "stopped")


if __name__ == "__main__":
    unittest.main()
