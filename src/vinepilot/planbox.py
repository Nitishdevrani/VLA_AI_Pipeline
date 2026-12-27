"""Logic behind the live page's instruction box (no ROS, Python 3.8 compatible).

PlanBox keeps the pending plan, answers POST /plan and POST /execute, and runs the executor
(python3 -m vinepilot.execute) as a subprocess, one at a time. live_view.py only adds HTTP and the page.
Progress is read from the run's execution.jsonl.

Stop flag (rosparam /vinepilot/stop, see execute.py): Stop sets it (through `set_stop`, then through the
stop step it runs), so an executor started outside the page halts before its next step too; Run starts
the executor with --clear-stop, since pressing Run is the user asking to move again.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from vinepilot.execute import EXIT_STOPPED, grape_counts
from vinepilot.planner import plan as make_plan
from vinepilot.vineyard import load_map
from vinepilot.vision import PICTURES

MAX_TEXT = 500
MAX_AUDIO = 4_000_000  # bytes, ~2 min of 16 kHz WAV
RUNNABLE = ("ok", "confirm")


def step_label(s):
    """Short text for a step, e.g. 'routine NAV' or 'spray grapes in rows [2]'."""
    if s.get("op") == "routine":
        return "routine %s" % s.get("name")
    if s.get("op") == "resolve_and_run":
        return "%s grapes (rows %s)" % (s.get("action"), "all" if s.get("all") else s.get("rows"))
    if s.get("op") in ("goal", "capture"):
        return "%s grape %s" % (s["op"], s.get("grape_id"))
    return str(s.get("op"))


class PlanBox:
    def __init__(self, map_path, runs_dir, src_dir, llm_url="", llm_url_file="", llm_model="qwen3.5-9b",
                 busy=lambda: False, planner=make_plan, popen=subprocess.Popen, set_stop=lambda: None,
                 speech_url_file="", robot_xy=lambda: None):
        self.map_path, self.runs_dir, self.src_dir = map_path, runs_dir, src_dir
        self.llm_url, self.llm_url_file, self.llm_model = llm_url, llm_url_file, llm_model
        self.busy, self.planner, self.popen = busy, planner, popen
        self.set_stop = set_stop  # sets the shared stop flag (live_view: rosparam /vinepilot/stop)
        self.speech_url_file = speech_url_file  # address of the speech server (src/speech/asr_server.py)
        self.robot_xy = robot_xy  # the robot's (x, y) in the map, for "the nearest grape"
        self.lock = threading.Lock()
        self.plan_seq = 0
        self.stopping = 0     # stop() calls in progress
        self.stop_seq = 0
        self.pending = None   # last planner result, with "plan_id"
        self.run = None       # {"state", "dir", "instruction", "steps", "proc", "exit_code", ...}

    def _url(self):
        if self.llm_url:
            return self.llm_url
        try:
            with open(self.llm_url_file) as f:
                return f.read().strip()
        except (OSError, TypeError):
            return ""

    def speech(self, wav):
        """POST /speech: a WAV recording -> (code, planner dict of what was said, plus "heard" and "speech_s")."""
        if not wav or len(wav) > MAX_AUDIO:
            return 400, {"status": "error", "message": "empty or too long recording"}
        try:
            with open(self.speech_url_file) as f:
                url = f.read().strip()
        except (OSError, TypeError):
            return 503, {"status": "error", "message": "speech is not ready: it needs PLANNER=1 and about 2 minutes"}
        t0 = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url + "/transcribe", data=wav), timeout=30) as r:
                text = json.loads(r.read().decode("utf-8"))["text"].strip()
        except (OSError, ValueError, KeyError) as e:
            return 502, {"status": "error", "message": "speech server failed: %s" % e}
        heard = round(time.time() - t0, 2)
        if not text:
            return 200, {"status": "error", "message": "I heard nothing. Please try again.", "heard": "", "speech_s": heard}
        code, res = self.plan(text)
        return code, dict(res, heard=text, speech_s=heard)

    def plan(self, text):
        """POST /plan: (http code, body dict). The planner dict, or {"status": "error", ...}."""
        text = (text or "").strip()
        if not text:
            return 400, {"status": "error", "message": "empty instruction"}
        if len(text) > MAX_TEXT:
            return 400, {"status": "error", "message": "instruction longer than %d characters" % MAX_TEXT}
        url = self._url()
        entries, err = [], None
        if not url:
            err = ("planner not ready yet: the language model takes about 5 minutes to start, and only "
                   "runs if the job was started with PLANNER=1")
        else:
            try:
                entries = load_map(self.map_path)
            except Exception as e:
                err = "map file unreadable: %s: %s" % (type(e).__name__, e)
        if err:
            res = {"instruction": text, "plan": None, "check": None, "template": None, "status": "error",
                   "message": err, "latency_s": 0.0}
        else:
            res = self.planner(text, entries, url, self.llm_model, robot_busy=bool(self.busy()),
                               pictures=os.path.join(os.path.dirname(self.map_path), PICTURES), robot_xy=self.robot_xy())
        with self.lock:
            self.plan_seq += 1
            res = dict(res, plan_id=self.plan_seq)
            self.pending = res
        return 200, res

    def execute(self, plan_id=None, confirm=False):
        """POST /execute: starts the pending plan. 409 unless plan_id is the current pending plan, it is
        runnable and nothing is running. A plan made only of stop steps does the same as stop()."""
        with self.lock:
            p = self.pending
            if p is None or plan_id != p["plan_id"]:
                return 409, {"error": "this is not the current plan; press Plan again"}
            stop_only = bool(p.get("plan")) and p["status"] in RUNNABLE and all(
                s.get("op") == "stop" for s in p["plan"]["steps"])
        if stop_only:
            return self.stop()
        with self.lock:
            if self.stopping:
                return 409, {"error": "stop in progress"}
            if self.run and self.run["state"] in ("running", "stopping"):
                return 409, {"error": "a plan is already running; press Stop to halt it"}
            p = self.pending
            if not p or not p.get("plan"):
                return 409, {"error": "no runnable plan%s" % (
                    " (status %s: %s)" % (p["status"], p["message"]) if p else "; press Plan first")}
            if p["status"] not in RUNNABLE:
                return 409, {"error": "plan status is %s, not runnable: %s" % (p["status"], p["message"])}
            if p["status"] == "confirm" and not confirm:
                return 409, {"error": "this plan needs explicit confirmation: %s" % p["message"]}
            d = os.path.join(self.runs_dir, time.strftime("%Y%m%d_%H%M%S") + "_%d" % p["plan_id"])
            os.makedirs(d, exist_ok=True)
            steps = p["plan"]["steps"]
            with open(os.path.join(d, "plan.json"), "w") as f:
                json.dump(p, f, indent=1)
            env = dict(os.environ, PYTHONPATH=self.src_dir + os.pathsep + os.environ.get("PYTHONPATH", ""))
            # Run = the user asks to move again: clear a stop flag left by an earlier Stop; the confirm
            # question was answered on the page (confirm=1)
            cmd = [sys.executable, "-u", "-m", "vinepilot.execute", os.path.join(d, "plan.json"),
                   "--map", self.map_path, "--out", d, "--clear-stop"]
            if p["status"] == "confirm":
                cmd.append("--yes")
            log = None
            try:
                log = open(os.path.join(d, "executor.log"), "w")
                proc = self.popen(cmd, cwd=self.src_dir, env=env, stdout=log, stderr=subprocess.STDOUT,
                                  start_new_session=True)
            except Exception as e:
                if log:
                    log.close()
                return 500, {"error": "could not start the executor: %s" % e}
            self.run = {"state": "running", "dir": d, "instruction": p.get("instruction", ""),
                        "steps": steps, "proc": proc, "exit_code": None, "t0": time.time()}
            threading.Thread(target=self._wait, args=(self.run, log), daemon=True).start()
        return 200, {"started": d}

    def _wait(self, run, log):
        code = run["proc"].wait()
        log.close()
        with self.lock:
            run["exit_code"] = code
            if run["state"] == "running":
                # EXIT_STOPPED: halted by the stop flag (a Stop from elsewhere) or a signal
                run["state"] = "done" if code == 0 else ("stopped" if code == EXIT_STOPPED else "failed")

    def _signal(self, proc, sig):
        try:
            os.killpg(proc.pid, sig)
        except (OSError, AttributeError):
            pass

    def stop(self, grace=15.0, stop_timeout=60.0):
        """POST /stop: end the running executor (SIGINT, then TERM, then KILL to its process group, `grace`
        seconds each: the executor needs a few seconds to tear down the launch it started), then run a
        one-step stop plan (cancelGoal; RoutineExit when a routine runs). Works when idle. /execute is
        refused while a stop is in progress. The stop flag is set first, so executors this box did not
        start (CLI runs) halt before their next step; the stop step sets it again."""
        flag_err = None
        try:
            self.set_stop()
        except Exception as e:  # the stop step below still sets it
            flag_err = "%s: %s" % (type(e).__name__, e)
        with self.lock:
            self.stopping += 1
            self.stop_seq += 1
            seq = self.stop_seq
            r = self.run
            killed = bool(r and r["state"] == "running")
            if killed:
                r["state"] = "stopping"
        try:
            if killed:
                proc = r["proc"]
                for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
                    self._signal(proc, sig)
                    t0 = time.time()
                    while proc.poll() is None and time.time() - t0 < grace:
                        time.sleep(0.05)
                    if proc.poll() is not None:
                        break
                # whatever the executor left in its own process group (roslaunch has its own session
                # and is the executor's job to stop)
                self._signal(proc, signal.SIGKILL)
            d = os.path.join(self.runs_dir, "%s_stop%d" % (time.strftime("%Y%m%d_%H%M%S"), seq))
            os.makedirs(d, exist_ok=True)
            steps = [{"op": "stop", "exit_routine": bool(self.busy())}]
            with open(os.path.join(d, "plan.json"), "w") as f:
                json.dump({"steps": steps}, f)
            env = dict(os.environ, PYTHONPATH=self.src_dir + os.pathsep + os.environ.get("PYTHONPATH", ""))
            cmd = [sys.executable, "-u", "-m", "vinepilot.execute", os.path.join(d, "plan.json"),
                   "--map", self.map_path, "--out", d]
            out = {"stopped": killed, "run_dir": d}
            if flag_err:
                out["flag_error"] = flag_err
            code = 200
            try:
                with open(os.path.join(d, "executor.log"), "w") as log:
                    p = self.popen(cmd, cwd=self.src_dir, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
                    try:
                        out["stop_executor_exit"] = p.wait(timeout=stop_timeout)
                    except subprocess.TimeoutExpired:
                        self._signal(p, signal.SIGKILL)
                        p.kill()
                        code, out["stopped"] = 500, False
                        out["error"] = "the stop step did not finish in %s s and was killed" % stop_timeout
            except Exception as e:
                code, out["stopped"] = 500, False
                out["error"] = "stop step failed: %s: %s" % (type(e).__name__, e)
            return code, out
        finally:
            with self.lock:
                self.stopping -= 1
                if killed:  # also after an exception in the kill loop: never stay "stopping"
                    r["state"] = "stopped"
                    try:
                        r["exit_code"] = r["proc"].poll()
                    except Exception:
                        pass

    def status(self):
        """The "execution" entry of status.json, or None before the first run."""
        r = self.run
        if not r:
            return None
        recs = []
        try:
            with open(os.path.join(r["dir"], "execution.jsonl")) as f:
                for line in f:
                    try:
                        recs.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        top = [x for x in recs if "parent" not in x]
        n = len(r["steps"])
        done = len(top)
        k = min(done + 1, n) if r["state"] == "running" else done
        cur = r["steps"][min(done, n - 1)] if n else {}
        out = {"state": r["state"], "step": k, "of": n, "op": step_label(cur) if r["state"] == "running"
               else (step_label(top[-1]) if top else ""), "instruction": r["instruction"],
               "run_dir": r["dir"], "exit_code": r["exit_code"],
               "failed_step": next((step_label(x) for x in recs if x.get("fatal")), None),
               "elapsed_s": round(time.time() - r["t0"], 1) if r["state"] == "running" else None}
        out["grapes_done"], out["grapes_total"] = grape_counts(recs, r["steps"])
        out["stopped_by"] = next((x.get("error") for x in recs if x.get("stopped")), None)
        sub = [x for x in recs if "parent" in x]
        if sub and r["state"] == "running" and sub[-1].get("parent") == done:
            out["detail"] = step_label(sub[-1])
        return out
