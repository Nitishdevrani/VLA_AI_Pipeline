"""Deterministic plan checks: decide whether the robot may act on a filled template and resolve its targets."""
from vinepilot.schema import validate_template
from vinepilot.targets import describe, full, is_empty, select, unknown_ids
from vinepilot.vineyard import goal_pose, in_geofence

MAX_SPRAY_NO_CONFIRM = 5

NO_MAP = "There is no map yet. Run mapping first?"
BY_APPEARANCE = "I can't pick grapes by appearance without pictures of them; give a grape number or a row."
APPEARANCE_AFTER_MAP = ("I can pick grapes by appearance once the new map and its pictures are ready. "
                        "Shall I only map now, and you ask again afterwards?")
WHICH_GRAPES = "Which grapes?"


def _result(status, message="", missions=None, skipped=None):
    return {"status": status, "message": message, "missions": missions or [],
            "skipped": skipped or []}


def skip_reason(entry):
    """Why the robot cannot go to this grape, or None if it can."""
    pose = goal_pose(entry)
    if pose is None:
        return "no usable pose"
    if not in_geofence(pose[0], pose[1]):
        return "outside the vineyard boundary"
    return None


def _join(items):
    s = [str(i) for i in items]
    return s[0] if len(s) == 1 else ", ".join(s[:-1]) + " and " + s[-1]


def unknown_message(unknown, ids):
    """Clarify text for grape numbers not in the map; ids = sorted map ids (not necessarily contiguous)."""
    def near(u):
        lo = [i for i in ids if i < u]
        hi = [i for i in ids if i > u]
        return [x for x in (lo[-1] if lo else None, hi[0] if hi else None) if x is not None]
    head = "Grape %s is" % unknown[0] if len(unknown) == 1 else "Grapes %s are" % _join(unknown)
    if not ids:
        return "%s not in the map (the map is empty)." % head
    if len(unknown) == 1:
        tail = "nearest: %s" % ", ".join(str(i) for i in near(unknown[0]))
    else:
        tail = "; ".join("nearest to %d: %s" % (u, ", ".join(str(i) for i in near(u))) for u in unknown)
    return "%s not in the map (%d grapes, numbers between %d and %d; %s)." % (
        head, len(ids), ids[0], ids[-1], tail)


def skipped_message(skipped):
    """'Skipping grape 6: no usable pose. Skipping grapes 8 and 9: outside the vineyard boundary.'"""
    groups = []  # (reason, [ids]) in first-appearance order
    for s in skipped:
        for reason, ids in groups:
            if reason == s["reason"]:
                ids.append(s["id"])
                break
        else:
            groups.append((s["reason"], [s["id"]]))
    return " ".join("Skipping grape%s %s: %s." % ("" if len(ids) == 1 else "s", _join(ids), reason)
                    for reason, ids in groups)


def _with_skipped(message, skipped):
    note = skipped_message(skipped) if skipped else ""
    return " ".join(x for x in (message, note) if x)


def only_few_ids(t):
    """Grapes named one by one, few enough to spray without asking."""
    return bool(t["ids"]) and len(t["ids"]) <= MAX_SPRAY_NO_CONFIRM and not (t["ranges"] or t["rows"] or t["all"])


def check(template, entries, scores=None, robot_xy=None):
    """Validate a template against the map. Returns status, message, resolved missions and skipped grapes.
    scores: {mission index: {grape id: 0-1}} for missions that pick by appearance (vision.py)."""
    errors = validate_template(template)
    if errors:
        return _result("error", "; ".join(errors))

    missions = template["missions"]
    first = missions[0]
    if first["intent"] == "refuse":
        return _result("refuse", template["reason"])
    if first["intent"] == "clarify":
        return _result("clarify", template["question"])

    known = sorted(e["id"] for e in entries)
    scores = scores or {}

    # Pass 1: clarify rules over every mission, in mission order (first failure decides).
    mapping_planned = False
    selections = []  # per mission: chosen entries, or None when deferred / not a grape mission
    for k, m in enumerate(missions):
        intent, t = m["intent"], full(m["targets"])
        chosen = None
        if intent == "map":
            mapping_planned = True
        elif intent in ("monitor", "spray"):
            if not entries and not mapping_planned:
                return _result("clarify", NO_MAP)
            if is_empty(t):
                return _result("clarify", WHICH_GRAPES)
            if mapping_planned:  # chosen from the new map, whose grape numbers are the numbers on the signs
                if t["description"]:
                    return _result("clarify", APPEARANCE_AFTER_MAP)
            else:
                unknown = unknown_ids(t, entries)
                if unknown:
                    return _result("clarify", unknown_message(unknown, known))
                if t["description"] and k not in scores:
                    return _result("clarify", BY_APPEARANCE)
                chosen = select(t, entries, robot_xy, scores.get(k))
                if not chosen:
                    if t["description"]:
                        return _result("clarify", "I found no grape that matches \"%s\". Which grapes?"
                                       % t["description"])
                    if t["ranges"] and not t["rows"]:
                        return _result("clarify", "None of these grapes is in the map (%d grapes, numbers between "
                                       "%d and %d). Which grapes?" % (len(known), known[0], known[-1]))
                    return _result("clarify", "No grapes found in the selected rows. Which grapes?")
        selections.append(chosen)

    # Pass 2: resolve, skip unreachable grapes, then confirm.
    resolved, skipped, skipped_ids = [], [], set()
    spray_total, deferred_spray, by_look = 0, [], []
    for m, chosen in zip(missions, selections):
        intent, t = m["intent"], full(m["targets"])
        out = {"intent": intent, "entries": [], "rows": [], "all": False,
               "return_home": m["return_home"]}
        if intent in ("monitor", "spray"):
            out["rows"], out["all"] = list(t["rows"]), t["all"]
            if chosen is None:
                out["entries"], out["target"] = None, t
                if intent == "spray" and not only_few_ids(t):
                    deferred_spray.append(describe(t))
            else:
                usable = []
                for e in chosen:
                    reason = skip_reason(e)
                    if not reason:
                        usable.append(e)
                    elif e["id"] not in skipped_ids:
                        skipped_ids.add(e["id"])
                        skipped.append({"id": e["id"], "reason": reason})
                if not usable:
                    why = "; ".join("grape %s: %s" % (x["id"], x["reason"]) for x in skipped)
                    return _result("refuse", "None of the selected grapes can be reached (%s)." % why,
                                   skipped=skipped)
                out["entries"] = usable
                if intent == "spray":
                    spray_total += len(usable)
                    if t["description"]:
                        by_look.append("\"%s\" (grape%s %s)" % (t["description"], "" if len(usable) == 1 else "s",
                                                               _join([e["id"] for e in usable])))
        resolved.append(out)

    # unreachable grapes are named with their reason, after any other message (spec, check 5)
    if spray_total > MAX_SPRAY_NO_CONFIRM:
        return _result("confirm", _with_skipped("This sprays %d grapes. Go ahead?" % spray_total, skipped),
                       resolved, skipped)
    if by_look:  # the model judged the pictures: the user sees which grapes it chose before anything is sprayed
        return _result("confirm", _with_skipped("This sprays the grapes that match %s. Go ahead?"
                                                % " and ".join(by_look), skipped), resolved, skipped)
    if deferred_spray:
        return _result("confirm", _with_skipped("This sprays %s. Go ahead?" % " and ".join(deferred_spray), skipped),
                       resolved, skipped)
    return _result("ok", _with_skipped("", skipped), resolved, skipped)
