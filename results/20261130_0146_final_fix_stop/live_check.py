"""Live check of the stop flag / signal handler. Usage: python3 live_check.py J PHASE  (PHASE: a, b, c, d)
a: CLI executor runs 'photograph grape 12'; page POST /stop during NAV; check it stops before APPROACH.
b: new CLI run without --clear-stop must be refused.
c: CLI run with --clear-stop; SIGINT to `srun -X` during NAV (= one Ctrl-C); check halt + flag set.
d: 'go home' plan with --clear-stop runs to the end."""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

J = sys.argv[1]
PHASE = sys.argv[2]
EXP = os.environ.get("EXP", "/leonardo_work/AIBST_AGROROBT/ndevrani/experiments")
O = "%s/live_%s" % (EXP, J)
TOKEN = open(O + "/token").read().strip()
NODE, PORT = open(O + "/endpoint").read().split()[:2]
URL = "http://%s:%s" % (NODE.split(".")[0], PORT)
MAP = "/out/crop_map_db/test_mapping.json"
LOG = open("%s/live_check_%s.log" % (O, PHASE), "a")


def say(*a):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), " ".join(str(x) for x in a))
    print(line, flush=True)
    LOG.write(line + "\n")
    LOG.flush()


def inctr(cmd, timeout=300):
    p = subprocess.run(["srun", "--jobid=" + J, "--overlap", O + "/inctr.sh", cmd], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True, timeout=timeout)
    return "\n".join(l for l in p.stdout.splitlines() if "WARNING" not in l)


def status():
    with urllib.request.urlopen(URL + "/status.json", timeout=5) as r:
        return json.loads(r.read())


def post(path):
    base, _, q = path.partition("&")
    req = urllib.request.Request("%s/%s?t=%s%s" % (URL, base, TOKEN, "&" + q if q else ""), data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def records(out):
    try:
        with open(O + "/" + out + "/execution.jsonl") as f:
            return [json.loads(l) for l in f]
    except OSError:
        return []


def odom(n=3, gap=5):
    return inctr("for k in $(seq %d); do rostopic echo -n1 /ground_truth/odom/pose/pose/position | "
                 "tr '\\n' ' '; echo; sleep %d; done; echo routine_status $(rostopic echo -n1 "
                 "/robot_frasky/routine_status/data | head -1); echo flag $(rosparam get /vinepilot/stop)"
                 % (n, gap), timeout=120)


def start_exec(plan, out, extra="", use_exec=False):
    if use_exec:  # python replaces the wrapper shell, so the signal srun forwards reaches it
        cmd = "exec python3 -u -m vinepilot.execute /out/%s --map %s --out /out/%s %s" % (plan, MAP, out, extra)
    else:
        cmd = ("python3 -u -m vinepilot.execute /out/%s --map %s --out /out/%s %s; echo EXIT=$?"
               % (plan, MAP, out, extra))
    logf = open("%s/%s.log" % (O, out), "w")
    say("start executor:", cmd)
    return subprocess.Popen(["srun", "-X", "--jobid=" + J, "--overlap", O + "/inctr.sh", cmd],
                            stdout=logf, stderr=subprocess.STDOUT), "%s/%s.log" % (O, out)


def wait_nav(out, proc, limit=240):
    """Until the goal record is written (NAV called next) and routine_status is true."""
    t0 = time.time()
    while time.time() - t0 < limit:
        recs = records(out)
        if any(r.get("op") == "goal" for r in recs):
            st = status()
            if st["routine_running"]:
                say("NAV running:", json.dumps({k: st[k] for k in ("sim_time", "routine_running", "robot_state")}))
                return True
        if proc.poll() is not None:
            say("executor exited early", proc.returncode)
            return False
        time.sleep(0.5)
    say("NAV did not start in time")
    return False


def finish(proc, logpath, limit=240):
    try:
        proc.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        say("executor still running after %d s" % limit)
    say("srun exit code:", proc.returncode)
    say("executor log tail:\n" + "".join(l for l in open(logpath).readlines()[-14:] if "chdir" not in l))


def plan(text, name):
    out = inctr("python3 -m vinepilot %r --map %s --url $(cat /out/planner_url) --json > /out/%s; "
                "python3 -c 'import json; d=json.load(open(\"/out/%s\")); print(d[\"status\"], d[\"message\"], "
                "d[\"plan\"] and d[\"plan\"][\"summary\"], len(d[\"plan\"][\"steps\"]) if d[\"plan\"] else 0, "
                "d[\"latency_s\"])'" % (text, MAP, name, name))
    say("plan %r ->" % text, out)


if PHASE == "a":
    plan("photograph grape 12", "plan_photo12.json")
    proc, logpath = start_exec("plan_photo12.json", "cli_a")
    if wait_nav("cli_a", proc):
        time.sleep(3)
        t = time.time()
        code, body = post("stop")
        say("POST /stop ->", code, body, "(%.1f s)" % (time.time() - t))
    finish(proc, logpath)
    for r in records("cli_a"):
        say("record:", json.dumps(r))
    say("routines.jsonl:", open(O + "/cli_a/routines.jsonl").read() if os.path.exists(O + "/cli_a/routines.jsonl") else "-")
    say("after stop:\n" + odom())
    say("status:", json.dumps(status()))
elif PHASE == "b":
    proc, logpath = start_exec("plan_photo12.json", "cli_b")
    finish(proc, logpath, 120)
    say("records:", records("cli_b"))
elif PHASE in ("c", "c2", "c3"):
    out = "cli_" + PHASE
    pf = "plan_photo12.json"
    if PHASE == "c3":
        pf = "plan_photo398.json"
        plan("photograph grape 398", pf)
    proc, logpath = start_exec(pf, out, "--clear-stop", use_exec=PHASE != "c")
    if wait_nav(out, proc):
        time.sleep(3)
        if PHASE != "c3":
            say("before SIGINT:\n" + odom(2, 2))
        say("SIGINT to srun pid", proc.pid)
        proc.send_signal(signal.SIGINT)
    finish(proc, logpath)
    for r in records(out):
        say("record:", json.dumps(r))
    say("after SIGINT:\n" + odom())
    say("status:", json.dumps(status()))
elif PHASE == "d":
    plan("go back to base", "plan_home.json")
    proc, logpath = start_exec("plan_home.json", "cli_d", "--clear-stop")
    finish(proc, logpath, 400)
    for r in records("cli_d"):
        say("record:", json.dumps(r))
    say("status:", json.dumps(status()))
elif PHASE == "e":
    # page run: Run clears the flag (set by phase c / d?), /routine is 409 while it runs, then page Stop
    say("flag before:", inctr("rosparam get /vinepilot/stop"))
    req = urllib.request.Request("%s/plan?t=%s" % (URL, TOKEN), data=b"photograph grape 12", method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        p = json.loads(r.read())
    say("page plan:", p["status"], p["message"], p["plan"]["summary"], "id", p["plan_id"])
    say("execute ->", *post("execute&id=%d" % p["plan_id"]))
    t0 = time.time()
    while time.time() - t0 < 120 and not status()["routine_running"]:
        time.sleep(0.5)
    say("routine during run ->", *post("routine&name=MAP"))
    say("status:", json.dumps(status()["execution"]))
    say("POST /stop ->", *post("stop"))
    say("status after stop:", json.dumps(status()["execution"]))
    say("flag after:", inctr("rosparam get /vinepilot/stop"))
