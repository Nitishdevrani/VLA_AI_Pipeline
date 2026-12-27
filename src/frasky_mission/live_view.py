#!/usr/bin/env python3
"""Live view of the headless simulator in a web browser.

Runs inside the simulator container (system python3 + ROS env) next to the simulator and serves
    /                 page with the camera streams, robot status and routine buttons
    /stream/<i>.mjpg  MJPEG stream of image topic i
    /snap/<i>.jpg     latest frame of image topic i
    /topdown.jpg      live top-down map: navigation map, robot, trail, planned path, goal, mapped grapes
                      (topdown.py; grapes from --beam-map)
    /status.json      sim time, routine_status, robot_state, frame rates, and "activity": what the robot
                      is doing now and the latest events of the newest executor run under --runs-root
                      (current.json + execution.jsonl, so runs started from the command line show too)
    /routine?name=X&t=TOKEN   POST: call /robot_frasky/Routine with X (MAP, HOMING, BASE_HOME, ...);
                      409 while a plan run is running or stopping
    /plan?t=TOKEN     POST: body = instruction text; returns the checked plan (vinepilot planner), keeps it pending
    /speech?t=TOKEN   POST: body = WAV recording (16-bit PCM); transcribed on our own GPU node, then planned like /plan
    /execute?t=TOKEN&id=N  POST: run pending plan N (python3 -m vinepilot.execute as a subprocess), one at
                      a time; &confirm=1 for plans whose status is "confirm". 409 if not runnable/not current.
    /stop?t=TOKEN     POST: set the stop flag (rosparam /vinepilot/stop, so CLI executors halt too), kill the
                      running plan's executor and cancel the robot's goal/routine. Run clears the flag.

Viewing is open; starting a routine needs --token (open the page as /?t=TOKEN), since
compute nodes are shared with other users.

    python3 live_view.py --port 8080 \
        /robot_frasky/camera/color/image_raw /robot_frasky/detection_img

Subscriptions stay open the whole time: the openni camera plugin pauses the sensor
when nobody listens (see camera_check.py).
"""
import argparse
import glob
import html
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np
import rospy
from sensor_msgs.msg import Image
from std_msgs.msg import Bool, Int64

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SRC)  # vinepilot lives next to frasky_mission
from vinepilot.execute import STOP_PARAM  # noqa: E402
from frasky_mission.mission import RobotPose  # noqa: E402
from vinepilot.planbox import MAX_AUDIO, MAX_TEXT, PlanBox  # noqa: E402

BEAM_TOPIC = "/robot_frasky/camera/color/image_raw"  # gets the nozzle-aim overlay (nozzle_beam.py)
ROUTINES = ["HOMING", "MAP", "BASE_HOME", "SPRAY", "APPROACH", "GRASP"]


SIGNS = {}  # map id -> simulator sign number (from --signs; ground truth, shown to people only)


def load_signs(path):
    """sign_table.csv from src/eval/sign_map.py -> {map id: sign}; {} if missing."""
    import csv
    out = {}
    try:
        with open(path) as f:
            for r in csv.DictReader(f):
                if r.get("sign", "").isdigit() and r.get("map_id", "").isdigit():
                    out[int(r["map_id"])] = int(r["sign"])
    except OSError:
        pass
    return out


def _grape(g):
    if g is None:
        return "?"
    return "sign %s (map %s)" % (SIGNS[g], g) if g in SIGNS else "map grape %s" % g


NOW_TEXT = {"goal": "Driving to {g}", "NAV": "Driving to {g} (then fine parking)", "SPRAY": "Spraying {g} (aim check first)",
            "APPROACH": "Photographing {g}", "GRASP": "Grasping {g}", "capture": "Saving the photo of {g}",
            "BASE_HOME": "Driving back home", "HOMING": "Homing the arm", "MAP": "Mapping the vineyard",
            "perception": "Starting perception", "store_map": "Saving the map", "stop": "Stopping"}


