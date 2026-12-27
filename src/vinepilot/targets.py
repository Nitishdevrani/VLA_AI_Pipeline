"""Which grapes an instruction means: one deterministic rule set, used by the checks and by the executor.

A target has ids, ranges, rows, all, side, exclude_ids, exclude_rows, pick and description (schema.py).
    base      = ids + ranges + grapes of the rows (all rows if "all", or if only side / pick / description is given)
    narrowed  = base restricted to the side, without the exclusions, then the pick (first / last / nearest N)
The description (appearance) is resolved by the vision model on top of this (vision.py).
Standard library only, Python 3.8 compatible.
"""
import math

from vinepilot.vineyard import drive_order, goal_pose, grape_y, row_of

EMPTY = {"ids": [], "ranges": [], "rows": [], "all": False, "side": None, "exclude_ids": [], "exclude_rows": [],
         "pick": None, "description": None}
# y of the middle of each row (map frame): the "right" side of a row is its high-y side, as seen from the robot's
# base looking at the vineyard (the base looks along -x)
ROW_MIDDLE = {1: 5.5, 2: 2.5, 3: -0.5}


def full(t):
    """The target with every field present (older templates carry only ids, rows, all, description)."""
    out = dict(EMPTY)
    out.update({k: v for k, v in t.items() if v is not None})
    return out


def is_empty(t):
    t = full(t)
    return not any(t[k] for k in EMPTY)


def side_of(entry):
    row, y = row_of(entry), grape_y(entry)
    if row is None:
        return None
    return "right" if y > ROW_MIDDLE[row] else "left"


def unknown_ids(t, entries):
    """Grape numbers named one by one that the map does not have (user order)."""
    have = {e["id"] for e in entries}
    return [i for i in full(t)["ids"] if i not in have]


def _distance(entry, robot_xy):
    p = goal_pose(entry)
    return math.hypot(p[0] - robot_xy[0], p[1] - robot_xy[1]) if p else float("inf")


MIN_BEST = 0.45      # if no picture reaches this, nothing fits the description
MIN_POOL = 10        # fewer grapes than this: plain yes/no at 0.5
MIN_EXPLAINED = 0.6  # share of the scores' variance a split into two groups must explain


def fitting(scores):
    """Ids that fit the description. The level of the model's scores shifts with the wording ("loose": 0.3 against 0.45,
    "not dense": 0.55 against 0.7), but the fitting grapes stand apart from the rest: cut between the two groups."""
    if not scores or max(scores.values()) < MIN_BEST:
        return set()
    logit = {i: math.log(min(max(p, 1e-4), 1 - 1e-4) / (1 - min(max(p, 1e-4), 1 - 1e-4))) for i, p in scores.items()}
    x = sorted(logit.values())
    n, total = len(x), sum(x)
    spread = sum((v - total / n) ** 2 for v in x)
    best, cut, below = 0.0, None, 0.0
    for k in range(1, n):
        below += x[k - 1]
        between = k * (n - k) / n * ((total - below) / (n - k) - below / k) ** 2
        if between > best:
            best, cut = between, (x[k - 1] + x[k]) / 2
    if n < MIN_POOL or not spread or best / spread < MIN_EXPLAINED:
        cut = 0.0  # probability 0.5
    return {i for i, v in logit.items() if v >= cut}


def candidates(t, entries):
    """The grapes a description or a pick chooses from: the target without its pick and description."""
    return select(dict(full(t), pick=None, description=None), entries)


def select(t, entries, robot_xy=None, scores=None):
    """Entries the target points at: named ids first in the user's order, the rest in driving order.
    scores: {id: how well the grape fits the description, 0-1} from vision.py, for targets with a description."""
    t = full(t)
    if t["description"] and scores is not None:
        pool = candidates(t, entries)
        p = t["pick"]
        if p and p["which"] == "best":
            pool = sorted(pool, key=lambda e: (-scores.get(e["id"], 0.0), e["id"]))[:max(1, p["count"])]
            return drive_order(pool)
        keep = fitting({e["id"]: scores.get(e["id"], 0.0) for e in pool})
        return select({"ids": [i for i in t["ids"] if i in keep], "ranges": [], "rows": [], "all": not t["ids"],
                       "pick": p}, [e for e in entries if e["id"] in keep], robot_xy) if keep else []
    by_id = {e["id"]: e for e in entries}
    named, seen = [], set()
    for i in t["ids"]:
        if i in by_id and i not in seen:
            seen.add(i)
            named.append(by_id[i])
    in_range = lambda i: any(min(r["from"], r["to"]) <= i <= max(r["from"], r["to"]) for r in t["ranges"])
    everything = t["all"] or not (t["ids"] or t["ranges"] or t["rows"])
    group = [e for e in entries if e["id"] not in seen and
             (everything or in_range(e["id"]) or (t["rows"] and row_of(e) in t["rows"]))]
    allowed = lambda e: (e["id"] not in t["exclude_ids"] and
                      not (t["exclude_rows"] and row_of(e) in t["exclude_rows"]) and
                      (t["side"] is None or side_of(e) == t["side"]))
    named, group = [e for e in named if allowed(e)], [e for e in group if allowed(e)]
    p = t["pick"]
    if p and p["which"] != "best":  # "best" ranks by appearance (vision.py)
        pool, n = named + group, max(1, p["count"])
        if p["which"] == "nearest":
            chosen = sorted(pool, key=lambda e: _distance(e, robot_xy or (0.0, 0.0)))[:n]
            return chosen  # nearest first
        pool = sorted(pool, key=lambda e: e["id"])
        chosen = pool[:n] if p["which"] == "first" else pool[-n:]
        return drive_order(chosen)
    return named + drive_order(group)


def _join(v):
    s = [str(x) for x in v]
    return s[0] if len(s) == 1 else ", ".join(s[:-1]) + " and " + s[-1]


def describe(t):
    """Plain words for a target that is resolved later, e.g. 'every grape mapped in row 2 (left side) except 95'."""
    t = full(t)
    parts = []
    if t["ids"]:
        parts.append(("grape %s" if len(t["ids"]) == 1 else "grapes %s") % _join(t["ids"]))
    parts += ["grapes %d to %d" % (r["from"], r["to"]) for r in t["ranges"]]
    if t["rows"]:
        parts.append("every grape mapped in row %s" % " and ".join(str(r) for r in t["rows"]))
    if t["all"] or not parts:
        parts = ["every mapped grape"]
    out = " and ".join(parts)
    if t["side"]:
        out += " (%s side)" % t["side"]
    ex = ["row %s" % _join(t["exclude_rows"])] if t["exclude_rows"] else []
    ex += ["grape %s" % _join(t["exclude_ids"])] if t["exclude_ids"] else []
    if ex:
        out += " except " + " and ".join(ex)
    if t["pick"]:
        out = "the %s %d of %s" % (t["pick"]["which"], t["pick"]["count"], out)
    if t["description"]:
        out += " that match \"%s\"" % t["description"]
    return out
