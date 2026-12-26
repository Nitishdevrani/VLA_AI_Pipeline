import copy
import unittest

from vinepilot.compile import compile_plan


def pose(x=0.0, y=0.0, qz=0.0, qw=0.0):
    return {"position": {"x": x, "y": y, "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": qz, "w": qw}}


def ent(i, x, y):
    return {"id": i, "confidence": 0.9, "grape_pose": pose(x, y, 0.0, 1.0),
            "robot_pose": pose()}


def mission(intent, entries=(), rows=(), all_=False, home=False):
    return {"intent": intent, "entries": None if entries is None else list(entries),
            "rows": list(rows), "all": all_, "return_home": home}


def ops(plan):
    out = []
    for s in plan["steps"]:
        o = s["op"]
        if o in ("perception",):
            out.append((o, s["mode"]))
        elif o == "routine":
            out.append((o, s["name"]))
        elif o in ("goal", "capture"):
            out.append((o, s["grape_id"]))
        elif o == "resolve_and_run":
            out.append((o, s["action"], s["rows"]))
        else:
            out.append((o,))
    return out


class CompileTest(unittest.TestCase):
    def find(self, plan, op):
        return next(s for s in plan["steps"] if s["op"] == op)

    def test_map(self):
        p = compile_plan([mission("map", home=True)])
        self.assertEqual(ops(p), [("perception", "mapping"), ("routine", "HOMING"),
                                  ("routine", "MAP"), ("store_map",), ("routine", "BASE_HOME")])

    def test_spray_one(self):
        p = compile_plan([mission("spray", [ent(12, -3.0, 6.1)], home=True)])
        self.assertEqual(ops(p), [("perception", "navigation"), ("goal", 12), ("routine", "NAV"),
                                  ("routine", "SPRAY"), ("capture", 12), ("routine", "BASE_HOME")])
        goal = self.find(p, "goal")
        self.assertEqual(goal["qz"], 0.0)
        self.assertEqual(goal["qw"], 1.0)
        self.assertEqual(set(goal), {"op", "grape_id", "x", "y", "qz", "qw"})
        self.assertEqual(goal["x"], -3.0)
        self.assertEqual(goal["y"], round(6.1 + 0.97, 4))
        self.assertEqual(self.find(p, "capture")["action"], "SPRAY")
        self.assertIn("grape 12", p["summary"])
        self.assertIn("spray", p["summary"])

    def test_monitor_two_no_home(self):
        p = compile_plan([mission("monitor", [ent(3, -5.0, 3.1), ent(7, -8.0, 0.1)])])
        names = ops(p)
        self.assertEqual(sum(1 for o in names if o[0] == "perception"), 1)
        self.assertNotIn(("routine", "BASE_HOME"), names)
        self.assertEqual([o for o in names if o[0] == "capture"], [("capture", 3), ("capture", 7)])
        self.assertIn(("routine", "APPROACH"), names)
        self.assertEqual(self.find(p, "capture")["action"], "APPROACH")

    def test_map_then_monitor_row(self):
        p = compile_plan([mission("map"), mission("monitor", None, rows=[2], home=True)])
        self.assertEqual(ops(p), [("perception", "mapping"), ("routine", "HOMING"),
                                  ("routine", "MAP"), ("store_map",), ("perception", "navigation"),
                                  ("resolve_and_run", "APPROACH", [2]), ("routine", "BASE_HOME")])
        self.assertEqual(self.find(p, "resolve_and_run")["all"], False)

    def test_no_repeat_perception_across_missions(self):
        p = compile_plan([mission("monitor", [ent(3, -5.0, 3.1)]),
                          mission("spray", [ent(4, -6.0, 3.1)])])
        self.assertEqual(sum(1 for o in ops(p) if o[0] == "perception"), 1)

    def test_go_home_and_stop(self):
        p = compile_plan([mission("go_home")])
        self.assertEqual(ops(p), [("routine", "BASE_HOME")])
        self.assertEqual(compile_plan([mission("stop")])["steps"],
                         [{"op": "stop", "exit_routine": False}])
        self.assertEqual(compile_plan([mission("stop")], robot_busy=True)["steps"],
                         [{"op": "stop", "exit_routine": True}])

    def test_unposable_entry_skipped(self):
        bad = {"id": 6, "grape_pose": pose(), "robot_pose": pose()}
        p = compile_plan([mission("monitor", [bad])])
        self.assertEqual([s for s in p["steps"] if s["op"] in ("goal", "capture")], [])

    def test_empty_spray_does_not_crash(self):
        p = compile_plan([mission("spray", [], home=True)])
        self.assertEqual(ops(p), [("routine", "BASE_HOME")])
        self.assertEqual(p["summary"], "No reachable grapes to spray; return to base.")

    def test_unposable_summary_and_mode_unchanged(self):
        bad = {"id": 6, "grape_pose": pose(), "robot_pose": pose()}
        p = compile_plan([mission("spray", [bad]), mission("monitor", [ent(3, -5.0, 3.1)])])
        self.assertEqual(ops(p)[0], ("perception", "navigation"))
        self.assertEqual(sum(1 for o in ops(p) if o[0] == "perception"), 1)
        self.assertEqual(p["summary"], "No reachable grapes to spray. Then photograph grape 3.")
        self.assertEqual(compile_plan([mission("spray", [bad])])["steps"], [])

    def test_deferred_spray_all(self):
        p = compile_plan([mission("map"), mission("spray", None, all_=True)])
        self.assertEqual(ops(p)[-2:], [("perception", "navigation"), ("resolve_and_run", "SPRAY", [])])
        self.assertTrue(self.find(p, "resolve_and_run")["all"])
        self.assertEqual(p["summary"], "Map the vineyard. Then spray every mapped grape.")

    def test_does_not_mutate(self):
        ms = [mission("spray", [ent(12, -3.0, 6.1)], home=True)]
        before = copy.deepcopy(ms)
        compile_plan(ms)
        self.assertEqual(ms, before)

    def test_summary(self):
        p = compile_plan([mission("map", home=True), mission("monitor", None, rows=[2])])
        self.assertEqual(p["summary"], "Map the vineyard and return to base. "
                         "Then photograph every grape mapped in row 2.")
        p = compile_plan([mission("monitor", [ent(3, -5.0, 3.1), ent(7, -8.0, 0.1),
                                              ent(9, -5.0, 0.1)])])
        self.assertEqual(p["summary"], "Photograph grapes 3, 7 and 9.")


if __name__ == "__main__":
    unittest.main()
