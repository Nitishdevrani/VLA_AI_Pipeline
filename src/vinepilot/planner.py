"""Planner entry point: instruction -> LLM template -> checks -> compiled plan. Never raises."""
import json
import time

from vinepilot.checks import check
from vinepilot.compile import compile_plan
from vinepilot.llm import LLMError, chat
from vinepilot.prompt import build_messages
from vinepilot import vision
from vinepilot.schema import TEMPLATE_SCHEMA, validate_template
from vinepilot.targets import EMPTY, candidates, unknown_ids


def _context(entries):
    ids = [e["id"] for e in entries]
    return {"n_entries": len(ids), "id_min": min(ids) if ids else None,
            "id_max": max(ids) if ids else None, "has_map": bool(ids)}


def tidy(template):
    """"every grape in row 1" sometimes comes as row 1 AND all: the row is what the user meant, never the whole field."""
    for m in template.get("missions") or []:
        t = m.get("targets") if isinstance(m, dict) else None
        if isinstance(t, dict) and t.get("all") and (t.get("rows") or t.get("ranges") or t.get("ids")):
            t["all"] = False
        if isinstance(t, dict) and m.get("intent") in ("map", "go_home", "stop"):
            m["targets"] = dict(EMPTY)  # these have no targets ("scan all the field")
        elif isinstance(t, dict) and isinstance(t.get("pick"), dict) and t["pick"].get("count") == 0:
            t["pick"] = None  # "the biggest bunches", no number given: the description alone decides
    return template


def look(template, entries, pictures, base_url, model):
    """Scores for the missions that pick by appearance: {mission index: {grape id: 0-1}} (vision.py)."""
    out = {}
    if not pictures or validate_template(template):
        return out
    for k, m in enumerate(template["missions"]):
        t = m["targets"]
        if m["intent"] == "map":
            break  # what follows is chosen from the new map
        if m["intent"] in ("monitor", "spray") and t.get("description") and not unknown_ids(t, entries):
            ids = [e["id"] for e in candidates(t, entries)]
            if ids:
                out[k] = vision.score(ids, t["description"], pictures, base_url, model)
    return out


def plan(instruction, entries, base_url, model, robot_busy=False, api_key=None, pictures=None, robot_xy=None):
    """Returns instruction, template, check, plan, status, message, latency_s.
    pictures: folder with one picture per map grape (mapping.build_map), for targets picked by appearance."""
    t0 = time.monotonic()
    out = {"instruction": instruction, "template": None, "check": None, "plan": None,
           "status": "error", "message": ""}
    try:
        raw = chat(build_messages(instruction, _context(entries)), TEMPLATE_SCHEMA, base_url, model,
                   api_key=api_key)
        template = json.loads(raw)
        if not isinstance(template, dict):
            raise ValueError("the model did not return a JSON object")
        out["template"] = tidy(template)
        scores = {}
        try:
            scores = look(template, entries, pictures, base_url, model)
        except vision.VisionError as e:
            out["vision_error"] = str(e)
        if scores:
            out["appearance"] = {str(k): {str(i): round(p, 3) for i, p in v.items()} for k, v in scores.items()}
        res = check(template, entries, scores, robot_xy)
        out["check"] = res
        out["status"], out["message"] = res["status"], res["message"]
        if res["status"] in ("ok", "confirm"):
            out["plan"] = compile_plan(res["missions"], robot_busy)
    except LLMError as e:
        out["message"] = str(e)
    except ValueError as e:
        out["message"] = "the planner returned unusable output: %s" % e
    except Exception as e:  # never raise to the caller
        out["status"], out["message"] = "error", "planner failed: %s: %s" % (type(e).__name__, e)
    out["latency_s"] = max(time.monotonic() - t0, 1e-9)
    return out
