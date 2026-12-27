"""The extended instruction set: valid, no prompt sentence reused, statuses agree with the plan checks."""
import json
import os
import unittest

from vinepilot.checks import check
from vinepilot.prompt import EXAMPLES
from vinepilot.schema import validate_template

FILE = os.path.join(os.path.dirname(__file__), "..", "..", "eval", "planner_instructions_ext.jsonl")
Y = (6.1, 4.9, 3.1, 1.9, 0.1, -1.1)


def vineyard():
    """270 grapes numbered as in the simulator: 45 per side."""
    out = []
    for i in range(270):
        s, k = divmod(i, 45)
        x = -2.7 - 0.225 * (k if s % 2 == 0 else 44 - k)
        out.append({"id": i + 1, "grape_pose": {"position": {"x": x, "y": Y[s], "z": 1.0}}, "robot_pose": {}})
    return out


class ExtendedSet(unittest.TestCase):
    def test_gold(self):
        entries, used = vineyard(), {e[0].lower() for e in EXAMPLES}
        for line in open(FILE):
            g = json.loads(line)
            self.assertNotIn(g["text"].lower(), used)
            ms, scores = [], {}
            for k, m in enumerate(g["gold"]["missions"]):
                t = {x: v for x, v in m.items() if x not in ("intent", "return_home")}
                if t["description"]:
                    t["description"], scores[k] = "x", {e["id"]: 0.9 for e in entries}
                else:
                    t["description"] = None
                ms.append({"intent": m["intent"], "targets": t, "return_home": m["return_home"]})
            tpl = {"missions": ms, "question": None, "reason": None}
            self.assertEqual(validate_template(tpl), [], g["id"])
            self.assertEqual(check(tpl, entries, scores)["status"], g["gold"]["status"], g["id"])


if __name__ == "__main__":
    unittest.main()
