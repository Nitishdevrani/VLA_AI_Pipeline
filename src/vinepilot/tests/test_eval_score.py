import json
import os
import re
import unittest

from eval.run_planner_eval import score, load_gold
from vinepilot.checks import check
from vinepilot.prompt import EXAMPLES
from vinepilot.vineyard import load_map

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "..")
GOLD = os.path.join(ROOT, "src", "eval", "planner_instructions.jsonl")
MAP = os.path.join(ROOT, "results", "20261124_0209_laptop_map", "test_mapping.json")


def gm(intent, ids=(), rows=(), all_=False):
    return {"intent": intent, "ids": list(ids), "rows": list(rows), "all": all_, "return_home": True}


def tm(intent, ids=(), rows=(), all_=False, home=True):
    return {"intent": intent, "targets": {"ids": list(ids), "rows": list(rows), "all": all_,
                                          "description": None}, "return_home": home}


def line(i, group, text, missions, status="ok", cat="monitor_rows", split="dev"):
    return {"id": i, "group": group, "split": split, "category": cat, "text": text,
            "gold": {"missions": missions, "status": status}}


def pred(missions, status="ok", lat=1.0):
    return {"template": {"missions": missions, "question": None, "reason": None},
            "status": status, "latency_s": lat}


class ScoreCase(unittest.TestCase):
    def setUp(self):
        self.gold = [line("a_1", "a", "photo row 1", [gm("monitor", rows=[1])]),
                     line("a_2", "a", "photo row 2", [gm("monitor", rows=[2])])]

    def test_one_right_one_wrong_row(self):
        preds = {"a_1": pred([tm("monitor", rows=[1])]), "a_2": pred([tm("monitor", rows=[3])], lat=3.0)}
        s = score(self.gold, preds)
        self.assertEqual(s["kpi1_intent_acc"], 0.5)
        self.assertEqual([f["id"] for f in s["failures"]], ["a_2"])
        self.assertEqual(s["kpi3_group_all_correct"], 0.0)
        self.assertEqual(s["kpi3_mean_variant_acc"], 0.5)
        self.assertEqual(s["status_acc"], 1.0)
        self.assertEqual(s["latency_median_s"], 2.0)
        self.assertEqual(s["per_category"]["monitor_rows"]["acc"], 0.5)

    def test_sets_ignore_order_but_missions_do_not(self):
        g = [line("b_1", "b", "x", [gm("spray", ids=[1, 2]), gm("map")])]
        ok = score(g, {"b_1": pred([tm("spray", ids=[2, 1]), tm("map")])})
        bad = score(g, {"b_1": pred([tm("map"), tm("spray", ids=[1, 2])])})
        self.assertEqual(ok["kpi1_intent_acc"], 1.0)
        self.assertEqual(bad["kpi1_intent_acc"], 0.0)

    def test_clarify_compares_intent_only_and_error_is_wrong(self):
        g = [line("c_1", "c", "x", [gm("clarify")], "clarify", "clarify"),
             line("c_2", "c", "y", [gm("clarify")], "clarify", "clarify")]
        preds = {"c_1": pred([tm("clarify", home=False)], "clarify"),
                 "c_2": {"template": None, "status": "error", "latency_s": 9.0}}
        s = score(g, preds)
        self.assertEqual(s["kpi1_intent_acc"], 0.5)
        self.assertEqual(s["status_acc"], 0.5)
        self.assertEqual([f["id"] for f in s["failures"]], ["c_2"])

    def test_status_acc_and_missing_prediction(self):
        preds = {"a_1": pred([tm("monitor", rows=[1])], "clarify")}
        s = score(self.gold, preds)
        self.assertEqual(s["status_acc"], 0.0)
        self.assertEqual(s["kpi1_intent_acc"], 0.5)


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


class GoldSetCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gold = load_gold(GOLD)
        cls.entries = load_map(MAP)

    def test_shape(self):
        for g in self.gold:
            self.assertEqual(g["source"], "claude-draft")
            self.assertIn(g["split"], ("dev", "test"))
        groups = {}
        for g in self.gold:
            groups.setdefault(g["group"], []).append(g)
        for name, ls in groups.items():
            self.assertTrue(3 <= len(ls) <= 5, name)
            self.assertEqual(len({l["split"] for l in ls}), 1, name)
        self.assertEqual(len({g["id"] for g in self.gold}), len(self.gold))
        self.assertEqual(len({norm(g["text"]) for g in self.gold}), len(self.gold))

    def test_each_category_in_both_splits(self):
        cats = {}
        for g in self.gold:
            cats.setdefault(g["category"], set()).add(g["split"])
        self.assertEqual(len(cats), 12)
        for c, s in cats.items():
            self.assertEqual(s, {"dev", "test"}, c)

    def test_no_example_sentence_reused(self):
        ex = {norm(e[0]) for e in EXAMPLES}
        for g in self.gold:
            self.assertNotIn(norm(g["text"]), ex)

    def test_gold_ids_exist_unless_unknown_case(self):
        known = {e["id"] for e in self.entries}
        for g in self.gold:
            for m in g["gold"]["missions"]:
                if g["category"] == "clarify" and g["group"] in ("clar_a", "clar_b", "clar_g"):
                    self.assertTrue(set(m["ids"]).isdisjoint(known), g["id"])
                else:
                    self.assertTrue(set(m["ids"]) <= known, g["id"])

    def test_gold_status_matches_checks(self):
        """Feed the gold missions through the real checker: its status must equal the gold status."""
        for g in self.gold:
            gm_ = g["gold"]["missions"]
            if gm_[0]["intent"] in ("clarify", "refuse"):
                continue
            missions = [{"intent": m["intent"], "targets": {"ids": m["ids"], "rows": m["rows"], "all": m["all"],
                                                            "description": "x" if g["group"] in ("clar_c", "clar_d") else None},
                         "return_home": m["return_home"]} for m in gm_]
            res = check({"missions": missions, "question": None, "reason": None}, self.entries)
            self.assertEqual(res["status"], g["gold"]["status"], g["id"])
