"""Compile checked missions into the exact sequence of robot calls (the organizers' mission recipes)."""
from vinepilot.targets import EMPTY, describe
from vinepilot.vineyard import goal_pose

ACTION = {"monitor": "APPROACH", "spray": "SPRAY"}
VERB = {"monitor": "photograph", "spray": "spray"}


def _join(ids):
    s = [str(i) for i in ids]
    return s[0] if len(s) == 1 else ", ".join(s[:-1]) + " and " + s[-1]


def _sentence(m, posed):
    """One sentence for a mission; posed = (entry, pose) pairs that actually produce steps (None if deferred)."""
    intent = m["intent"]
    home = " and return to base" if m["return_home"] else ""
    if intent == "map":
        return "Map the vineyard%s." % home
    if intent == "go_home":
        return "Return to base."
    if intent == "stop":
        return "Stop."
    verb = VERB[intent]
    if posed is None:
        return "%s %s%s." % (verb.capitalize(), describe(m.get("target") or dict(rows=m["rows"], all=m["all"])), home)
    ids = [e["id"] for e, _ in posed]
    if not ids:
        return "No reachable grapes to %s%s." % (verb, "; return to base" if m["return_home"] else "")
    if intent == "monitor":
        return "%s %s%s." % (verb.capitalize(), ("grape %s" if len(ids) == 1 else "grapes %s") % _join(ids), home)
    tail = ", and return to base" if m["return_home"] else ""
    if len(ids) == 1:
        return "Drive to grape %s, %s it%s." % (ids[0], verb, tail)
    return "Drive to grapes %s, %s them%s." % (_join(ids), verb, tail)


def grape_steps(grape_id, pose, action):
    """The organizers' per-grape block: goal at pose (x, y, qz, qw, ...), NAV, the action, capture."""
    x, y, qz, qw = pose[:4]
    return [{"op": "goal", "grape_id": grape_id, "x": round(x, 4), "y": round(y, 4),
             "qz": round(qz, 4), "qw": round(qw, 4)},
            {"op": "routine", "name": "NAV"},
            {"op": "routine", "name": action},
            {"op": "capture", "grape_id": grape_id, "action": action}]


def compile_plan(missions, robot_busy=False):
    """Missions from checks.check -> {"steps": [...], "summary": str}. Inputs are not modified."""
    steps, mode, sentences = [], None, []

    def need(m):
        nonlocal mode
        if mode != m:
            mode = m
            steps.append({"op": "perception", "mode": m})

    for m in missions:
        intent = m["intent"]
        posed = None
        if intent in ACTION and m["entries"] is not None:
            posed = [(e, p) for e, p in ((e, goal_pose(e)) for e in m["entries"]) if p is not None]
        sentences.append(_sentence(m, posed))
        if intent == "stop":
            steps.append({"op": "stop", "exit_routine": bool(robot_busy)})
            continue
        if intent == "go_home":
            steps.append({"op": "routine", "name": "BASE_HOME"})
            continue
        if intent == "map":
            need("mapping")
            steps.append({"op": "routine", "name": "HOMING"})
            steps.append({"op": "routine", "name": "MAP"})
            steps.append({"op": "store_map"})
        else:
            action = ACTION[intent]
            if posed is None:
                need("navigation")
                step = {"op": "resolve_and_run", "action": action, "rows": list(m["rows"]), "all": bool(m["all"])}
                extra = {k: v for k, v in (m.get("target") or {}).items()
                         if k not in step and k != "description" and v != EMPTY[k]}
                steps.append(dict(step, **extra))
            elif posed:
                need("navigation")
            for e, pose in posed or ():
                steps.extend(grape_steps(e["id"], pose, action))
        if m["return_home"]:
            steps.append({"op": "routine", "name": "BASE_HOME"})

    summary = " Then ".join([s if i == 0 else s[0].lower() + s[1:] for i, s in enumerate(sentences)])
    return {"steps": steps, "summary": summary}
