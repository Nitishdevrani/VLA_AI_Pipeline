"""Run a compiled plan (the step list from compile.py) against the simulator.

    python3 -m vinepilot.execute PLAN.json --map MAP.json --out DIR [--timeout 900] [--dry-run]
        [--yes] [--clear-stop]

PLAN.json is the planner's --json output, {"steps": [...]} or a bare step list. A planner output whose
status is "confirm" runs only with --yes; clarify / refuse / error never run. One JSON line per
step goes to DIR/execution.jsonl ({"i", "op", ..., "ok", "wall_s", "sim_s"}); grape steps expanded
by resolve_and_run carry "parent" (the index of that step). Stops at the first failed step, except
a NAV failure inside a multi-grape loop (logged, the loop goes on to the next grape, as mission.py
does) and a capture without frames (logged). Perception launches started here are stopped at the end
(SIGINT, so mapping.launch's map DB flushes). Every grape step's goal must lie inside the geofence.
After every NAV to a published goal the base is fine-parked on it (mission.fine_align; --no-align skips
it); a base still more than ALIGN_MAX_ERR off along the row fails that NAV step. Before SPRAY the
detector's pick must be the bunch in front of the camera (AIM_MAX_X; --no-aim-guard skips the check);
if it is not, the grape is skipped like a NAV failure. An arm whose controller died is repaired and the action tried
once more; a grape that fails twice is skipped the same way if the arm is back home.

Stop flag: the rosparam /vinepilot/stop (bool) is set by every stop path (the page's Stop, a stop step,
this executor's SIGINT/SIGTERM handler). The executor checks it before starting and before each step
(stop steps excepted): set before starting -> refuse to start (exit 2) unless --clear-stop; set later
-> record the step as "stopped by stop flag" and exit 3 without moving the robot. On SIGINT/SIGTERM
the executor stops the robot (cancelGoal; RoutineExit only while a routine runs), sets the flag,
stops its perception launch and exits 3.

The real backend needs the simulator container (rospy, cv2, numpy, frasky_mission). It is imported
lazily, so this module and --dry-run work with the standard library alone.
"""
import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time

from vinepilot.checks import skip_reason
from vinepilot.compile import grape_steps
from vinepilot.parking import HOME_NEAR, entrance, off_goal
from vinepilot.vision import PICTURES
from vinepilot.targets import EMPTY, is_empty, select, unknown_ids
from vinepilot.vineyard import goal_pose, in_geofence, load_map

ACTIONS = ("APPROACH", "SPRAY", "GRASP")
LOG_NAME = "execution.jsonl"
NOW_NAME = "current.json"  # the step being run now, for the live view (rewritten before every step)
ROUTINE_EXIT = "/robot_frasky/RoutineExit"
CANCEL_GOAL = "/auto2ark/cancelGoal"
STOP_PARAM = "/vinepilot/stop"
EXIT_FAILED, EXIT_REFUSED, EXIT_STOPPED = 1, 2, 3
FLAG_STOPPED = "stopped by stop flag"
# After NAV, fine parking (mission.fine_align) brings the base to within ~1.5 cm of the goal along the
# row. NAV alone stops 0.15-0.20 m off (move_base xy_goal_tolerance 0.20 m; grapes are 0.225 m apart),
# which is how the Nov spray on grape 15 hit 14. A base still further off than this after parking fails
# the NAV step, so the action never runs at a neighbouring grape.
ALIGN_MAX_ERR = 0.075  # m along the row, a third of a grape spacing
# The organizers' SPRAY aims at /robot_frasky/frasky_detection/closest_grape_pose (camera frame; x to the
# right), not at the map grape. After fine parking the right bunch sits within ~0.1 m of the camera
# centre; when the detector misses it, it picks a bunch one spacing (~0.22 m) to the side and the spray
# lands on the neighbour (results/20261215_0107_spray10, grape 11). So SPRAY runs only once the detector's
# pick is within AIM_MAX_X of the centre; otherwise wait, re-park AIM_NUDGES along the row and look again,
# and finally skip the grape.
CLOSEST_TOPIC = "/robot_frasky/frasky_detection/closest_grape_pose"
AIM_MAX_X = 0.11     # m, half a grape spacing
AIM_HOLD_S = 1.5     # the pick must stay centred this long (wall s)
AIM_WAIT_S = 10.0    # per look
AIM_NUDGES = (0.0, 0.04, -0.04)  # m along the goal heading, one look each
# move_base sometimes gives up at a row end and NAV (or MAP) still reports done (results/20261216_1500_spray_coco).
NAV_RETRIES = 2      # back off, clear the costmaps and call NAV again this often
MAP_PASSES = 3       # drive the MAP route again after an aborted goal; the frames of all passes are combined
CLEAR_COSTMAPS = "/move_base/clear_costmaps"
MOVE_BASE_RESULT = "/move_base/result"
ABORTED = 4          # actionlib GoalStatus
MIN_REFINED = 0.8    # keep the raw map if the second mapping stage finds fewer than this share of its entries
NEVER_RUN = ("clarify", "refuse", "error")


class StopFlagSet(RuntimeError):
    """The stop flag was set before the plan started (and --clear-stop was not given)."""


class Interrupted(BaseException):
    """Raised by the executor's SIGINT/SIGTERM handler (BaseException: no `except Exception` swallows it)."""

    def __init__(self, signame):
        BaseException.__init__(self, signame)
        self.signame = signame


def load_steps(path, yes=False):
    """Step list from a plan file: planner output, {"steps": [...]} or a list. ValueError if there is no
    plan, if the planner status is clarify / refuse / error, or if it is "confirm" and yes is False."""
    with open(path) as f:
        doc = json.load(f)
    if isinstance(doc, list):
        return doc
    status, msg = doc.get("status"), doc.get("message", "")
    if status in NEVER_RUN:
        raise ValueError("plan status is %s, not runnable: %s" % (status, msg))
    if status == "confirm" and not yes:
        raise ValueError("this plan needs confirmation (%s); run again with --yes to go ahead" % msg)
    if "steps" in doc:
        return doc["steps"]
    if doc.get("plan"):
        return doc["plan"]["steps"]
    raise ValueError("no plan to run (status %s: %s)" % (status, msg))


def check_steps(steps):
    """Errors in a step list the executor refuses before moving: goals outside the vineyard geofence
    (defence in depth: compile.py only writes checked poses, but step lists can be written by hand)."""
    errors = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict) or "op" not in s:
            errors.append("step %d: not a step object" % i)
        elif s["op"] == "goal":
            try:
                inside = in_geofence(float(s["x"]), float(s["y"]))
            except (KeyError, TypeError, ValueError):
                errors.append("step %d: goal without numeric x / y" % i)
                continue
            if not inside:
                errors.append("step %d: goal for grape %s at (%s, %s) is outside the vineyard boundary"
                              % (i, s.get("grape_id"), s["x"], s["y"]))
    return errors