def describe(r, grape):
    """One executor record -> (level, text) for the event feed, or None to leave it out."""
    op, name, ok = r.get("op"), r.get("name"), r.get("ok", True)
    g = _grape(grape)
    if r.get("stopped"):
        return "alert", "Stopped: %s" % r.get("error", "")
    if op == "routine" and name == "NAV":
        if not ok:
            return "alert", "Could not park at %s: %s" % (g, r.get("error", "NAV failed"))
        after = (r.get("align") or {}).get("after")
        return "ok", "Parked at %s%s" % (g, " (%.1f cm off along the row)" % (abs(after[0]) * 100) if after else "")
    if op == "routine" and name in ("SPRAY", "APPROACH", "GRASP"):
        verb = {"SPRAY": "Sprayed", "APPROACH": "Photographed", "GRASP": "Grasped"}[name]
        if r.get("aim_failed"):
            return "alert", "Skipped %s: %s" % (g, r.get("error", "aim check failed"))
        if not ok:
            return "alert", "%s failed at %s: %s" % (name, g, r.get("error", ""))
        looks = (r.get("aim") or {}).get("looks") or []
        pick = looks[-1].get("pick_x_m") if looks else None
        return "ok", "%s %s%s" % (verb, g, " (detector pick %+.1f cm from centre)" % (pick * 100)
                                  if pick is not None else "")
    if op == "routine" and name == "BASE_HOME":
        return ("ok", "Back home") if ok else ("alert", "Could not drive home")
    if op == "resolve_and_run" and r.get("note"):
        return "warn", r["note"]
    if op == "perception" and not ok:
        return "alert", "Perception failed: %s" % r.get("error", "")
    if op == "capture" and not ok:
        return "warn", "No photo for %s" % g
    return None


def activity(root, n=12):
    """The newest executor run under root: what the robot is doing now and its last n events."""
    logs = glob.glob(os.path.join(root, "*", "execution.jsonl")) + glob.glob(os.path.join(root, "*", "*", "execution.jsonl"))
    if not logs:
        return None
    # newest run that moved the robot (a page Stop or shutdown leaves runs with only a stop record)
    log = None
    for cand in sorted(logs, key=os.path.getmtime, reverse=True):
        try:
            with open(cand) as f:
                body = f.read()
        except OSError:
            continue
        if '"op": "goal"' in body or '"op": "routine"' in body or '"op": "resolve_and_run"' in body:
            log = cand
            break
    if log is None:
        return None
    run = os.path.dirname(log)
    events, grape, last = [], None, None
    try:
        with open(log) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("op") == "goal":
                    grape = r.get("grape_id")
                last = r
                d = describe(r, grape)
                if d:
                    events.append({"level": d[0], "text": d[1], "t": r.get("t_start")})
    except OSError:
        return None
    # the last n events, plus every earlier alert so a skip or failure never scrolls away
    recent = events[-n:]
    older_alerts = [e for e in events[:-n] if e["level"] == "alert"]
    out = {"run": run, "events": older_alerts + recent, "n_events": len(events)}
    try:
        with open(os.path.join(run, "current.json")) as f:
            cur = json.load(f)
    except (OSError, ValueError):
        cur = None
    if cur:
        out["grape_id"], out["running"] = cur.get("grape_id"), cur.get("state") == "running"
    if cur and cur.get("state") == "running":
        key = cur.get("name") if cur.get("op") == "routine" else cur.get("op")
        out["now"] = NOW_TEXT.get(key, key or "?").format(g=_grape(cur.get("grape_id")))
        if cur.get("of"):
            out["now"] += "  -  step %d of %d%s" % (cur["i"] + 1, cur["of"], " (in a grape loop)" if cur.get("parent") is not None else "")
        out["now_since_s"] = round(time.time() - cur["t"], 0)
    elif cur:
        out["now"] = "Idle (last run %s)" % cur.get("state")
    elif last is not None:
        out["now"] = "Running (an older executor without current.json; last finished step: %s)" % (
            last.get("name") or last.get("op"))
    return out


def to_bgr(m):
    a = np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, -1)
    if m.encoding.lower().startswith("rgb"):
        a = a[..., ::-1]
    if a.shape[2] == 4:
        a = a[..., :3]
    return a


