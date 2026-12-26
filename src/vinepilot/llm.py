"""Minimal OpenAI-compatible chat client (vLLM) using urllib only."""
import json
import socket
import urllib.error
import urllib.request


class LLMError(Exception):
    """The planner server could not be reached or answered with an error."""


def chat(messages, schema, base_url, model, timeout=30.0):
    """POST a chat completion constrained to `schema`; return the raw JSON text of the reply."""
    body = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 512,
        "response_format": {"type": "json_schema", "json_schema": {"name": "mission", "schema": schema}},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    url = base_url.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        raise LLMError("planner server at %s returned HTTP %d" % (base_url, e.code))
    except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
        raise LLMError("planner server not reachable at %s: %s" % (base_url, getattr(e, "reason", e)))
    except (ValueError, KeyError, IndexError, TypeError):
        raise LLMError("planner server at %s sent an unexpected reply" % base_url)
    if not isinstance(content, str) or not content.strip():
        raise LLMError("empty reply from planner server")
    return content