def stop_only(steps):
    return all(s.get("op") == "stop" for s in steps)


def resolve(entries, target, robot_xy=None):
    """Entries for a deferred grape mission (targets.py): (entry, pose) pairs and skipped [{id, reason}]."""
    if is_empty(target):
        return [], []
    posed, skipped = [], [{"id": i, "reason": "not in the map"} for i in unknown_ids(target, entries)]
    for e in select(target, entries, robot_xy):
        reason = skip_reason(e)  # the same filters as the plan checks
        if reason:
            skipped.append({"id": e.get("id"), "reason": reason})
        else:
            posed.append((e, goal_pose(e)))
    return posed, skipped


def once(entries):
    """One entry per id, the last one: the map node has written every entry twice after a store request."""
    return list({e["id"]: e for e in entries}.values())


def better_map(raw, refined):
    """The second-stage map unless it lost too many grapes (then something went wrong with the frames or signs)."""
    return refined if refined and len(refined) >= MIN_REFINED * len(raw) else raw


def store_pictures(src, map_file):
    """Puts the per-grape pictures beside the map they belong to; without new ones the old folder goes (its pictures
    would show other grapes than the new map's numbers)."""
    dst = os.path.join(os.path.dirname(map_file), PICTURES)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    if src and os.path.isdir(src):
        shutil.copytree(src, dst)


def expand(action, posed):
    """The per-grape steps compile.py writes for resolved entries."""
    steps = []
    for e, p in posed:
        steps += grape_steps(e["id"], p, action)
    return steps


def stop_calls(exit_routine, busy):
    """Services a stop step calls. cancelGoal always. RoutineExit when the status topic says a routine
    runs (busy True), or the plan says so (exit_routine) and the status is unknown (busy None); never
    when known idle (busy False), since RoutineExit while idle aborts the NEXT routine."""
    calls = []
    if busy is True or (exit_routine and busy is not False):
        calls.append(ROUTINE_EXIT)
    calls.append(CANCEL_GOAL)
    return calls


def descendants(pid):
    """All descendant pids of pid (Linux /proc), children before grandchildren."""
    out, todo = [], [pid]
    while todo:
        p = todo.pop(0)
        kids = []
        for task in (os.listdir("/proc/%d/task" % p) if os.path.isdir("/proc/%d/task" % p) else []):
            try:
                with open("/proc/%d/task/%s/children" % (p, task)) as f:
                    kids += [int(k) for k in f.read().split()]
            except (OSError, ValueError):
                pass
        for k in kids:
            if k not in out:
                out.append(k)
                todo.append(k)
    return out


def _grape_step(s):
    return s["op"] in ("goal", "capture") or (s["op"] == "routine" and s["name"] in ("NAV",) + ACTIONS)


def loop_sizes(steps):
    """Per step index: the number of grapes in the grape loop it belongs to (0 outside any loop).
    A loop is a maximal run of goal / NAV / action / capture steps starting with a goal."""
    sizes = [0] * len(steps)
    i = 0
    while i < len(steps):
        if steps[i]["op"] != "goal":
            i += 1
            continue
        j = i
        while j < len(steps) and _grape_step(steps[j]):
            j += 1
        n = sum(1 for s in steps[i:j] if s["op"] == "goal")
        for k in range(i, j):
            sizes[k] = n
        i = j
    return sizes


def _norm(res):
    if res is None:
        return {"ok": True}
    if isinstance(res, bool):
        return {"ok": res}
    out = dict(res)
    out.setdefault("ok", True)
    return out


