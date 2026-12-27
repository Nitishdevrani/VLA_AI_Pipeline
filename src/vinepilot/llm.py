"""Minimal chat client for our vLLM server and, with an API key, for OpenAI. urllib only."""
import json
import socket
import urllib.error
import urllib.parse
import urllib.request


class LLMError(Exception):
    """The planner server could not be reached or answered with an error."""


def _api_error(e, api_key):
    """Short reason from an OpenAI error body, with the key masked."""
    try:
        msg = str(json.loads(e.read().decode("utf-8"))["error"]["message"])
    except Exception:
        return ""
    return ": " + msg.replace(api_key, "<key>")[:300]


def chat(messages, schema, base_url, model, timeout=30.0, api_key=None):
    """POST a chat completion constrained to `schema`; return the raw JSON text of the reply.

    api_key: set for OpenAI. The request then drops the vLLM-only field and the settings
    OpenAI's reasoning models reject (temperature, max_tokens), and the token budget
    leaves room for reasoning tokens.
    """
    u = urllib.parse.urlsplit(base_url)
    if api_key and u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
        raise LLMError("refusing to send an API key without https to %s" % base_url)
    body = {
        "model": model,
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": "mission", "schema": schema}},
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        body["max_completion_tokens"] = 4096
        body["response_format"]["json_schema"]["strict"] = True
        headers["Authorization"] = "Bearer " + api_key
    else:
        body.update({"temperature": 0, "max_tokens": 1024,
                     "chat_template_kwargs": {"enable_thinking": False}})
    url = base_url.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        raise LLMError("planner server at %s returned HTTP %d%s"
                       % (base_url, e.code, _api_error(e, api_key) if api_key else ""))
    except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
        raise LLMError("planner server not reachable at %s: %s" % (base_url, getattr(e, "reason", e)))
    except (ValueError, KeyError, IndexError, TypeError):
        raise LLMError("planner server at %s sent an unexpected reply" % base_url)
    if not isinstance(content, str) or not content.strip():
        raise LLMError("empty reply from planner server")
    return content
