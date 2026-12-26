"""Mission template the LLM fills (JSON Schema for constrained decoding) and its hand-written checker."""

INTENTS = ("map", "monitor", "spray", "go_home", "stop", "clarify", "refuse")

_NULLABLE_STR = {"type": ["string", "null"]}
_INT_ARRAY = {"type": "array", "items": {"type": "integer"}}

_TARGETS = {
    "type": "object",
    "properties": {
        "ids": _INT_ARRAY,
        "rows": {"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": 3}},
        "all": {"type": "boolean"},
        "description": _NULLABLE_STR,
    },
    "required": ["ids", "rows", "all", "description"],
    "additionalProperties": False,
}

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
        "missions": {"type": "array", "items": _MISSION, "minItems": 1, "maxItems": 3},
        "question": _NULLABLE_STR,
        "reason": _NULLABLE_STR,
    },
    "required": ["missions", "question", "reason"],
    "additionalProperties": False,
}


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_keys(obj, schema, path, errors):
    for k in schema["required"]:
        if k not in obj:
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
    _check_keys(t, _TARGETS, path, errors)
    if "ids" in t:
        if not isinstance(t["ids"], list) or not all(_is_int(i) for i in t["ids"]):
            errors.append("%s.ids: must be a list of integers" % path)
    if "rows" in t:
        rows = t["rows"]
        if not isinstance(rows, list) or not all(_is_int(r) and 1 <= r <= 3 for r in rows):
            errors.append("%s.rows: must be a list of integers 1-3" % path)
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
            if not 1 <= len(missions) <= 3:
                errors.append("missions: must have 1-3 items, got %d" % len(missions))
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
