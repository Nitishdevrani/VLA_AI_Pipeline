import copy
import json
import unittest

from vinepilot.schema import INTENTS, TEMPLATE_SCHEMA, validate_template


def mission(intent="spray", **targets):
    t = {"ids": [], "rows": [], "all": False, "description": None}
    t.update(targets)
    return {"intent": intent, "targets": t, "return_home": True}


def template(missions=None, question=None, reason=None):
    return {"missions": missions if missions is not None else [mission(ids=[12])],
            "question": question, "reason": reason}


class SchemaTest(unittest.TestCase):
    def test_intents(self):
        self.assertEqual(INTENTS, ("map", "monitor", "spray", "go_home", "stop", "clarify", "refuse"))

    def test_schema_is_json_serialisable_and_strict(self):
        json.dumps(TEMPLATE_SCHEMA)
        self.assertFalse(TEMPLATE_SCHEMA["additionalProperties"])
        self.assertEqual(sorted(TEMPLATE_SCHEMA["required"]), ["missions", "question", "reason"])
        m = TEMPLATE_SCHEMA["properties"]["missions"]
        self.assertEqual((m["minItems"], m["maxItems"]), (1, 6))
        self.assertEqual(m["items"]["properties"]["intent"]["enum"], list(INTENTS))
        self.assertFalse(m["items"]["additionalProperties"])
        self.assertFalse(m["items"]["properties"]["targets"]["additionalProperties"])

    def test_valid_spray(self):
        self.assertEqual(validate_template(template()), [])

    def test_valid_all_and_description(self):
        t = template([mission("map", all=True, description="the whole vineyard"), mission("go_home")])
        self.assertEqual(validate_template(t), [])

    def test_valid_clarify_and_refuse(self):
        self.assertEqual(validate_template(template([mission("clarify")], question="Which row?")), [])
        self.assertEqual(validate_template(template([mission("refuse")], reason="unsafe")), [])

    def has(self, t, word):
        errs = validate_template(t)
        self.assertTrue(errs)
        self.assertTrue(any(word in e for e in errs), errs)

    def test_unknown_intent(self):
        self.has(template([mission("dance")]), "intent")

    def test_row_out_of_range(self):
        self.has(template([mission(rows=[4])]), "rows")

    def test_rows_zero_and_bool(self):
        self.has(template([mission(rows=[0])]), "rows")
        self.has(template([mission(ids=[True])]), "ids")

    def test_extra_keys(self):
        t = template()
        t["extra"] = 1
        self.has(t, "extra")
        t = template()
        t["missions"][0]["targets"]["foo"] = 1
        self.has(t, "foo")

    def test_missing_key(self):
        t = template()
        del t["question"]
        self.has(t, "question")

    def test_mission_count(self):
        self.has(template([mission()] * 7), "missions")
        self.has(template([]), "missions")

    def test_clarify_without_question(self):
        self.has(template([mission("clarify")]), "question")

    def test_refuse_without_reason(self):
        self.has(template([mission("refuse")]), "reason")

    def test_refuse_mixed(self):
        self.has(template([mission("map"), mission("refuse")], reason="x"), "refuse")
        self.has(template([mission("clarify"), mission("map")], question="x"), "clarify")

    def test_question_reason_only_with_intent(self):
        self.has(template(question="hm"), "question")
        self.has(template(reason="no"), "reason")

    def test_wrong_types(self):
        self.has(template([mission(all="yes")]), "all")
        self.has(template([mission(description=5)]), "description")
        t = template()
        t["missions"][0]["return_home"] = 1
        self.has(t, "return_home")
        self.assertTrue(validate_template([]))

    def test_does_not_mutate(self):
        t = template()
        c = copy.deepcopy(t)
        validate_template(t)
        self.assertEqual(t, c)


if __name__ == "__main__":
    unittest.main()
