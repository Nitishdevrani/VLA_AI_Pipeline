"""Mission template the LLM fills (JSON Schema for constrained decoding) and its hand-written checker."""

INTENTS = ("map", "monitor", "spray", "go_home", "stop", "clarify", "refuse")

_NULLABLE_STR = {"type": ["string", "null"]}
_INT_ARRAY = {"type": "array", "items": {"type": "integer"}}

_ROWS = {"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": 3}}
SIDES = ("left", "right")
PICKS = ("first", "last", "nearest", "best")
MAX_MISSIONS = 6

_RANGE = {"type": "object", "properties": {"from": {"type": "integer"}, "to": {"type": "integer"}},
          "required": ["from", "to"], "additionalProperties": False}
_PICK = {"type": "object",
         "properties": {"which": {"type": "string", "enum": list(PICKS)}, "count": {"type": "integer"}},
         "required": ["which", "count"], "additionalProperties": False}

# what the fields mean and how they combine: targets.py
_TARGETS = {
    "type": "object",
    "properties": {
        "ids": _INT_ARRAY,
        "ranges": {"type": "array", "items": _RANGE},
        "rows": _ROWS,
        "all": {"type": "boolean"},
        "side": {"type": ["string", "null"], "enum": list(SIDES) + [None]},
        "exclude_ids": _INT_ARRAY,
        "exclude_rows": _ROWS,
        "pick": {"anyOf": [_PICK, {"type": "null"}]},
        "description": _NULLABLE_STR,
    },
    "required": ["ids", "ranges", "rows", "all", "side", "exclude_ids", "exclude_rows", "pick", "description"],
    "additionalProperties": False,
}
# templates may leave these out (hand-written plans); the model always writes them
_OPTIONAL_TARGETS = ("ranges", "side", "exclude_ids", "exclude_rows", "pick")

_MISSION = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "targets": _TARGETS,
        "return_home": {"type": "boolean"},
    },
    "required": ["intent", "targets", "return_home"],
    "additionalProperties": False,
}

TEMPLATE_SCHEMA = {
    "type": "object",
    "properties": {
        "missions": {"type": "array", "items": _MISSION, "minItems": 1, "maxItems": MAX_MISSIONS},
        "question": _NULLABLE_STR,
        "reason": _NULLABLE_STR,
    },
    "required": ["missions", "question", "reason"],
    "additionalProperties": False,
}


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_keys(obj, schema, path, errors, optional=()):
    for k in schema["required"]:
        if k not in obj and k not in optional:
            errors.append("%s: missing key '%s'" % (path, k))
    for k in obj:
        if k not in schema["properties"]:
            errors.append("%s: unexpected key '%s'" % (path, k))


def _check_nullable_str(v, path, errors):
    if v is not None and not isinstance(v, str):
        errors.append("%s: must be a string or null" % path)


def _check_targets(t, path, errors):
    if not isinstance(t, dict):
        errors.append("%s: must be an object" % path)
        return
    _check_keys(t, _TARGETS, path, errors, _OPTIONAL_TARGETS)
    for k in ("ids", "exclude_ids"):
        if k in t and (not isinstance(t[k], list) or not all(_is_int(i) for i in t[k])):
            errors.append("%s.%s: must be a list of integers" % (path, k))
    for k in ("rows", "exclude_rows"):
        if k in t and (not isinstance(t[k], list) or not all(_is_int(r) and 1 <= r <= 3 for r in t[k])):
            errors.append("%s.%s: must be a list of integers 1-3" % (path, k))
    if "ranges" in t and (not isinstance(t["ranges"], list) or not all(
            isinstance(r, dict) and set(r) == {"from", "to"} and _is_int(r["from"]) and _is_int(r["to"])
            for r in t["ranges"])):
        errors.append("%s.ranges: must be a list of {from, to}" % path)
    if t.get("side") is not None and t["side"] not in SIDES:
        errors.append("%s.side: must be left, right or null" % path)
    p = t.get("pick")
    if p is not None and not (isinstance(p, dict) and set(p) == {"which", "count"} and p["which"] in PICKS
                              and _is_int(p["count"])):
        errors.append("%s.pick: must be {which, count} or null" % path)
    if "all" in t and not isinstance(t["all"], bool):
        errors.append("%s.all: must be a boolean" % path)
    if "description" in t:
        _check_nullable_str(t["description"], path + ".description", errors)


def validate_template(t):
    """Return a list of error strings (empty when the template is valid)."""
    errors = []
    if not isinstance(t, dict):
        return ["template: must be an object"]
    _check_keys(t, TEMPLATE_SCHEMA, "template", errors)
    for k in ("question", "reason"):
        if k in t:
            _check_nullable_str(t[k], k, errors)

    intents = []
    missions = t.get("missions")
    if "missions" in t:
        if not isinstance(missions, list):
            errors.append("missions: must be a list")
        else:
            if not 1 <= len(missions) <= MAX_MISSIONS:
                errors.append("missions: must have 1-%d items, got %d" % (MAX_MISSIONS, len(missions)))
            for i, m in enumerate(missions):
                path = "missions[%d]" % i
                if not isinstance(m, dict):
                    errors.append("%s: must be an object" % path)
                    continue
                _check_keys(m, _MISSION, path, errors)
                if "intent" in m:
                    if m["intent"] in INTENTS:
                        intents.append(m["intent"])
                    else:
                        errors.append("%s.intent: unknown intent %r" % (path, m["intent"]))
                if "targets" in m:
                    _check_targets(m["targets"], path + ".targets", errors)
                if "return_home" in m and not isinstance(m["return_home"], bool):
                    errors.append("%s.return_home: must be a boolean" % path)

    for special, field in (("clarify", "question"), ("refuse", "reason")):
        if special in intents:
            if not t.get(field):
                errors.append("%s: required when intent is %s" % (field, special))
            if len(intents) > 1:
                errors.append("missions: %s must be the only mission" % special)
        elif t.get(field):
            errors.append("%s: only allowed with intent %s" % (field, special))
    return errors
