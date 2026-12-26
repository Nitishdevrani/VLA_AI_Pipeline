"""Planner entry point: instruction -> LLM template -> checks -> compiled plan. Never raises."""
import json
import time

from vinepilot.checks import check
from vinepilot.compile import compile_plan
from vinepilot.llm import LLMError, chat
from vinepilot.prompt import build_messages
from vinepilot.schema import TEMPLATE_SCHEMA


def _context(entries):
    ids = [e["id"] for e in entries]
    return {"n_entries": len(ids), "id_min": min(ids) if ids else None,
            "id_max": max(ids) if ids else None, "has_map": bool(ids)}


def plan(instruction, entries, base_url, model, robot_busy=False):
    """Returns instruction, template, check, plan, status, message, latency_s."""
    t0 = time.monotonic()
    out = {"instruction": instruction, "template": None, "check": None, "plan": None,
           "status": "error", "message": ""}
    try:
        raw = chat(build_messages(instruction, _context(entries)), TEMPLATE_SCHEMA, base_url, model)
        template = json.loads(raw)
        if not isinstance(template, dict):
            raise ValueError("the model did not return a JSON object")
        out["template"] = template
        res = check(template, entries)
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
