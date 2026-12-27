import json
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from vinepilot import llm, planner, prompt
from vinepilot.schema import TEMPLATE_SCHEMA, validate_template
from vinepilot.tests.test_checks import MAP, m, tpl

SPRAY_12 = tpl(m("spray", ids=[1], home=True))


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.server.requests.append((self.path, json.loads(self.rfile.read(n))))
        self.server.auth.append(self.headers.get("Authorization"))
        code, body = self.server.reply
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def completion(content):
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class StubCase(unittest.TestCase):
    def setUp(self):
        self.srv = HTTPServer(("127.0.0.1", 0), _Handler)
        self.srv.requests, self.srv.auth, self.srv.reply = [], [], (200, completion("{}"))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/v1" % self.srv.server_port

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def reply(self, content, code=200):
        self.srv.reply = (code, completion(content) if code == 200 else content)


class TestPlanner(StubCase):
    def test_valid_spray_is_ok(self):
        self.reply(json.dumps(SPRAY_12))
        r = planner.plan("spray grape 1", MAP, self.url, "qwen3.5-9b")
        self.assertEqual(r["status"], "ok", r["message"])
        self.assertEqual(r["plan"]["steps"][0], {"op": "perception", "mode": "navigation"})
        self.assertEqual(r["template"], SPRAY_12)
        self.assertGreater(r["latency_s"], 0)
        self.assertEqual(r["instruction"], "spray grape 1")

    def test_request_body(self):
        self.reply(json.dumps(SPRAY_12))
        planner.plan("spray grape 1", MAP, self.url, "qwen3.5-9b")
        path, body = self.srv.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(body["model"], "qwen3.5-9b")
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(body["max_tokens"], 1024)
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(body["response_format"],
                         {"type": "json_schema", "json_schema": {"name": "mission", "schema": TEMPLATE_SCHEMA}})
        self.assertEqual(body["messages"][-1]["role"], "user")
        self.assertIn("spray grape 1", body["messages"][-1]["content"])

    def test_truncated_json_is_error(self):
        self.reply('{"missions": [')
        r = planner.plan("spray grape 1", MAP, self.url, "m")
        self.assertEqual(r["status"], "error")
        self.assertGreater(r["latency_s"], 0)

    def test_unexpected_shape_is_error(self):
        self.srv.reply = (200, {"nope": 1})
        self.assertEqual(planner.plan("x", MAP, self.url, "m")["status"], "error")

    def test_non_object_json_is_error(self):
        self.reply("[1, 2]")
        self.assertEqual(planner.plan("x", MAP, self.url, "m")["status"], "error")

    def test_http_error_is_error(self):
        self.reply("boom", code=500)
        r = planner.plan("x", MAP, self.url, "m")
        self.assertEqual(r["status"], "error")
        self.assertIn("500", r["message"])

    def test_server_down(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        r = planner.plan("x", MAP, "http://127.0.0.1:%d/v1" % port, "m")
        self.assertEqual(r["status"], "error")
        self.assertIn("planner server", r["message"])
        self.assertGreater(r["latency_s"], 0)

    def test_check_still_applies(self):
        self.reply(json.dumps(tpl(m("spray", ids=[99]))))
        r = planner.plan("spray grape 99", MAP, self.url, "m")
        self.assertEqual(r["status"], "clarify")
        self.assertIsNone(r["plan"])

    def test_empty_map_context(self):
        self.reply(json.dumps(tpl(m("map", home=True))))
        r = planner.plan("map it", [], self.url, "m")
        self.assertEqual(r["status"], "ok")
        self.assertIn("no map", self.srv.requests[0][1]["messages"][-1]["content"].lower())


class TestCli(StubCase):
    def test_plain_output_names_skipped_grapes(self):
        import contextlib
        import io
        import os
        import tempfile
        from vinepilot.__main__ import main
        with tempfile.TemporaryDirectory() as d:
            mp = os.path.join(d, "map.json")
            with open(mp, "w") as f:
                json.dump(MAP, f)
            self.reply(json.dumps(tpl(m("monitor", ids=[6, 1]))))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["look at grapes 6 and 1", "--map", mp, "--url", self.url])
        text = out.getvalue()
        self.assertIn("status: ok", text)
        self.assertIn("message: Skipping grape 6: no usable pose.", text)
        self.assertIn("skipped: grape 6 (no usable pose)", text)
        self.assertIn("summary: Photograph grape 1.", text)