class _Runner:
    def __init__(self, backend, map_path, out_dir, timeout, dry_run, verbose):
        self.b = backend
        self.verbose = verbose
        self.map_path = map_path
        self.out = out_dir
        self.timeout = timeout
        self.dry_run = dry_run
        self.records = []
        self.sign_numbers = True  # grape ids of the current map = numbers on the signs
        self.failed_ids = []  # grapes skipped after a NAV failure inside a loop
        self.log_path = os.path.join(out_dir, LOG_NAME)
        self.current = None  # (i, step, parent) of the step being run, for the signal record
        self.grape = None  # grape_id of the latest goal step, for the live view
        self.stopped = None  # why the run was stopped (stop flag / signal), else None

    def flag(self):
        """The shared stop flag; True if it cannot be read (do not move on an unknown state)."""
        f = getattr(self.b, "stop_flag", None)
        if f is None:
            return False
        try:
            return bool(f())
        except Exception:
            return True

    def _sim(self):
        try:
            return self.b.sim_time()
        except Exception:
            return None

    def _write(self, rec):
        if self.dry_run:
            rec["dry_run"] = True
        self.records.append(rec)
        with open(self.log_path, "a") as f:
            f.write(json.dumps(rec) + "\n")
        if self.verbose:
            print("[%s] %s" % (rec["i"] if "parent" not in rec else "%s.%s" % (rec["parent"], rec["i"]),
                               json.dumps(rec)), flush=True)

    def run_list(self, steps, parent=None):
        """Runs steps; False if a fatal failure stopped them."""
        sizes = loop_sizes(steps)
        i = 0
        while i < len(steps):
            s = steps[i]
            if self.stopped or (s["op"] != "stop" and self.flag()):
                rec = dict(s, i=i, ok=False, fatal=True, stopped=True, error=FLAG_STOPPED)
                if parent is not None:
                    rec["parent"] = parent
                self.stopped = self.stopped or FLAG_STOPPED
                self._write(rec)
                return False
            self.current = (i, s, parent)
            self.now(i, s, parent, len(steps))
            rec, fatal = self.step(i, s, parent)
            self.current = None
            if not rec["ok"]:
                if s["op"] == "routine" and (
                        s["name"] == "NAV" or rec.get("aim_failed") or rec.get("arm_ready")) and sizes[i] > 1:
                    rec["note"] = "%s failed inside a %d-grape loop; going on to the next grape" % (s["name"], sizes[i])
                    gid = next((t["grape_id"] for t in reversed(steps[:i]) if t["op"] == "goal"), None)
                    self.failed_ids.append(gid)
                    self._write(rec)
                    i += 1
                    while i < len(steps) and sizes[i] and steps[i]["op"] != "goal":
                        i += 1
                    continue
                if rec.get("not_home") and i + 1 < len(steps) and not self.stopped:
                    rec["note"] = "going on with the next step from here"  # it drives from wherever the base is
                    fatal = False
                if fatal:
                    rec["fatal"] = True
                    if self.stopped:
                        rec["stopped"] = True
                    self._write(rec)
                    return False
            self._write(rec)
            i += 1
        return True

    def now(self, i, s, parent, of, state="running"):
        """Writes <out>/current.json: what the robot is doing now (read by live_view.py). Never raises."""
        if s is not None and s.get("op") == "goal":
            self.grape = s.get("grape_id")
        cur = {"state": state, "t": round(time.time(), 2), "i": i, "of": of, "parent": parent,
               "op": s.get("op") if s else None, "name": s.get("name") if s else None,
               "action": s.get("action") if s else None, "grape_id": self.grape}
        try:
            tmp = os.path.join(self.out, NOW_NAME + ".tmp")
            with open(tmp, "w") as f:
                json.dump(cur, f)
            os.replace(tmp, os.path.join(self.out, NOW_NAME))
        except OSError:
            pass

    def step(self, i, s, parent):
        """Runs one step. Returns (record, fatal_if_failed)."""
        op = s["op"]
        rec = dict(s)
        rec["i"] = i
        if parent is not None:
            rec["parent"] = parent
        t0, s0 = time.time(), self._sim()
        rec["t_start"] = round(t0, 2)  # wall clock, to line the log up with other recorders
        fatal = op != "capture"
        try:
            if op == "perception":
                res = _norm(self.b.perception(s["mode"]))
            elif op == "goal":
                err = check_steps([s])
                if err:  # never publish a goal outside the vineyard
                    res = {"ok": False, "error": err[0].split(": ", 1)[1]}
                else:
                    res = _norm(self.b.goal(s["grape_id"], s["x"], s["y"], s["qz"], s["qw"]))
            elif op == "routine":
                res = _norm(self.b.routine(s["name"], self.timeout))
            elif op == "capture":
                res = _norm(self.b.capture(s["grape_id"], s["action"], self.out))
            elif op == "store_map":
                res = _norm(self.b.store_map(self.map_path))
                if res["ok"] and res.get("map_file"):
                    self.map_path = res["map_file"]  # resolve_and_run reads the freshly stored map
                    self.sign_numbers = res.get("refine", {}).get("used") != "raw"
            elif op == "stop":
                res = _norm(self.b.stop(bool(s.get("exit_routine"))))
            elif op == "resolve_and_run":
                res = self.resolve_and_run(i, s)
            else:
                res = {"ok": False, "error": "unknown op %r" % op}
        except Exception as e:  # a backend error fails the step, never the whole process
            res = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        if op == "routine" and self.flag():
            res["note"] = "the stop flag was set while this routine ran (it was ended from outside)"
        rec.update(res)
        rec["wall_s"] = round(time.time() - t0, 1)
        s1 = self._sim()
        rec["sim_s"] = round(s1 - s0, 1) if s0 is not None and s1 is not None else None
        return rec, fatal

    def resolve_and_run(self, i, s):
        entries = load_map(self.map_path)
        target = {k: v for k, v in s.items() if k in EMPTY}
        numbered = [k for k in ("ids", "ranges", "exclude_ids", "pick") if target.get(k)]
        if numbered and not self.sign_numbers:  # never spray a grape by a number that means something else
            return {"ok": False, "map": self.map_path, "ids": [], "skipped": [], "failed_ids": [], "grapes_done": 0,
                    "grapes_total": len(target.get("ids", [])),
                    "error": "the new map's grape numbers are not the numbers on the signs; not going by number"}
        posed, skipped = resolve(entries, target)
        ids = [e["id"] for e, _ in posed]
        if self.verbose:
            print("[%d] resolve_and_run %s rows=%s all=%s on %s (%d entries): ids %s, skipped %s"
                  % (i, s["action"], s.get("rows"), s.get("all"), self.map_path, len(entries), ids, skipped),
                  flush=True)
        n_failed, n_rec = len(self.failed_ids), len(self.records)
        ok = self.run_list(expand(s["action"], posed), parent=i)
        done = grapes_done(self.records[n_rec:])
        total = len(ids) + len(skipped)
        out = {"ok": ok, "map": self.map_path, "ids": ids, "skipped": skipped,
               "failed_ids": self.failed_ids[n_failed:], "grapes_done": done, "grapes_total": total}
        if done < total:
            # not a plain success: say how many of the selected grapes were really done, and why not
            why = []
            if skipped:
                why.append("%d unreachable (%s)" % (len(skipped), "; ".join(
                    "grape %s: %s" % (x["id"], x["reason"]) for x in skipped)))
            if out["failed_ids"]:
                why.append("NAV failed for grape %s" % ", ".join(str(g) for g in out["failed_ids"]))
            out["note"] = "%d of %d grapes done%s" % (done, total, ": " + ", ".join(why) if why else "")
        return out


def grapes_done(records):
    """Grapes whose action routine (APPROACH / SPRAY / GRASP) finished ok, among these records."""
    return sum(1 for r in records if r.get("op") == "routine" and r.get("name") in ACTIONS and r.get("ok"))


def grape_counts(records, steps):
    """(done, total) grapes over a run: total = the plan's explicit goal steps plus what its
    resolve_and_run steps selected (known once they ran)."""
    total = sum(1 for s in steps if s.get("op") == "goal")
    total += sum(r.get("grapes_total", 0) for r in records
                 if r.get("op") == "resolve_and_run" and "parent" not in r)
    return grapes_done(records), total


