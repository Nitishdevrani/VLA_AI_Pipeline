import copy
import unittest

from vinepilot.checks import check, MAX_SPRAY_NO_CONFIRM


def pose(x=0.0, y=0.0, qz=0.0, qw=0.0):
    return {"position": {"x": x, "y": y, "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": qz, "w": qw}}


def ent(i, x, y):
    """Entry with a grape pose only (row side decides the standing pose)."""
    return {"id": i, "confidence": 0.9, "grape_pose": pose(x, y, 0.0, 1.0),
            "robot_pose": pose()}


# rows: y > 4 -> 1, 1 < y <= 4 -> 2, y <= 1 -> 3
MAP = [
    ent(1, -3.0, 6.1),
    ent(2, -4.0, 6.1),
    ent(3, -5.0, 3.1),
    ent(4, -6.0, 3.1),
    ent(5, -7.0, 0.1),
    {"id": 6, "confidence": 0.5, "grape_pose": pose(), "robot_pose": pose()},  # both zero
    ent(7, -8.0, 0.1),
    ent(8, 20.0, 0.1),  # outside the geofence
]


def tpl(*missions, **kw):
    t = {"missions": list(missions), "question": kw.get("question"), "reason": kw.get("reason")}
    return t


def m(intent, ids=(), rows=(), all_=False, desc=None, home=False):
    return {"intent": intent,
            "targets": {"ids": list(ids), "rows": list(rows), "all": all_, "description": desc},
            "return_home": home}


def entry_ids(res, k=0):
    return [e["id"] for e in res["missions"][k]["entries"]]


