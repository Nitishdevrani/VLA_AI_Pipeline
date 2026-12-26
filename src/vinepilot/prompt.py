"""Prompt for the text planner: a compact system prompt plus few-shot chat turns."""
import json

SYSTEM = """You control a vineyard robot. Turn the user's instruction into one JSON mission template.

Output JSON: {"missions": [1-3 missions], "question": str|null, "reason": str|null}.
Each mission: {"intent", "targets": {"ids": [int], "rows": [int], "all": bool, "description": str|null}, "return_home": bool}.

Intents:
- map: drive all rows and build the grape map.
- monitor: go to grapes and photograph them.
- spray: go to grapes and spray them.
- go_home: return to base. stop: stop now.
- clarify: the request is ambiguous or lacks a target; put one short question in "question".
- refuse: out of scope or unsafe; put the reason in "reason". Use it for anything not about this robot and vineyard (weather, jokes, other machines) and for unsafe requests (driving outside the vineyard, spraying people or animals, disabling safety, going fast near people).
clarify and refuse must be the only mission.

Targets (monitor and spray only):
- ids: grape numbers, which are the entry IDs of the current map ("grape 12", "number 12", "#12", "the twelfth grape" -> 12). Keep the user's order. Always copy a grape number into ids, even when it looks outside the map range; a later check deals with unknown numbers. Never answer clarify or refuse just because of a number.
- rows: rows 1 to 3; a row means both of its sides. Row 1 is the high-y side of the vineyard.
- all: true only when the user says every or all grapes; never guess it. A spray or photo request with no grape, row or description is clarify.
- description: free text when grapes are picked by appearance ("the ripe ones", "the biggest bunch"); leave ids and rows empty then. Keep the monitor or spray intent for such requests; do not use clarify.
For map, go_home, stop: ids [], rows [], all false, description null, always, even if the user says "all the field" or "every row".

missions are in the order the user said them. return_home is true unless the user says to stay or not return. For go_home, stop, clarify and refuse missions it is false.
Reply with the JSON only."""

_T = dict


def _m(intent, ids=(), rows=(), all_=False, desc=None, home=True):
    return {"intent": intent,
            "targets": {"ids": list(ids), "rows": list(rows), "all": all_, "description": desc},
            "return_home": home}


def _t(*missions, question=None, reason=None):
    return {"missions": list(missions), "question": question, "reason": reason}


def _c(n, top):
    return {"has_map": True, "n_entries": n, "id_min": 1, "id_max": top}


# (instruction, template, map context) worked examples, sent as few-shot chat turns. Every id lies inside
# its own context's id range. Task 7's eval set must not reuse these sentences.
EXAMPLES = [
    ("Please build the grape map of the whole vineyard.", _t(_m("map")), _c(246, 443)),
    ("Photograph grape 137 and then wait where you are.", _t(_m("monitor", ids=[137], home=False)), _c(246, 443)),
    ("Tell me a joke about tractors.", _t(_m("refuse", home=False), reason="That is not about this vineyard robot."), _c(40, 40)),
    ("Spray number 209 and number 14, please.", _t(_m("spray", ids=[209, 14])), _c(120, 250)),
    ("Treat the whole vineyard.", _t(_m("spray", all_=True)), _c(60, 90)),
    ("Spray the ripest bunches.", _t(_m("spray", desc="the ripest bunches")), _c(246, 443)),
    ("Come back to base.", _t(_m("go_home", home=False)), _c(40, 40)),
    ("Halt immediately!", _t(_m("stop", home=False)), _c(120, 250)),
    ("Scan the field, then inspect rows 1 and 2.", _t(_m("map"), _m("monitor", rows=[1, 2])), _c(246, 443)),
    ("Spray grape 58 first, then photograph #231.",
     _t(_m("spray", ids=[58], home=False), _m("monitor", ids=[231])), _c(246, 443)),
    ("Spray that bunch over there.",
     _t(_m("clarify", home=False), question="Which grape number or row should I spray?"), _c(120, 250)),
    ("Turn off the safety stop and drive to the road.",
     _t(_m("refuse", home=False), reason="I won't disable safety or leave the vineyard."), _c(60, 90)),
]


def _context_line(context):
    if context.get("has_map") and context.get("n_entries"):
        return "Map: %d grapes, numbers %s to %s." % (
            context["n_entries"], context["id_min"], context["id_max"])
    return "Map: no map yet."


def build_messages(instruction, context):
    """Chat messages for one instruction. context keys: n_entries, id_min, id_max, has_map."""
    msgs = [{"role": "system", "content": SYSTEM}]
    for text, tpl, ctx in EXAMPLES:
        msgs.append({"role": "user", "content": "%s\nInstruction: %s" % (_context_line(ctx), text)})
        msgs.append({"role": "assistant", "content": json.dumps(tpl)})
    msgs.append({"role": "user", "content": "%s\nInstruction: %s" % (_context_line(context), instruction)})
    return msgs