class Feed:
    """Latest JPEG of one image topic, encoded at most `fps` times per second."""

    def __init__(self, topic, fps, quality, width, overlay=None):
        self.topic, self.period, self.quality, self.width = topic, 1.0 / fps, quality, width
        self.overlay = overlay  # callable(bgr image) drawing on it in place, e.g. the nozzle beam
        self.jpeg, self.stamp, self.seq = None, 0.0, 0
        self.cond = threading.Condition()
        self.arrivals = []
        rospy.Subscriber(topic, Image, self._cb, queue_size=1, buff_size=2 ** 24)

    def _cb(self, m):
        now = time.time()
        self.arrivals = [t for t in self.arrivals if now - t < 5.0] + [now]
        if now - self.stamp < self.period:
            return
        try:
            img = to_bgr(m)
            if self.overlay is not None:
                img = np.ascontiguousarray(img)
                try:
                    self.overlay(img)
                except Exception as e:
                    rospy.logwarn_throttle(30, "overlay failed on %s: %s" % (self.topic, e))
            if self.width and img.shape[1] > self.width:
                h = int(img.shape[0] * self.width / img.shape[1])
                img = cv2.resize(img, (self.width, h), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        except Exception as e:
            rospy.logwarn_throttle(10, "encode failed on %s: %s" % (self.topic, e))
            return
        if ok:
            with self.cond:
                self.jpeg, self.stamp, self.seq = buf.tobytes(), now, self.seq + 1
                self.cond.notify_all()

    def rate(self):
        a = self.arrivals
        return round((len(a) - 1) / (a[-1] - a[0]), 1) if len(a) > 1 and a[-1] > a[0] else 0.0


class State:
    def __init__(self, topics, a):
        beam = None
        if a.beam_map and os.path.exists(a.beam_map):
            from nozzle_beam import NozzleBeam
            beam = NozzleBeam(a.beam_map)
        self.feeds = [Feed(t, a.fps, a.quality, a.width, beam.draw if beam and t == BEAM_TOPIC else None)
                      for t in topics]
        from topdown import TopDown
        SIGNS.update(load_signs(a.signs))
        self.topdown = TopDown(a.beam_map if a.beam_map and os.path.exists(a.beam_map) else "",
                               width=a.map_width, signs=SIGNS)
        self.runs_root = a.runs_root
        self.routine_status = None
        self.robot_state = None
        self.last_call = ""
        self.box = None
        rospy.Subscriber("/robot_frasky/routine_status", Bool, self._rs, queue_size=10)
        rospy.Subscriber("/auto2ark/robot_state", Int64, self._st, queue_size=10)

    def _rs(self, m):
        self.routine_status = m.data

    def _st(self, m):
        self.robot_state = m.data

    def status(self):
        out = {
            "sim_time": round(rospy.get_time(), 1),
            "routine_running": self.routine_status,
            "robot_state": self.robot_state,
            "last_call": self.last_call,
            "feeds": [{"topic": f.topic, "hz": f.rate(), "age_s": round(time.time() - f.stamp, 1)
                       if f.stamp else None} for f in self.feeds],
        }
        out["execution"] = self.box.status() if self.box else None
        try:
            out["activity"] = activity(self.runs_root)
        except Exception as e:  # the page must keep working whatever is on disk
            out["activity"] = {"now": "activity unavailable: %s" % e, "events": []}
        act = out["activity"] or {}
        self.topdown.target = act.get("grape_id") if act.get("running") else None
        return out

    def plan_active(self):
        """True while the page's plan run is running or being stopped (routine buttons would race it)."""
        b = self.box
        return bool(b and (b.stopping or (b.run and b.run["state"] in ("running", "stopping"))))

    def call_routine(self, name):
        from jntlb_fwk_msgs.srv import SetName
        rospy.wait_for_service("/robot_frasky/Routine", timeout=5)
        rospy.ServiceProxy("/robot_frasky/Routine", SetName)(name)
        self.last_call = "%s at sim %.1f s" % (name, rospy.get_time())


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Frasky live view</title>
<style>
 :root { --bg:#111418; --fg:#e8eaed; --muted:#9aa0a6; --card:#1b1f24; --accent:#7cc36e; }
 /* everything fits one window: the bars take their height, main gets the rest, images shrink to fit */
 * { box-sizing:border-box; }
 body { margin:0; height:100vh; display:flex; flex-direction:column; overflow:hidden;
        background:var(--bg); color:var(--fg); font:13px/1.35 system-ui, sans-serif; }
 header { padding:6px 12px; display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center;
          border-bottom:1px solid #2a2f36; }
 h1 { font-size:16px; margin:0; }
 .stat { color:var(--muted); } .stat b { color:var(--fg); font-weight:600; }
 main { flex:1; min-height:0; display:grid; grid-template-columns:1fr 1fr; grid-auto-rows:minmax(0, 1fr);
        gap:8px; padding:8px 12px; }
 main > figure:first-child { grid-row:1 / span %NFEEDS%; }
 figure { margin:0; min-width:0; min-height:0; background:var(--card); border-radius:8px; overflow:hidden;
          display:flex; flex-direction:column; }
 figure img { flex:1; min-height:0; width:100%; height:100%; object-fit:contain; display:block; background:#000; }
 figcaption { flex:none; padding:3px 10px; color:var(--muted); font-size:12px; display:flex; justify-content:space-between; }
 button.stop { background:#8b2a2a; border-color:#c0504d; font-weight:600; }
 .btns { display:flex; gap:6px; flex-wrap:wrap; }
 button { background:#252b33; color:var(--fg); border:1px solid #3a414b; border-radius:6px;
          padding:5px 10px; cursor:pointer; font:inherit; }
 button:hover { border-color:var(--accent); }
 #box { padding:6px 12px; border-bottom:1px solid #2a2f36; }
 #box form { display:flex; gap:8px; }
 #box input { flex:1; background:var(--card); color:var(--fg); border:1px solid #3a414b; border-radius:6px;
              padding:6px 10px; font:inherit; }
 #box button:disabled { opacity:.45; cursor:default; }
 #plan { margin-top:6px; background:var(--card); border-radius:8px; padding:6px 12px; max-height:18vh; overflow:auto; }
 #plan:empty { display:none; }
 #plan .st { font-weight:600; } .st.ok { color:var(--accent); } .st.confirm { color:#e6b450; }
 .st.clarify, .st.refuse, .st.error { color:#e5736a; }
 #plan ol { margin:6px 0 0; padding-left:22px; color:var(--muted); font:12px/1.5 ui-monospace, monospace; }
 #exe:empty { display:none; }
 #exe { margin-top:4px; color:var(--muted); } #exe b { color:var(--fg); }
 #tdwrap { flex:1; min-height:0; position:relative; overflow:hidden; background:#fafafa; cursor:grab; touch-action:none; }
 #tdwrap.drag { cursor:grabbing; }
 #td { transform-origin:0 0; background:none; user-select:none; -webkit-user-drag:none; }
 .zb { position:absolute; right:8px; top:8px; display:flex; gap:4px; z-index:2; }
 .zb button { background:#fff; color:#222; border-color:#999; padding:2px 10px; font-weight:600; }
 #alert { display:none; background:#8b2a2a; color:#fff; padding:10px 16px; font-weight:600; cursor:pointer; }
 #act { padding:4px 12px; border-bottom:1px solid #2a2f36; display:grid; gap:2px; }
 #run:empty { display:none; }
 #now { font-size:14px; } #now b { color:var(--accent); }
 #ev { list-style:none; margin:0; padding:0; font-size:12px; color:var(--muted); max-height:4.2em; overflow:auto; }
 #ev li.ok::before { content:"\2713  "; color:var(--accent); }
 #ev li.warn::before { content:"!  "; color:#e6b450; }
 #ev li.alert { color:#e5736a; } #ev li.alert::before { content:"\26A0  "; }
</style></head><body>
<header><h1>Frasky simulator &middot; live</h1>
 <span class="stat">sim time <b id="t">-</b> s</span>
 <span class="stat">routine <b id="r">-</b></span>
 <span class="stat">base state <b id="s">-</b></span>
 <span class="stat" id="lc"></span>
 <span class="btns">%BUTTONS%</span></header>
<div id="alert" title="click to dismiss"></div>
<section id="act"><div id="now"><b>Now:</b> <span id="nowt">-</span></div><ul id="ev"></ul>
 <div class="stat" id="run"></div></section>
<section id="box">
 <form id="pf"><input id="txt" maxlength="%MAXTEXT%" autocomplete="off"
   placeholder="Type an instruction, e.g. spray grape 12"><button id="pb">Plan</button>
  <button id="mic" type="button" title="Click, speak, click again">&#127908; Speak</button>
  <button id="rb" type="button" disabled>Run</button>
  <button id="sb" class="stop" type="button">Stop</button></form>
 <div id="plan"></div><div id="exe"></div>
</section>
<main><figure><div id="tdwrap"><div class="zb"><button onclick="zoomBy(1.5)">+</button>
 <button onclick="zoomBy(1/1.5)">&minus;</button><button onclick="zoomReset()">reset</button></div>
 <img id="td" src="topdown.jpg" alt="top-down map" draggable="false"></div>
 <figcaption><span title="Drag to move, double-click to reset. Each grape: sign number above (green), our map id below (grey).">Map, north up. Scroll to zoom. Red = current target.</span><span></span></figcaption>
 </figure>%FEEDS%</main>
<script>
async function poll() {
  try {
    const s = await (await fetch('status.json')).json();
    document.getElementById('t').textContent = s.sim_time;
    document.getElementById('r').textContent = s.routine_running === null ? '-' : (s.routine_running ? 'running' : 'idle');
    document.getElementById('s').textContent = s.robot_state === null ? '-' : s.robot_state;
    document.getElementById('lc').textContent = s.last_call ? 'last call: ' + s.last_call : '';
    showExec(s.execution);
    showActivity(s.activity);
    refreshMap();
    s.feeds.forEach((f, i) => { document.getElementById('hz' + i).textContent =
        f.age_s === null ? 'no frames yet' : f.hz + ' Hz, ' + f.age_s + ' s old'; });
  } catch (e) {}
  setTimeout(poll, 1000);
}
async function routine(n) {
  if (!confirm('Start routine ' + n + '?')) return;
  const t = new URLSearchParams(location.search).get('t') || '';
  const r = await fetch('routine?name=' + n + '&t=' + encodeURIComponent(t), {method: 'POST'});
  alert(await r.text());
}
let pending = null;
let seenAlerts = null;
// --- zoomable top-down map: CSS transform on the image, kept across refreshes
const Z = {s: 1, x: 0, y: 0};
function applyZ() {
  const w = document.getElementById('tdwrap'), im = document.getElementById('td');
  const W = w.clientWidth, H = w.clientHeight;
  Z.s = Math.max(1, Math.min(Z.s, 12));
  Z.x = Math.min(0, Math.max(Z.x, W - W * Z.s));
  Z.y = Math.min(0, Math.max(Z.y, H - H * Z.s));
  im.style.transform = 'translate(' + Z.x + 'px,' + Z.y + 'px) scale(' + Z.s + ')';
}
function zoomAt(f, cx, cy) { Z.x = cx - (cx - Z.x) * f; Z.y = cy - (cy - Z.y) * f; Z.s *= f; applyZ(); }
function zoomBy(f) { const w = document.getElementById('tdwrap'); zoomAt(f, w.clientWidth / 2, w.clientHeight / 2); }
function zoomReset() { Z.s = 1; Z.x = 0; Z.y = 0; applyZ(); }
(function () {
  const w = document.getElementById('tdwrap');
  w.addEventListener('wheel', e => { e.preventDefault(); const r = w.getBoundingClientRect();
    zoomAt(e.deltaY < 0 ? 1.25 : 0.8, e.clientX - r.left, e.clientY - r.top); }, {passive: false});
  let d = null;
  w.addEventListener('pointerdown', e => { if (e.target.tagName === 'BUTTON') return;
    d = {x: e.clientX, y: e.clientY, zx: Z.x, zy: Z.y}; w.classList.add('drag'); w.setPointerCapture(e.pointerId); });
  w.addEventListener('pointermove', e => { if (!d) return; Z.x = d.zx + e.clientX - d.x; Z.y = d.zy + e.clientY - d.y; applyZ(); });
  const end = () => { d = null; w.classList.remove('drag'); };
  w.addEventListener('pointerup', end); w.addEventListener('pointercancel', end);
  w.addEventListener('dblclick', zoomReset);
})();
// refresh without flicker: load the next frame off-screen, then swap
let mapBusy = false;
function refreshMap() {
  if (mapBusy) return;
  mapBusy = true;
  const n = new Image();
  n.onload = () => { document.getElementById('td').src = n.src; mapBusy = false; };
  n.onerror = () => { mapBusy = false; };
  n.src = 'topdown.jpg?' + Date.now();
}
function showActivity(a) {
  if (!a) { document.getElementById('nowt').textContent = 'no executor run yet'; return; }
  document.getElementById('nowt').textContent = (a.now || '-') +
      (a.now_since_s !== undefined ? ' (' + a.now_since_s + ' s)' : '');
  document.getElementById('run').textContent = a.run ? 'run: ' + a.run : '';
  const ul = document.getElementById('ev');
  ul.replaceChildren();
  a.events.slice().reverse().forEach(e => ul.append(el('li', e.level, e.text)));
  const alerts = a.events.filter(e => e.level === 'alert');
  const key = a.run + ':' + a.n_events;
  if (seenAlerts !== null && alerts.length && seenAlerts !== key) {
    const last = alerts[alerts.length - 1];
    if (!document.getElementById('alert').dataset.shown || document.getElementById('alert').dataset.shown !== last.text + last.t) {
      const b = document.getElementById('alert');
      b.textContent = '\u26A0 ' + last.text;
      b.dataset.shown = last.text + last.t;
      b.style.display = 'block';
      if (window.Notification && Notification.permission === 'granted') new Notification('Frasky', {body: last.text});
    }
  }
  seenAlerts = key;
}
document.getElementById('alert').addEventListener('click', e => { e.target.style.display = 'none'; });
if (window.Notification && Notification.permission === 'default') Notification.requestPermission();
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
// Server errors such as a missing token come back as plain text, not JSON: show that text.
async function readReply(r) {
  const body = await r.text();
  try { return JSON.parse(body); } catch (e) { return {status: 'error', message: body, error: body}; }
}
function tok() { return encodeURIComponent(new URLSearchParams(location.search).get('t') || ''); }
function showPlan(p) {
  pending = p;
  const box = document.getElementById('plan');
  box.replaceChildren();
  const runnable = p.status === 'ok' || p.status === 'confirm';
  const h = el('div');
  h.append(el('span', 'st ' + p.status, p.status), el('span', '', ' ' + (p.message ? '- ' + p.message : '')));
  box.append(h);
  if (p.plan) {
    box.append(el('div', '', p.plan.summary));
    const ol = el('ol');
    p.plan.steps.forEach(s => ol.append(el('li', '', JSON.stringify(s))));
    box.append(ol);
  }
  if (p.latency_s !== undefined) box.append(el('div', 'stat', 'planned in ' + p.latency_s.toFixed(2) + ' s'));
  const rb = document.getElementById('rb');
  rb.disabled = !(runnable && p.plan);
  rb.textContent = p.status === 'confirm' ? 'Confirm and run' : 'Run';
}
function showExec(x) {
  const e = document.getElementById('exe');
  if (!x) { e.textContent = ''; return; }
  e.replaceChildren();
  let t;
  if (x.state === 'running') t = 'running "' + x.instruction + '": step ' + x.step + ' of ' + x.of + ', ' + x.op +
      (x.detail ? ' (' + x.detail + ')' : '');
  else if (x.state === 'stopping') t = 'stopping "' + x.instruction + '"...';
  else if (x.state === 'stopped') t = 'STOPPED "' + x.instruction + '" at step ' + x.step + ' of ' + x.of +
      (x.stopped_by ? ' (' + x.stopped_by + ')' : '');
  else if (x.state === 'done') t = 'finished "' + x.instruction + '": ' + (x.grapes_total ?
      x.grapes_done + ' of ' + x.grapes_total + ' grapes done' +
      (x.grapes_done < x.grapes_total ? ' (see ' + x.run_dir + '/execution.jsonl)' : '') : x.of + ' steps');
  else t = 'FAILED "' + x.instruction + '"' + (x.failed_step ? ' at ' + x.failed_step : '') +
      ' (exit ' + x.exit_code + '), log in ' + x.run_dir;
  e.append(el('b', '', 'execution: '), document.createTextNode(t));
}
document.getElementById('pf').addEventListener('submit', async ev => {
  ev.preventDefault();
  const txt = document.getElementById('txt').value.trim();
  if (!txt) return;
  document.getElementById('pb').disabled = true;
  document.getElementById('plan').replaceChildren(el('div', 'stat', 'planning...'));
  try {
    const r = await fetch('plan?t=' + tok(), {method: 'POST', body: txt});
    const p = await readReply(r);
    if (r.ok) showPlan(p); else showPlan({status: 'error', message: p.message || ('HTTP ' + r.status)});
  } catch (e) { showPlan({status: 'error', message: String(e)}); }
  document.getElementById('pb').disabled = false;
});
// speech: record the microphone, send it as 16 kHz WAV when clicked again; the heard text lands in the input box
let rec = null;
function wav16k(chunks, rate) {
  const n = chunks.reduce((s, c) => s + c.length, 0), x = new Float32Array(n);
  let o = 0; for (const c of chunks) { x.set(c, o); o += c.length; }
  const m = Math.floor(n * 16000 / rate), v = new DataView(new ArrayBuffer(44 + 2 * m));
  const str = (p, s) => { for (let i = 0; i < s.length; i++) v.setUint8(p + i, s.charCodeAt(i)); };
  str(0, 'RIFF'); v.setUint32(4, 36 + 2 * m, true); str(8, 'WAVEfmt '); v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true); v.setUint32(28, 32000, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, 'data'); v.setUint32(40, 2 * m, true);
  for (let i = 0; i < m; i++) {
    const a = Math.floor(i * rate / 16000), b = Math.max(a + 1, Math.floor((i + 1) * rate / 16000));
    let s = 0; for (let j = a; j < b && j < n; j++) s += x[j];
    v.setInt16(44 + 2 * i, Math.max(-1, Math.min(1, s / (b - a))) * 32767, true);
  }
  return v.buffer;
}
document.getElementById('mic').addEventListener('click', async () => {
  const mic = document.getElementById('mic'), note = t => document.getElementById('plan').replaceChildren(el('div', 'stat', t));
  if (rec) {
    const r = rec; rec = null;
    r.node.disconnect(); r.stream.getTracks().forEach(t => t.stop());
    const body = wav16k(r.chunks, r.ctx.sampleRate); r.ctx.close();
    mic.innerHTML = '&#127908; Speak'; mic.disabled = true; note('listening back...');
    try {
      const res = await fetch('speech?t=' + tok(), {method: 'POST', body}), p = await readReply(res);
      if (p.heard) document.getElementById('txt').value = p.heard;
      showPlan(res.ok ? p : {status: 'error', message: p.message || ('HTTP ' + res.status)});
    } catch (e) { showPlan({status: 'error', message: String(e)}); }
    mic.disabled = false; return;
  }
  if (!navigator.mediaDevices) return note('The browser only allows the microphone on http://localhost (the tunnel) or https.');
  try {
    const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1}}), ctx = new AudioContext();
    const node = ctx.createScriptProcessor(4096, 1, 1), chunks = [];
    node.onaudioprocess = e => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    ctx.createMediaStreamSource(stream).connect(node); node.connect(ctx.destination);
    rec = {stream, ctx, node, chunks}; mic.innerHTML = '&#9209; Done'; note('recording: speak, then click Done');
  } catch (e) { note('no microphone: ' + e.message); }
});
document.getElementById('rb').addEventListener('click', async () => {
  if (!pending) return;
  const r = await fetch('execute?t=' + tok() + '&id=' + pending.plan_id + (pending.status === 'confirm' ? '&confirm=1' : ''), {method: 'POST'});
  const j = await readReply(r);
  if (!r.ok) alert(j.error || ('HTTP ' + r.status));
});
document.getElementById('sb').addEventListener('click', async () => {
  const r = await fetch('stop?t=' + tok(), {method: 'POST'});
  const j = await readReply(r);
  if (!r.ok) alert(j.error || ('HTTP ' + r.status));
});
poll();
</script></body></html>"""


def make_handler(state, token):
    def authorized(q):
        return not token or q.get("t", [""])[0] == token

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="text/plain; charset=utf-8"):
            body = body if isinstance(body, bytes) else body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _feed(self, path, ext):
            try:
                return state.feeds[int(path.rsplit("/", 1)[1].split(".")[0])]
            except (ValueError, IndexError):
                return None

        def do_GET(self):
            p = urlparse(self.path).path
            if p == "/":
                feeds = "".join(
                    '<figure><img src="stream/%d.mjpg" alt="%s"><figcaption><span>%s</span>'
                    '<span id="hz%d">-</span></figcaption></figure>'
                    % (i, html.escape(f.topic), html.escape(f.topic), i)
                    for i, f in enumerate(state.feeds))
                btns = "".join('<button onclick="routine(\'%s\')">%s</button>' % (n, n) for n in ROUTINES)
                self._send(200, PAGE.replace("%FEEDS%", feeds).replace("%BUTTONS%", btns)
                           .replace("%MAXTEXT%", str(MAX_TEXT)).replace("%NFEEDS%", str(max(1, len(state.feeds)))),
                           "text/html; charset=utf-8")
            elif p == "/topdown.jpg":
                try:
                    ok, buf = cv2.imencode(".jpg", state.topdown.render(), [cv2.IMWRITE_JPEG_QUALITY, 70])
                except Exception as e:
                    return self._send(500, "top-down map failed: %s" % e)
                self._send(200, buf.tobytes(), "image/jpeg")
            elif p == "/status.json":
                self._send(200, json.dumps(state.status()), "application/json")
            elif p.startswith("/snap/"):
                f = self._feed(p, "jpg")
                if f is None or f.jpeg is None:
                    self._send(404, "no frame yet")
                else:
                    self._send(200, f.jpeg, "image/jpeg")
            elif p.startswith("/stream/"):
                f = self._feed(p, "mjpg")
                if f is None:
                    return self._send(404, "no such stream")
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                seen = -1
                try:
                    while not rospy.is_shutdown():
                        with f.cond:
                            f.cond.wait_for(lambda: f.seq != seen, timeout=5)
                            jpeg, seen = f.jpeg, f.seq
                        if jpeg is None:
                            continue
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
                                         % len(jpeg) + jpeg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self._send(404, "not found")

        def _json(self, code, obj):
            self._send(code, json.dumps(obj), "application/json")

        def _box(self, path, q):
            try:
                if path == "/speech":
                    try:
                        n = int(self.headers.get("Content-Length", 0))
                    except ValueError:
                        n = -1
                    if not 0 < n <= MAX_AUDIO:
                        return self._json(400, {"status": "error", "message": "empty or too long recording"})
                    code, body = state.box.speech(self.rfile.read(n))
                elif path == "/plan":
                    try:
                        n = int(self.headers.get("Content-Length", 0))
                    except ValueError:
                        n = -1
                    if n < 0 or n > 4 * MAX_TEXT:  # UTF-8: up to 4 bytes per character
                        return self._json(400, {"status": "error", "message": "bad or too long request body"})
                    code, body = state.box.plan(self.rfile.read(n).decode("utf-8", "replace"))
                elif path == "/stop":
                    code, body = state.box.stop()
                else:
                    try:
                        pid = int(q.get("id", [""])[0])
                    except ValueError:
                        pid = None
                    code, body = state.box.execute(pid, q.get("confirm", [""])[0] == "1")
            except Exception as e:
                code, body = 500, {"status": "error", "message": "%s: %s" % (type(e).__name__, e),
                                   "error": "%s: %s" % (type(e).__name__, e)}
            self._json(code, body)

        def do_POST(self):
            u = urlparse(self.path)
            if u.path not in ("/routine", "/plan", "/speech", "/execute", "/stop"):
                return self._send(404, "not found")
            q = parse_qs(u.query)
            if not authorized(q):
                return self._send(403, "wrong or missing token: open the page with ?t=<token>")
            if u.path in ("/plan", "/speech", "/execute", "/stop"):
                return self._box(u.path, q)
            name = q.get("name", [""])[0]
            if name not in ROUTINES:
                return self._send(400, "unknown routine %r" % name)
            if state.plan_active():
                return self._send(409, "a plan is running; press Stop first")
            try:
                state.call_routine(name)
                self._send(200, "%s accepted" % name)
            except Exception as e:
                self._send(500, "call failed: %s" % e)

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("topics", nargs="*", default=["/robot_frasky/camera/color/image_raw",
                                                  "/robot_frasky/detection_img"])
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--runs-root", default="/out",
                    help="folder whose newest */execution.jsonl (or */*/) is shown as the robot's activity")
    ap.add_argument("--beam-map", default="/out/map_final.json",
                    help="mapping JSON whose row sides end the nozzle-aim line drawn on the camera stream "
                         "(missing file or '' = no line)")
    ap.add_argument("--signs", default="/out/sign_table.csv",
                    help="sign_table.csv (src/eval/sign_map.py): shows each map grape's simulator sign number on the "
                         "page and the top-down map. Ground truth: for people watching only, never used by the robot")
    ap.add_argument("--map-width", type=int, default=2400,
                    help="pixel width of /topdown.jpg (the page scales it to fit; zoom in to read the labels)")
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--quality", type=int, default=75)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--token", default="", help="required for POST /routine")
    ap.add_argument("--llm-url", default="", help="planner server base URL; default: read the file --llm-url-file")
    ap.add_argument("--llm-url-file", default="/out/planner_url", help="read lazily on each /plan request")
    ap.add_argument("--llm-model", default="qwen3.5-9b")
    ap.add_argument("--speech-url-file", default="/out/speech_url", help="address of src/speech/asr_server.py")
    ap.add_argument("--map", default="/out/crop_map_db/test_mapping.json", help="reloaded on each /plan request")
    ap.add_argument("--runs-dir", default="/out/runs", help="one folder per executed plan")
    a = ap.parse_args()
    rospy.init_node("live_view", anonymous=True, disable_signals=True)
    state = State(a.topics, a)
    robot = RobotPose()
    state.box = PlanBox(a.map, a.runs_dir, SRC, a.llm_url, a.llm_url_file, a.llm_model,
                        robot_xy=lambda: robot.pose and robot.pose[:2],
                        busy=lambda: bool(state.routine_status), speech_url_file=a.speech_url_file,
                        set_stop=lambda: rospy.set_param(STOP_PARAM, True))
    srv = ThreadingHTTPServer((a.bind, a.port), make_handler(state, a.token))
    srv.daemon_threads = True
    rospy.loginfo("live view on http://%s:%d/", a.bind, a.port)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        # a second signal (scancel's cleanup) must not cut the stop routine short
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            state.box.stop(grace=2.0)  # no orphaned executor / moving robot after the page is gone
        except Exception:
            pass
        finally:
            rospy.signal_shutdown("exit")


if __name__ == "__main__":
    main()