class CheckTest(unittest.TestCase):
    def test_schema_error(self):
        r = check({"missions": []}, MAP)
        self.assertEqual(r["status"], "error")
        self.assertEqual(r["missions"], [])
        self.assertTrue(r["message"])

    def test_refuse(self):
        r = check(tpl(m("refuse"), reason="Not allowed."), MAP)
        self.assertEqual((r["status"], r["message"], r["missions"]), ("refuse", "Not allowed.", []))

    def test_clarify(self):
        r = check(tpl(m("clarify"), question="Which row?"), MAP)
        self.assertEqual((r["status"], r["message"], r["missions"]), ("clarify", "Which row?", []))

    def test_no_map_clarifies(self):
        for intent in ("monitor", "spray"):
            r = check(tpl(m(intent, all_=True)), [])
            self.assertEqual(r["status"], "clarify")
            self.assertEqual(r["message"], "There is no map yet. Run mapping first?")

    def test_map_then_monitor_rows_deferred(self):
        r = check(tpl(m("map"), m("monitor", rows=[2])), [])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["missions"][0]["entries"], [])
        self.assertIsNone(r["missions"][1]["entries"])
        self.assertEqual(r["missions"][1]["rows"], [2])

    def test_ids_after_map_are_resolved_on_the_new_map(self):
        # map ids are the numbers on the signs, so a number means the same grape before and after mapping
        r = check(tpl(m("map"), m("monitor", ids=[1, 99])), MAP)
        self.assertEqual(r["status"], "ok")
        self.assertIsNone(r["missions"][1]["entries"])
        self.assertEqual(r["missions"][1]["target"]["ids"], [1, 99])
        self.assertEqual(check(tpl(m("map"), m("spray", ids=[1])), MAP)["status"], "ok")
        r = check(tpl(m("map"), m("spray", ids=[1, 2, 3, 4, 5, 7])), MAP)
        self.assertEqual(r["status"], "confirm")

    def test_appearance_after_map_clarify(self):
        r = check(tpl(m("map"), m("spray", desc="ripe")), MAP)
        self.assertEqual(r["status"], "clarify")

    def test_appearance_with_scores(self):
        s = {0: {1: 0.9, 2: 0.2, 3: 0.7, 4: 0.1, 5: 0.0, 7: 0.0}}
        r = check(tpl(m("monitor", desc="ripe")), MAP, s)
        self.assertEqual((r["status"], sorted(entry_ids(r))), ("ok", [1, 3]))
        r = check(tpl(m("spray", desc="ripe")), MAP, s)
        self.assertEqual(r["status"], "confirm")  # always shown before spraying
        self.assertIn('match "ripe" (grapes', r["message"])
        r = check(tpl(m("spray", desc="blue")), MAP, {0: {1: 0.1}})
        self.assertEqual(r["status"], "clarify")
        self.assertIn('no grape that matches "blue"', r["message"])

    def test_range_side_exclusion(self):
        def t(**kw):
            x = m("monitor")
            x["targets"].update(kw)
            return tpl(x)
        self.assertEqual(sorted(entry_ids(check(t(ranges=[{"from": 4, "to": 2}]), MAP))), [2, 3, 4])
        self.assertEqual(entry_ids(check(t(rows=[2], exclude_ids=[3]), MAP)), [4])
        self.assertEqual(sorted(entry_ids(check(t(all=True, exclude_rows=[1, 3]), MAP))), [3, 4])
        self.assertEqual(sorted(entry_ids(check(t(rows=[1], side="right"), MAP))), [1, 2])
        self.assertEqual(check(t(rows=[1], side="left"), MAP)["status"], "clarify")
        self.assertEqual(entry_ids(check(t(pick={"which": "last", "count": 1}, rows=[2]), MAP)), [4])
        self.assertEqual(entry_ids(check(t(pick={"which": "nearest", "count": 1}), MAP)), [3])
        self.assertEqual(entry_ids(check(t(pick={"which": "nearest", "count": 1}), MAP, None, (-8.0, 1.2))), [7])
        self.assertEqual(check(t(ranges=[{"from": 50, "to": 60}]), MAP)["status"], "clarify")

    def test_unknown_ids_clarify_with_range(self):
        r = check(tpl(m("monitor", ids=[1, 99])), MAP)
        self.assertEqual(r["status"], "clarify")
        self.assertEqual(r["message"], "Grape 99 is not in the map (8 grapes, numbers between 1 and 8; "
                         "nearest: 8).")

    def test_unknown_id_non_contiguous_map(self):
        sparse = [ent(i, -3.0 - 0.01 * i, 6.1) for i in (1, 12, 15, 443)]
        r = check(tpl(m("monitor", ids=[13])), sparse)
        self.assertEqual(r["message"], "Grape 13 is not in the map (4 grapes, numbers between 1 and 443; "
                         "nearest: 12, 15).")
        r = check(tpl(m("monitor", ids=[13, 500, 0])), sparse)
        self.assertEqual(r["message"], "Grapes 13, 500 and 0 are not in the map (4 grapes, numbers between "
                         "1 and 443; nearest to 13: 12, 15; nearest to 500: 443; nearest to 0: 1).")

    def test_skipped_unreachable_and_outside(self):
        r = check(tpl(m("monitor", ids=[6, 8, 1])), MAP)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(entry_ids(r), [1])
        self.assertEqual(r["skipped"], [{"id": 6, "reason": "no usable pose"},
                                        {"id": 8, "reason": "outside the vineyard boundary"}])
        self.assertEqual(r["message"], "Skipping grape 6: no usable pose. "
                         "Skipping grape 8: outside the vineyard boundary.")

    def test_skipped_grouped_by_reason(self):
        bad = MAP + [{"id": 9, "confidence": 0.5, "grape_pose": pose(), "robot_pose": pose()}]
        r = check(tpl(m("monitor", ids=[6, 1, 9])), bad)
        self.assertEqual((r["status"], r["message"]), ("ok", "Skipping grapes 6 and 9: no usable pose."))

    def test_no_skipped_empty_message(self):
        r = check(tpl(m("monitor", ids=[1])), MAP)
        self.assertEqual((r["status"], r["message"], r["skipped"]), ("ok", "", []))

    def test_all_skipped_refuse(self):
        r = check(tpl(m("spray", ids=[6, 8])), MAP)
        self.assertEqual(r["status"], "refuse")
        self.assertEqual(r["missions"], [])
        self.assertEqual(len(r["skipped"]), 2)
        self.assertEqual(r["message"], "None of the selected grapes can be reached (grape 6: no usable "
                         "pose; grape 8: outside the vineyard boundary).")

    def test_description_only_clarify(self):
        r = check(tpl(m("monitor", desc="the red ones")), MAP)
        self.assertEqual(r["status"], "clarify")
        self.assertEqual(r["message"],
                         "I can't pick grapes by appearance without pictures of them; "
                         "give a grape number or a row.")

    def test_spray_over_limit_confirm(self):
        self.assertEqual(MAX_SPRAY_NO_CONFIRM, 5)
        r = check(tpl(m("spray", all_=True)), MAP)  # 6 usable of 8
        self.assertEqual(r["status"], "confirm")
        self.assertEqual(r["message"], "This sprays 6 grapes. Go ahead? Skipping grape 8: outside the "
                         "vineyard boundary. Skipping grape 6: no usable pose.")
        self.assertEqual(len(r["missions"][0]["entries"]), 6)

    def test_spray_at_limit_ok(self):
        r = check(tpl(m("spray", ids=[1, 2, 3, 4, 5])), MAP)
        self.assertEqual(r["status"], "ok")

    def test_no_targets_clarify(self):
        for intent in ("monitor", "spray"):
            r = check(tpl(m(intent)), MAP)
            self.assertEqual(r["status"], "clarify")
            self.assertEqual(r["message"], "Which grapes?")

    def test_rows_without_entries_clarify(self):
        r = check(tpl(m("monitor", rows=[1])), [ent(1, -3.0, 0.1)])
        self.assertEqual(r["status"], "clarify")
        self.assertEqual(r["message"], "No grapes found in the selected rows. Which grapes?")

    def test_spray_total_across_missions(self):
        big = [ent(i, -2.0 - 0.1 * i, 6.1) for i in range(1, 11)]
        r = check(tpl(m("spray", ids=range(1, 8)), m("spray", ids=range(1, 11))), big)
        self.assertEqual(r["status"], "confirm")
        self.assertEqual(r["message"], "This sprays 17 grapes. Go ahead?")
        r = check(tpl(m("spray", ids=[1, 2, 3, 4]), m("spray", ids=[5, 6, 7, 8])), big)
        self.assertEqual(r["status"], "confirm")
        self.assertEqual(r["message"], "This sprays 8 grapes. Go ahead?")

    def test_deferred_spray_confirms(self):
        r = check(tpl(m("map"), m("spray", rows=[2])), [])
        self.assertEqual(r["status"], "confirm")
        self.assertEqual(r["message"], "This sprays every grape mapped in row 2. Go ahead?")
        self.assertIsNone(r["missions"][1]["entries"])
        r = check(tpl(m("map"), m("spray", all_=True)), [])
        self.assertEqual(r["message"], "This sprays every mapped grape. Go ahead?")

    def test_rule_order_across_missions(self):
        r = check(tpl(m("spray", ids=[6, 8]), m("monitor", ids=[99])), MAP)
        self.assertEqual(r["status"], "clarify")
        self.assertIn("99", r["message"])
        r = check(tpl(m("spray", ids=[6, 8]), m("monitor")), MAP)
        self.assertEqual(r["message"], "Which grapes?")

    def test_skipped_deduplicated(self):
        r = check(tpl(m("monitor", ids=[6, 1]), m("spray", ids=[6, 2])), MAP)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["skipped"], [{"id": 6, "reason": "no usable pose"}])
        self.assertEqual(r["message"], "Skipping grape 6: no usable pose.")

    def test_dedupe_ids(self):
        r = check(tpl(m("monitor", ids=[3, 3, 1, 3])), MAP)
        self.assertEqual(entry_ids(r), [3, 1])

    def test_rows_in_driving_order(self):
        r = check(tpl(m("monitor", rows=[2])), MAP)
        self.assertEqual(entry_ids(r), [4, 3])  # x -6 before -5: the robot faces +x on this side
        self.assertEqual(r["missions"][0]["rows"], [2])

    def test_ids_and_rows_union(self):
        r = check(tpl(m("monitor", ids=[4, 1], rows=[2])), MAP)
        self.assertEqual(entry_ids(r), [4, 1, 3])

    def test_go_home_and_stop(self):
        r = check(tpl(m("go_home")), [])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["missions"][0], {"intent": "go_home", "entries": [], "rows": [],
                                            "all": False, "return_home": False})
        self.assertEqual(check(tpl(m("stop")), MAP)["status"], "ok")

    def test_return_home_kept(self):
        r = check(tpl(m("monitor", ids=[1], home=True)), MAP)
        self.assertTrue(r["missions"][0]["return_home"])

    def test_no_mutation(self):
        t, e = tpl(m("monitor", ids=[3, 3], rows=[2])), copy.deepcopy(MAP)
        t0 = copy.deepcopy(t)
        check(t, e)
        self.assertEqual(t, t0)
        self.assertEqual(e, MAP)


if __name__ == "__main__":
    unittest.main()