def run_steps(steps, map_path, out_dir, timeout=900, dry_run=False, backend=None, verbose=False,
              clear_stop=False, align=True, aim_guard=True):
    """Runs a step list; returns the per-step records (also appended to <out_dir>/execution.jsonl).
    backend=None picks DryBackend when dry_run, else RosBackend (simulator container only).
    ValueError if a step is unsafe (check_steps); StopFlagSet if the stop flag is set and clear_stop is
    False (a plan of stop steps only always runs). SIGINT / SIGTERM (real backend) end the run with a
    "stopped" record after the backend stopped the robot. align: fine parking after each NAV to a goal
    (RosBackend only). aim_guard: before SPRAY, wait for the detector to pick the bunch in front of the
    camera (RosBackend only)."""
    errors = check_steps(steps)
    if errors:
        raise ValueError("refusing the plan: " + "; ".join(errors))
    os.makedirs(out_dir, exist_ok=True)
    if backend is None:
        backend = DryBackend(verbose) if dry_run else RosBackend(out_dir, align=align, aim_guard=aim_guard)
    runner = _Runner(backend, map_path, out_dir, timeout, dry_run, verbose)
    try:
        backend.start()
        if clear_stop and hasattr(backend, "set_stop_flag"):
            backend.set_stop_flag(False)
        elif not stop_only(steps) and runner.flag():
            raise StopFlagSet("the stop flag %s is set (a Stop was pressed); not starting. Run again with "
                              "--clear-stop once the robot may move (the page's Run clears it too)" % STOP_PARAM)
        runner.run_list(steps)
    except Interrupted as e:
        rec = {"op": "signal", "i": None, "ok": False, "fatal": True, "stopped": True,
               "error": "stopped by %s" % e.signame}
        if runner.current:
            i, s, parent = runner.current
            rec = dict(s, i=i, ok=False, fatal=True, stopped=True, error="stopped by %s" % e.signame)
            if parent is not None:
                rec["parent"] = parent
        if runner.records:
            last = runner.records[-1]
            rec["after"] = {k: last[k] for k in ("i", "op", "name", "grape_id", "parent") if k in last}
        rec["stop"] = backend.interrupt_cleanup()
        runner.stopped = rec["error"]
        runner._write(rec)
    finally:
        runner.now(None, None, None, None, state="stopped" if runner.stopped else "ended")
        backend.close()
    return runner.records


class DryBackend:
    """Prints the robot calls instead of making them (silent unless verbose)."""

    def __init__(self, verbose=False):
        self.verbose = verbose
        self.flag = False  # an in-memory stop flag (no ROS here)

    def _say(self, text):
        if self.verbose:
            print("  (dry) " + text, flush=True)

    def start(self):
        pass

    def sim_time(self):
        return 0.0

    def perception(self, mode):
        self._say("roslaunch frasky_detection %s.launch" % mode)

    def goal(self, grape_id, x, y, qz, qw):
        self._say("publish /orchestrator/robot_pose for %s: %s" % (grape_id, (x, y, qz, qw)))

    def routine(self, name, timeout):
        self._say("/robot_frasky/Routine %s" % name + (" (then fine parking on the goal)" if name == "NAV" else ""))
        return True

    def capture(self, grape_id, action, out_dir):
        self._say("capture %s.png (%s)" % (grape_id, action))

    def store_map(self, map_path):
        self._say("/robot_frasky/frasky_detection/store_crop_map")

    def stop(self, exit_routine):
        self.flag = True
        calls = stop_calls(exit_routine, None)
        self._say("stop: set %s, %s" % (STOP_PARAM, ", ".join(calls)))
        return {"ok": True, "called": calls}

    def stop_flag(self):
        return self.flag

    def set_stop_flag(self, value):
        self.flag = bool(value)

    def interrupt_cleanup(self):
        self.flag = True
        return {"ok": True}

    def close(self):
        pass


LANE_TO_GRAPE, BUNCH_Z = 0.88, 0.99  # m, base to row side and bunch height in the map frame (mapping/build_map.py)
ARM_HOME_S = 120  # s for HOMING after an arm repair
LIBCUDA = "/.singularity.d/libs/libcuda.so.1"  # preloaded so YOLO finds the GPU in the container
STORE_SRV = "/robot_frasky/frasky_detection/store_crop_map"
# substrings of the node names each launch must bring up before the next step runs
LAUNCH_NODES = {"mapping": ("crop_map_db", "crop_estimator_x_coord"),
                "navigation": ("active_perception",)}
OTHER_NODES = {"mapping": "active_perception", "navigation": "crop_map_db"}
SERVICE_WAIT = 10.0  # s to wait for a stop / store service before failing the step
DETECTION_TOPIC = "/robot_frasky/detection_img"


def _default_sigint():
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # background shells hand SIGINT down as ignored


