"""Deterministic plan checks: decide whether the robot may act on a filled template and resolve its targets."""
from vinepilot.schema import validate_template
from vinepilot.vineyard import goal_pose, row_of, in_geofence

MAX_SPRAY_NO_CONFIRM = 5

NO_MAP = "There is no map yet. Run mapping first?"
BY_APPEARANCE = "I can't pick grapes by appearance yet; give a grape number or a row."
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


def _select(targets, entries, by_id):
    """Entries a map-using mission points at: ids first (user order, de-duplicated), then rows / all in file order."""
    chosen, seen = [], set()
    for i in targets["ids"]:
        if i not in seen:
            seen.add(i)
            chosen.append(by_id[i])
    if targets["all"] or targets["rows"]:
        for e in entries:
            if e["id"] in seen:
                continue
            if targets["all"] or row_of(e) in targets["rows"]:
                seen.add(e["id"])
                chosen.append(e)
    return chosen


def check(template, entries):
    """Validate a template against the map. Returns status, message, resolved missions and skipped grapes."""
    errors = validate_template(template)
    if errors:
        return _result("error", "; ".join(errors))

    missions = template["missions"]
    first = missions[0]
    if first["intent"] == "refuse":
        return _result("refuse", template["reason"])
    if first["intent"] == "clarify":
        return _result("clarify", template["question"])

    by_id = {e["id"]: e for e in entries}

    # Pass 1: clarify rules over every mission, in mission order (first failure decides).
    mapping_planned = False
    selections = []  # per mission: chosen entries, or None when deferred / not a grape mission
    for m in missions:
        intent, t = m["intent"], m["targets"]
        chosen = None
        if intent == "map":
            mapping_planned = True
        elif intent in ("monitor", "spray"):
            if not entries and not mapping_planned:
                return _result("clarify", NO_MAP)
            if t["ids"] and mapping_planned:
                return _result("clarify", "Grape numbers from before mapping may not match "
                               "the new map. Which grapes should I use after mapping?")
            unknown = [i for i in t["ids"] if i not in by_id]
            if unknown:
                return _result("clarify", unknown_message(unknown, sorted(by_id)))
            if t["description"] and not (t["ids"] or t["rows"] or t["all"]):
                return _result("clarify", BY_APPEARANCE)
            if not (t["ids"] or t["rows"] or t["all"]):
                return _result("clarify", WHICH_GRAPES)
            if not mapping_planned:
                chosen = _select(t, entries, by_id)
                if not chosen:
                    return _result("clarify", "No grapes found in the selected rows. Which grapes?")
        selections.append(chosen)

    # Pass 2: resolve, skip unreachable grapes, then confirm.
    resolved, skipped, skipped_ids = [], [], set()
    spray_total, deferred_spray = 0, None
    for m, chosen in zip(missions, selections):
        intent, t = m["intent"], m["targets"]
        out = {"intent": intent, "entries": [], "rows": [], "all": False,
               "return_home": m["return_home"]}
        if intent in ("monitor", "spray"):
            out["rows"], out["all"] = list(t["rows"]), t["all"]
            if chosen is None:
                out["entries"] = None
                if intent == "spray" and deferred_spray is None:
                    deferred_spray = ("every mapped grape" if t["all"] else
                                      "every grape mapped in row %s"
                                      % " and ".join(str(r) for r in t["rows"]))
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
        resolved.append(out)

    # unreachable grapes are named with their reason, after any other message (spec, check 5)
    if spray_total > MAX_SPRAY_NO_CONFIRM:
        return _result("confirm", _with_skipped("This sprays %d grapes. Go ahead?" % spray_total, skipped),
                       resolved, skipped)
    if deferred_spray:
        return _result("confirm", _with_skipped("This sprays %s. Go ahead?" % deferred_spray, skipped),
                       resolved, skipped)
    return _result("ok", _with_skipped("", skipped), resolved, skipped)