class TestChat(StubCase):
    def test_returns_content(self):
        self.reply('{"a": 1}')
        self.assertEqual(llm.chat([{"role": "user", "content": "hi"}], {}, self.url, "m"), '{"a": 1}')

    def test_trailing_slash_in_url(self):
        self.reply("{}")
        llm.chat([], {}, self.url + "/", "m")
        self.assertEqual(self.srv.requests[0][0], "/v1/chat/completions")


class TestHosted(StubCase):
    """With an API key the request must fit OpenAI's API; without one it stays the vLLM request."""

    def test_no_key_sends_vllm_request(self):
        self.reply("{}")
        llm.chat([], {}, self.url, "m")
        body = self.srv.requests[0][1]
        self.assertIsNone(self.srv.auth[0])
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual((body["temperature"], body["max_tokens"]), (0, 1024))

    def test_key_sends_openai_request(self):
        self.reply(json.dumps(SPRAY_12))
        r = planner.plan("spray grape 1", MAP, self.url, "m", api_key="sk-test")
        self.assertEqual(r["status"], "ok")
        body = self.srv.requests[0][1]
        self.assertEqual(self.srv.auth[0], "Bearer sk-test")
        for k in ("chat_template_kwargs", "max_tokens", "temperature"):
            self.assertNotIn(k, body)
        self.assertGreater(body["max_completion_tokens"], 512)
        self.assertTrue(body["response_format"]["json_schema"]["strict"])

    def test_key_never_goes_over_plain_http(self):
        with self.assertRaises(llm.LLMError) as c:
            llm.chat([], {}, "http://example.invalid/v1", "m", api_key="sk-test")
        self.assertIn("https", str(c.exception))
        self.assertNotIn("sk-test", str(c.exception))

    def test_error_reason_shown_without_key(self):
        self.srv.reply = (400, {"error": {"message": "bad key sk-test given"}})
        with self.assertRaises(llm.LLMError) as c:
            llm.chat([], {}, self.url, "m", api_key="sk-test")
        self.assertIn("bad key", str(c.exception))
        self.assertNotIn("sk-test", str(c.exception))


class TestEmptyReply(StubCase):
    def test_null_content_is_error(self):
        self.srv.reply = (200, {"choices": [{"message": {"content": None}, "finish_reason": "length"}]})
        with self.assertRaises(llm.LLMError):
            llm.chat([], {}, self.url, "m")
        r = planner.plan("x", MAP, self.url, "m")
        self.assertEqual(r["status"], "error")
        self.assertIn("empty reply", r["message"])


class TestPrompt(unittest.TestCase):
    CTX = {"n_entries": 7, "id_min": 1, "id_max": 7, "has_map": True}

    def test_examples_are_valid_and_cover_everything(self):
        self.assertEqual(len(prompt.EXAMPLES), 16)
        intents = set()
        for text, tpl_, ctx in prompt.EXAMPLES:
            self.assertEqual(validate_template(tpl_), [], text)
            intents.update(x["intent"] for x in tpl_["missions"])
            for mi in tpl_["missions"]:
                for i in mi["targets"]["ids"]:
                    self.assertTrue(ctx["id_min"] <= i <= ctx["id_max"], text)
        self.assertEqual(intents, {"map", "monitor", "spray", "go_home", "stop", "clarify", "refuse"})
        self.assertTrue(any(len(e[1]["missions"]) > 1 for e in prompt.EXAMPLES))

    def test_messages_structure(self):
        msgs = prompt.build_messages("spray grape 3", self.CTX)
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual(msgs[-1]["role"], "user")
        self.assertIn("spray grape 3", msgs[-1]["content"])
        self.assertIn("1", msgs[-1]["content"])
        for x in msgs:
            self.assertIsInstance(x["content"], str)
        # few-shot turns alternate user/assistant and the assistant turns are JSON
        for x in msgs:
            if x["role"] == "assistant":
                json.loads(x["content"])

    def test_no_map_context(self):
        msgs = prompt.build_messages("x", {"n_entries": 0, "id_min": None, "id_max": None, "has_map": False})
        self.assertIn("no map", msgs[-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