class RosBackend:
    """Drives the simulator with rospy and the frasky_mission helpers (container only)."""

    IDLE_WAIT = 30.0  # s to wait for routine_status to drop after RoutineExit
    POLL_S = 0.2
    SETTLE_S = 1.0  # extra wait after the routine went idle, before cancelGoal

    def __init__(self, out_dir, node_wait=180.0, align=True, aim_guard=True):
        self.out = out_dir
        self.node_wait = node_wait
        self.align = align
        self.aim_guard = aim_guard
        self.closest = None  # (wall time, [x, y, z]) of the detector's latest pick, camera frame
        self.arm = None  # frasky_mission.arm.ArmWatch in the simulator
        self.last_goal = None  # (x, y, yaw) of the last published goal, for fine parking after NAV
        self.proc = None
        self.mode = None
        self.logf = None
        self.homed = False   # the arm looks sideways only after HOMING (a fresh simulator starts looking ahead)
        self.diag = None     # frame logger running during MAP
        self.aborts = 0      # move_base goals that ended ABORTED
        self.in_routine = None  # name of the routine this executor is waiting for, else None
        self.watch = None

    def start(self):
        src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, os.path.join(src, "frasky_mission"))
        import rospy
        import mission
        import routine
        self.rospy, self.mission, self.routine_mod = rospy, mission, routine
        # rospy's own SIGINT handler only shuts rospy down: the routine would go on, and every later
        # service call fail. Our handler stops the robot first (install_signals).
        rospy.init_node("vinepilot_execute", anonymous=True, disable_signals=True)
        self.install_signals()
        rospy.wait_for_service(routine.SERVICE, timeout=120)
        self.watch = routine.StatusWatch()
        self.poses = mission.PosePublisher()
        self.frames = mission.FrameKeeper()
        self.robot = mission.RobotPose()
        try:
            import arm
            self.arm = arm.ArmWatch()
        except ImportError as e:  # no franka messages: no arm supervision
            print("no arm supervision: %s" % e, flush=True)
        from geometry_msgs.msg import PoseStamped
        rospy.Subscriber(CLOSEST_TOPIC, PoseStamped, self._closest, queue_size=1)
        from move_base_msgs.msg import MoveBaseActionResult
        rospy.Subscriber(MOVE_BASE_RESULT, MoveBaseActionResult, self._nav_result, queue_size=10)
        time.sleep(2)  # let the subscriptions connect

    # --- stop flag and signals
    def stop_flag(self):
        return bool(self.rospy.get_param(STOP_PARAM, False))

    def set_stop_flag(self, value):
        self.rospy.set_param(STOP_PARAM, bool(value))

    def install_signals(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, self._on_signal)

    def _on_signal(self, signum, frame):
        """Only unwinds the main thread (Interrupted); the robot is stopped by interrupt_cleanup() in
        run_steps, outside the handler, so no rospy lock held by the interrupted code is needed here.
        Further SIGINT / SIGTERM are ignored so they cannot cut the cleanup short (SIGKILL still can)."""
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise Interrupted(signal.Signals(signum).name)

    def interrupt_cleanup(self):
        """After SIGINT / SIGTERM: set the stop flag, stop the robot (cancelGoal always; RoutineExit only
        while a routine runs, by routine_status or because this executor is waiting for one and the
        status is unknown; never when known idle), then stop the perception launch. Never raises."""
        out = {}
        try:
            self.set_stop_flag(True)
            out["flag_set"] = True
        except Exception as e:
            out["flag_error"] = "%s: %s" % (type(e).__name__, e)
        busy = self.watch.value if self.watch is not None else None
        try:
            out.update(self._stop_robot(stop_calls(bool(self.in_routine), busy)))
        except Exception as e:
            out["ok"] = False
            out["stop_error"] = "%s: %s" % (type(e).__name__, e)
        out["busy"], out["in_routine"] = busy, self.in_routine
        try:
            self._stop_diag()
            info = self._stop_launch()
            if info:
                out["launch"] = info
        except Exception as e:
            out["launch_error"] = "%s: %s" % (type(e).__name__, e)
        print("stopped by signal: %s" % out, file=sys.stderr, flush=True)
        return out

    def sim_time(self):
        return self.rospy.get_time()

    def _wait_service(self, srv):
        self.rospy.wait_for_service(srv, timeout=SERVICE_WAIT)

    def _call(self, srv):
        from std_srvs.srv import Empty
        self.rospy.ServiceProxy(srv, Empty)()

    def _stop_robot(self, services):
        """Calls the stop services in order and never raises. Each service is tried on its own, so a
        failing RoutineExit never prevents cancelGoal; errors are recorded per service. RoutineExit is
        skipped if routine_status says idle right before the call (the routine ended meanwhile: an
        idle RoutineExit would abort the next routine). After RoutineExit it waits (<= IDLE_WAIT s) for
        routine_status to drop before cancelGoal: a running NAV re-sends its goal to the base every
        second, and a goal re-sent just after cancelGoal is accepted again (job 65555308: the base
        drove on to the aborted NAV target and the next BASE_HOME was ignored).
        ok: every attempted call succeeded and, if RoutineExit was called, the routine went idle."""
        called, skipped, errors = [], [], {}
        for srv in services:
            try:
                self._wait_service(srv)
                if srv == ROUTINE_EXIT and self.watch.value is False:
                    skipped.append(srv)
                    continue
                self._call(srv)
                called.append(srv)
            except Exception as e:
                errors[srv] = "%s: %s" % (type(e).__name__, e)
                print("WARNING: %s failed: %s" % (srv, errors[srv]), file=sys.stderr, flush=True)
                continue
            if srv == ROUTINE_EXIT:
                t0 = time.time()
                while self.watch.value is True and time.time() - t0 < self.IDLE_WAIT:
                    time.sleep(self.POLL_S)
                time.sleep(self.SETTLE_S)
        idle_after = self.watch.value is not True
        res = {"called": called, "idle_after": idle_after}
        if skipped:
            res["skipped"] = skipped
        if errors:
            res["errors"] = errors
        res["ok"] = not errors and (idle_after or ROUTINE_EXIT not in called)
        if ROUTINE_EXIT in called and not idle_after:
            print("WARNING: a routine is still running %.0f s after RoutineExit" % self.IDLE_WAIT,
                  file=sys.stderr, flush=True)
        return res

    def _abort(self):
        """Stops a routine still running after a failed wait, so the next call is not ignored."""
        res = self._stop_robot([ROUTINE_EXIT, CANCEL_GOAL])
        out = {"aborted": True, "abort_calls": res["called"], "idle_after_abort": res["idle_after"]}
        for k in ("skipped", "errors"):
            if k in res:
                out["abort_" + k] = res[k]
        return out

    # --- perception
    def _nodes(self):
        import rosnode
        try:
            return rosnode.get_node_names()
        except Exception:
            return []

    def _stop_launch(self):
        if self.proc is None:
            return None
        info = {"stopped": self.mode}
        if self.proc.poll() is None:
            t0 = time.time()
            # SIGINT to roslaunch: it shuts its nodes down cleanly (crop_map_db writes the map) and exits
            os.kill(self.proc.pid, signal.SIGINT)
            try:
                self.proc.wait(timeout=40)
            except subprocess.TimeoutExpired:
                # roslaunch starts each node in its own session, so killing roslaunch's process group
                # would leave the nodes (YOLO holding GPU memory, crop_map_db) running: kill every
                # descendant by pid, then drop their stale registrations from the master.
                pids = descendants(self.proc.pid)
                for pid in [self.proc.pid] + pids:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
                self.proc.wait()
                info.update({"killed": True, "killed_pids": len(pids) + 1})
                try:
                    subprocess.run(["rosnode", "cleanup"], input="y\n", universal_newlines=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                except Exception as e:
                    info["cleanup_error"] = str(e)
            info["stop_s"] = round(time.time() - t0, 1)
        self.proc, self.mode = None, None
        if self.logf:
            self.logf.close()
            self.logf = None
        return info

    def perception(self, mode):
        if self.mode == mode and self.proc is not None and self.proc.poll() is None:
            return {"ok": True, "already_running": True}
        res = {"ok": False}
        prev = self._stop_launch()
        if prev:
            res["previous"] = prev
        same = [n for n in self._nodes() if any(w in n for w in LAUNCH_NODES[mode])]
        if same:
            # e.g. sim_live.sbatch MAPPING=1: a second copy would fight over the same node names
            res["error"] = ("%s.launch nodes already running, not started here: %s (start the job "
                            "without MAPPING=1 or stop that launch)" % (mode, same))
            return res
        foreign = [n for n in self._nodes() if OTHER_NODES[mode] in n]
        if foreign:
            res["warning"] = "nodes of the other launch are running (not started here): %s" % foreign
        env = dict(os.environ)
        if os.path.exists(LIBCUDA):
            env["LD_PRELOAD"] = LIBCUDA
        log_path = os.path.join(self.out, "%s_launch.log" % mode)
        self.logf = open(log_path, "a")
        self.proc = subprocess.Popen(["roslaunch", "--screen", "frasky_detection", "%s.launch" % mode],
                                     stdout=self.logf, stderr=subprocess.STDOUT, env=env,
                                     start_new_session=True, preexec_fn=_default_sigint)
        self.mode = mode
        res.update({"pid": self.proc.pid, "log": log_path})
        t0 = time.time()
        while time.time() - t0 < self.node_wait:
            if self.proc.poll() is not None:
                res["error"] = "roslaunch exited with %s (see %s)" % (self.proc.returncode, log_path)
                return res
            names = self._nodes()
            if all(any(w in n for n in names) for w in LAUNCH_NODES[mode]):
                break
            time.sleep(2)
        else:
            res["error"] = "nodes %s not up after %.0f s" % (LAUNCH_NODES[mode], self.node_wait)
            return res
        res["nodes_up_s"] = round(time.time() - t0, 1)
        # YOLO loads its weights after the node registers: wait for its first annotated frame
        from sensor_msgs.msg import Image
        try:
            self.rospy.wait_for_message(DETECTION_TOPIC, Image, timeout=self.node_wait)
            res["first_detection_img_s"] = round(time.time() - t0, 1)
        except Exception:
            res["warning_detection"] = "no %s message within %.0f s" % (DETECTION_TOPIC, self.node_wait)
        res["ok"] = True
        if mode == "mapping":
            self._start_diag()
        return res

    def _start_diag(self):
        """Logs camera frames with their poses during MAP, for the second mapping stage."""
        src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.diag_dir = os.path.join(self.out, "diag")
        with open(os.path.join(self.out, "diag_logger.log"), "a") as log:
            self.diag = subprocess.Popen(
                [sys.executable, os.path.join(src, "frasky_mission", "diag_logger.py"), "--out", self.diag_dir,
                 "--every-n", "2"], stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                preexec_fn=_default_sigint)

    def _stop_diag(self):
        if self.diag is None:
            return
        if self.diag.poll() is None:
            self.diag.send_signal(signal.SIGINT)
            try:
                self.diag.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.diag.kill()
        self.diag = None

    def refine_map(self, db_file, raw):
        """Second mapping stage (mapping/build_map.py) on the frames of this MAP. The mapping launch is stopped first
        (its map node rewrites the file), then the better map replaces the database file. Returns log fields."""
        if self.diag is None:
            return {"used": "raw", "warning": "no frames were logged during MAP"}
        self._stop_diag()
        self._stop_launch()
        src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        import rospkg
        raw_file, new_file = os.path.join(self.out, "raw_mapping.json"), os.path.join(self.out, "mapping.json")
        with open(raw_file, "w") as f:
            json.dump(raw, f)
        env = dict(os.environ, PYTHONPATH=src + ":" + os.environ.get("PYTHONPATH", ""))
        if os.path.exists(LIBCUDA):
            env["LD_PRELOAD"] = LIBCUDA
        weights = os.path.join(rospkg.RosPack().get_path("frasky_detection"), "config", "weights.pt")
        with open(os.path.join(self.out, "build_map.log"), "a") as log:
            code = subprocess.call([sys.executable, "-m", "mapping.build_map", "--diag", self.diag_dir, "--raw",
                                    raw_file, "--weights", weights, "--pictures", os.path.join(self.out, "rows"),
                                    "--out", new_file], stdout=log, stderr=subprocess.STDOUT, env=env, timeout=1800)
        refined = load_map(new_file) if code == 0 else []
        chosen = better_map(raw, refined)
        with open(db_file, "w") as f:
            json.dump(chosen, f, indent=2)
        store_pictures(os.path.join(self.out, "rows") if chosen is refined else None, db_file)
        out = {"n_raw": len(raw), "n_refined": len(refined), "used": "refined" if chosen is refined else "raw"}
        if chosen is raw:
            out["warning"] = "second mapping stage not used (exit %s, %d grapes); see build_map.log" % (code, len(refined))
        return out

    # --- motion
    def goal(self, grape_id, x, y, qz, qw):
        self.poses.set(x, y, qz, qw)
        self.last_goal = (x, y, 2 * math.atan2(qz, qw))
        time.sleep(1.0)
        return {"ok": True}

    def grape_point(self):
        """Map position of the grape the last goal was for: straight ahead of the camera (base -y), at bunch height."""
        if self.last_goal is None:
            return None
        x, y, yaw = self.last_goal
        return x, y - LANE_TO_GRAPE * math.cos(yaw), BUNCH_Z

    def _closest(self, m):
        p = m.pose.position
        self.closest = (time.time(), [p.x, p.y, p.z])

    def _nav_result(self, m):
        if m.status.status == ABORTED:
            self.aborts += 1

    def _clear_costmaps(self):
        try:
            self._wait_service(CLEAR_COSTMAPS)
            self._call(CLEAR_COSTMAPS)
            return True
        except Exception:
            return False

    def _run(self, name, timeout):
        """One routine call; in_routine stays set if Interrupted unwinds through here."""
        self.in_routine = name
        try:
            extra = {"broken": lambda: self.arm.dead} if name in ACTIONS and self.arm is not None else {}
            ok = self.routine_mod.run(name, self.watch, timeout, os.path.join(self.out, "routines.jsonl"), **extra)
        except Exception:
            self.in_routine = None
            raise
        self.in_routine = None
        return ok

    def _act(self, name, timeout):
        """An arm action; if the arm's controller died on the way (NaN torques, frasky_mission/arm.py), repair the arm
        and try once more. Returns (ok, log fields); arm_ready says whether the next grape can be tried after a failure."""
        log = {}
        for attempt in (1, 2):
            ok = self._run(name, timeout)
            if ok or self.arm is None or not self.arm.dead or self.stop_flag():
                return ok, log
            log["arm_faults"] = attempt
            if self.watch.value is True:
                self._stop_robot([ROUTINE_EXIT, CANCEL_GOAL])
            log["arm_ready"] = bool(self.arm.repair() and not self.stop_flag() and self._run("HOMING", ARM_HOME_S))
            if not log["arm_ready"] or self.stop_flag():
                return False, log
            self.frames.start(self.grape_point())
        return False, log

    def _nav(self, timeout):
        """NAV to the published goal, again after backing off if the base ended far from it."""
        tries = []
        while True:
            ok = self._run("NAV", timeout)
            if not ok or self.last_goal is None or self.stop_flag():
                break
            time.sleep(1.0)
            if not off_goal(self.robot.pose, self.last_goal) or len(tries) >= NAV_RETRIES:
                break
            tries.append(dict({"stuck_at": self.robot.get()},
                              **self.mission.leave_vines(self.robot, should_stop=self.stop_flag)))
            tries[-1]["costmaps_cleared"] = self._clear_costmaps()
            if self.stop_flag():
                break
            goal = self.last_goal  # by way of the open end of the lane, then the goal itself
            x, y, yaw = entrance(goal)
            self.poses.set(x, y, math.sin(yaw / 2), math.cos(yaw / 2))
            time.sleep(1.0)
            ok = self._run("NAV", timeout)
            tries[-1]["entrance"] = self.robot.get()
            self.poses.set(goal[0], goal[1], math.sin(goal[2] / 2), math.cos(goal[2] / 2))
            time.sleep(1.0)
            if not ok or self.stop_flag():
                break
        return ok, tries

    def _base_home(self, timeout):
        """BASE_HOME, again after freeing the base: the routine reports done even if move_base gave up on the way.
        Returns (routine ok, base really home, tries)."""
        tries = []
        while True:
            ok = self._run("BASE_HOME", timeout)
            time.sleep(1.0)
            pose = self.robot.pose
            home = pose is None or math.hypot(pose[0], pose[1]) <= HOME_NEAR
            if not ok or home or self.stop_flag() or len(tries) >= NAV_RETRIES:
                return ok, home, tries
            tries.append(dict({"stuck_at": self.robot.get()},
                              **self.mission.leave_vines(self.robot, should_stop=self.stop_flag)))
            tries[-1]["costmaps_cleared"] = self._clear_costmaps()
            if self.stop_flag():
                return ok, False, tries

    def _map(self, timeout):
        """MAP, driven again while move_base aborted goals (MAP reports done even if a lane was never driven)."""
        passes = []
        while True:
            before = self.aborts
            ok = self._run("MAP", timeout)
            passes.append(self.aborts - before)
            if not ok or not passes[-1] or len(passes) >= MAP_PASSES or self.stop_flag():
                return ok, passes
            self._clear_costmaps()
            if not self._base_home(timeout)[0] or self.stop_flag():
                return ok, passes

    def _look(self, wait_s):
        """Waits up to wait_s for the detector's pick to stay within AIM_MAX_X of the camera centre for
        AIM_HOLD_S. Returns (ok, last x seen or None)."""
        t0, since, last = time.time(), None, None
        while time.time() - t0 < wait_s:
            if self.stop_flag():
                return False, last
            c = self.closest
            fresh = c is not None and time.time() - c[0] < 1.0
            if fresh:
                last = round(c[1][0], 3)
            if fresh and abs(c[1][0]) <= AIM_MAX_X:
                since = since or time.time()
                if time.time() - since >= AIM_HOLD_S:
                    return True, last
            else:
                since = None
            time.sleep(0.1)
        return False, last

    def aim(self):
        """Before SPRAY: make sure the detector picked the bunch in front of the camera (see AIM_MAX_X).
        Re-parks AIM_NUDGES along the goal heading between looks. Returns a dict with ok."""
        looks = []
        for nudge in AIM_NUDGES:
            if nudge and self.last_goal is not None:
                x, y, yaw = self.last_goal
                self.mission.fine_align(self.robot, x + nudge * math.cos(yaw), y + nudge * math.sin(yaw), yaw,
                                        should_stop=self.stop_flag)
            ok, last = self._look(AIM_WAIT_S)
            looks.append({"nudge_m": nudge, "ok": ok, "pick_x_m": last})
            if ok or self.stop_flag():
                break
        return {"ok": looks[-1]["ok"], "looks": looks}

    def park(self):
        """Fine parking after a successful NAV: turn to the goal heading, then creep along it until
        within 1.5 cm (mission.fine_align, closed loop on the SLAM pose; stops on the stop flag).
        Returns the fields to add to the NAV record; ok False if the base is still more than
        ALIGN_MAX_ERR from the goal along the row."""
        x, y, yaw = self.last_goal
        time.sleep(1.0)  # let the SLAM pose settle after NAV
        before = self.robot.get()
        rec = self.mission.fine_align(self.robot, x, y, yaw, should_stop=self.stop_flag)
        out = {"pose_after_nav": before, "align": rec}
        after = rec.get("after") or rec.get("before")
        if rec.get("stopped"):
            out.update(ok=False, error="fine parking stopped by the stop flag")
        elif after is None or abs(after[0]) > ALIGN_MAX_ERR:
            out.update(ok=False, error="base %s m from the goal along the row after fine parking (%s)"
                       % (None if after is None else after[0], rec.get("why", "not aligned")))
        return out

    def routine(self, name, timeout):
        res = {}
        if name in ("NAV",) + ACTIONS and not self.homed:
            if not self._run("HOMING", timeout):
                res = {"ok": False, "error": "HOMING before the first grape did not finish"}
                if self.watch.value is True:
                    res.update(self._abort())
                return res
            res["homed_first"] = True
            self.homed = True
            if self.stop_flag():
                return {"ok": False, "homed_first": True, "error": FLAG_STOPPED}
        if name == "SPRAY" and self.aim_guard:
            aim = res["aim"] = self.aim()
            if not aim["ok"]:
                res.update(ok=False, aim_failed=True,
                           error=("no detector pick (%s) before SPRAY" % CLOSEST_TOPIC
                                  if aim["looks"][-1]["pick_x_m"] is None else
                                  "the detector kept aiming at a bunch %+.2f m from the camera centre, not the one "
                                  "in front of it; not spraying a neighbouring grape" % aim["looks"][-1]["pick_x_m"]))
                return res
        if name in ACTIONS:
            time.sleep(1.0)
            self.frames.start(self.grape_point())
        if name == "NAV":
            ok, tries = self._nav(timeout)
            if tries:
                res["nav_retries"] = tries
        elif name == "MAP":
            ok, passes = self._map(timeout)
            res["aborted_goals_per_pass"] = passes
        elif name == "BASE_HOME":
            ok, home, tries = self._base_home(timeout)
            if tries:
                res["nav_retries"] = tries
            if ok and not home:
                ok, res["not_home"] = False, True
                res["error"] = "the base did not get back to the base station"
        elif name in ACTIONS:
            ok, log = self._act(name, timeout)
            res.update(log)
            if not ok and "arm_faults" in log:
                res["error"] = "the arm's controller failed during %s" % name
        else:
            ok = self._run(name, timeout)
        if name == "HOMING" and ok:
            self.homed = True
        res["ok"] = ok
        if not ok and self.watch.value is True:
            res.update(self._abort())
        if name == "NAV" and ok and self.align and self.last_goal is not None:
            res.update(self.park())
        if name in ("NAV", "BASE_HOME", "HOMING"):
            res["pose_after"] = self.robot.get()  # [x, y, yaw_deg] in the map frame
        return res

    def capture(self, grape_id, action, out_dir):
        import cv2
        time.sleep(1.0)  # arm back home: this frame shows the grape with its number sign
        best, best_d, last, n = self.frames.stop()
        frames_dir = os.path.join(out_dir, "frames")
        os.makedirs(frames_dir, exist_ok=True)
        res = {"frames_seen": n, "ee_excursion_m": round(best_d, 3), "pose_at_photo": self.robot.get()}
        if best is not None:
            cv2.imwrite(os.path.join(frames_dir, "%s_closest.png" % grape_id), best)
        if last is not None:
            cv2.imwrite(os.path.join(frames_dir, "%s_last.png" % grape_id), last)
        image = os.path.join(out_dir, "%s.png" % grape_id)
        if best is not None and last is not None:
            cv2.imwrite(image, self.mission.composite(best, last, grape_id, action))
        elif last is not None:
            cv2.imwrite(image, last)
        res["ok"] = last is not None
        if res["ok"]:
            res["image"] = image
        else:
            res["error"] = "no camera frame"
        return res

    # --- map
    def store_map(self, map_path):
        """The DB node writes whatever map it is sent (the estimator sends its full map on every
        update), so re-send the DB's own current file: this writes the filtered files and a time/
        copy without changing the map. An empty file is not sent (it would wipe nothing useful)."""
        import rospkg
        from frasky_detection.msg import Grape
        from frasky_detection.srv import CropMap, CropMapRequest
        rospy = self.rospy
        name = rospy.get_param("/robot_frasky/frasky_detection/map_json_name", "test")
        db_file = os.path.join(rospkg.RosPack().get_path("frasky_detection"), "crop_map_db",
                               "%s_mapping.json" % name)
        entries = load_map(db_file)
        res = {"ok": False, "map_file": db_file, "n_entries": len(entries)}
        if not entries:
            res["error"] = "%s is empty: nothing mapped yet" % db_file
            return res
        rospy.wait_for_service(STORE_SRV, timeout=SERVICE_WAIT)
        req = CropMapRequest()
        req.name = name
        req.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        for e in entries:
            g = Grape()
            g.id = int(e["id"])
            g.conf = float(e.get("confidence", 0.0))
            for field in ("grape_pose", "robot_pose", "grasping_pose"):
                src = e.get(field, {})
                dst = getattr(g, field).pose
                for k in ("x", "y", "z"):
                    setattr(dst.position, k, float(src.get("position", {}).get(k, 0.0)))
                for k in ("x", "y", "z", "w"):
                    setattr(dst.orientation, k, float(src.get("orientation", {}).get(k, 0.0)))
            req.map.append(g)
        resp = rospy.ServiceProxy(STORE_SRV, CropMap)(req)  # the DB writes files and answers in < 1 s
        after = load_map(db_file)
        res.update({"result": bool(resp.result), "n_after": len(after)})
        res["ok"] = len(after) >= len(entries)
        if res["ok"]:
            res["refine"] = self.refine_map(db_file, once(after))
        return res

    def stop(self, exit_routine):
        busy = self.watch.value
        flag_err = None
        try:
            self.set_stop_flag(True)  # first: other executors halt before their next step
        except Exception as e:
            flag_err = "%s: %s" % (type(e).__name__, e)
        res = self._stop_robot(stop_calls(exit_routine, busy))
        if flag_err:
            res.setdefault("errors", {})[STOP_PARAM] = flag_err
            res["ok"] = False
        res["busy"] = busy
        return res

    def close(self):
        # the teardown is bounded (launch stop <= 40 s, then SIGKILL): a late signal must not cut it short
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        self._stop_diag()
        info = self._stop_launch()
        if info:
            print("stopped perception: %s" % info, flush=True)
        try:
            self.rospy.signal_shutdown("vinepilot.execute finished")  # init_node(disable_signals=True)
        except Exception:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vinepilot.execute", description="Run a compiled plan in the simulator.")
    ap.add_argument("plan", help="planner --json output, {\"steps\": [...]} or a step list")
    ap.add_argument("--map", required=True, help="mapping JSON for resolve_and_run steps")
    ap.add_argument("--out", required=True, help="folder for execution.jsonl and the photos")
    ap.add_argument("--timeout", type=float, default=900, help="wall seconds per routine")
    ap.add_argument("--dry-run", action="store_true", help="print the calls, touch no robot")
    ap.add_argument("--yes", action="store_true", help="run a plan whose status is \"confirm\"")
    ap.add_argument("--no-align", action="store_true",
                    help="skip fine parking after NAV (the organizers' NAV alone stops up to 0.20 m off)")
    ap.add_argument("--no-aim-guard", action="store_true",
                    help="spray without checking that the detector picked the bunch in front of the camera")
    ap.add_argument("--clear-stop", action="store_true",
                    help="clear the stop flag %s first (otherwise a set flag refuses the run)" % STOP_PARAM)
    a = ap.parse_args(argv)
    try:
        steps = load_steps(a.plan, yes=a.yes)
        errors = check_steps(steps)
        if errors:
            raise ValueError("refusing the plan: " + "; ".join(errors))
    except ValueError as e:
        print("vinepilot.execute: %s" % e, file=sys.stderr)
        raise SystemExit(EXIT_REFUSED)
    t0 = time.time()
    try:
        recs = run_steps(steps, a.map, a.out, a.timeout, dry_run=a.dry_run, verbose=True,
                         clear_stop=a.clear_stop, align=not a.no_align,
                         aim_guard=not a.no_aim_guard)
    except StopFlagSet as e:
        print("vinepilot.execute: %s" % e, file=sys.stderr)
        raise SystemExit(EXIT_REFUSED)
    failed = [r for r in recs if r.get("fatal")]
    stopped = next((r for r in recs if r.get("stopped")), None)
    nav_failed = sum(len(r.get("failed_ids", [])) for r in recs if r["op"] == "resolve_and_run")
    nav_failed += sum(1 for r in recs if r.get("name") == "NAV" and not r["ok"] and "parent" not in r
                      and not r.get("fatal"))
    done, total = grape_counts(recs, steps)
    word = "STOPPED (%s)" % stopped["error"] if stopped else ("FAILED" if failed else "done")
    grapes = ", %d of %d grapes done" % (done, total) if total else ""
    print("%s: %d step records%s, %d grape(s) skipped after NAV failures, %.1f s wall, log %s"
          % (word, len(recs), grapes, nav_failed, time.time() - t0, os.path.join(a.out, LOG_NAME)))
    raise SystemExit(EXIT_STOPPED if stopped else (EXIT_FAILED if failed else 0))


if __name__ == "__main__":
    main()
