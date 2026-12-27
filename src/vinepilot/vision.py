"""Pick grapes by appearance: a vision-language model looks at the picture of every candidate grape.

The mapping stage saves one picture per grape (<folder>/grape_<id>.jpg, mapping/build_map.py). For "spray the loose
bunches in row 2" each candidate's picture goes to the model with one yes/no question; the probability of "yes" is the
grape's score. One short request per grape, many at a time. Standard library only, Python 3.8 compatible.
"""
import base64
import json
import math
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor

QUESTION = ("This is a photo of one grape bunch in a vineyard. An operator wants to pick out: \"%s\".\n"
            "Judge only what the photo shows. Does this bunch fit the operator's words? Answer Yes or No.")
WORKERS = 32
PICTURES = "grape_pictures"  # folder beside the map file, one grape_<id>.jpg per grape


class VisionError(Exception):
    """No pictures, or the model did not answer."""


def picture_path(folder, grape_id):
    return os.path.join(folder, "grape_%d.jpg" % grape_id)


def yes_probability(top):
    """P(yes) from the first token's alternatives [{token, logprob}], normalised over yes and no."""
    p = {"yes": 0.0, "no": 0.0}
    for t in top:
        w = t["token"].strip().lower()
        if w in p:
            p[w] += math.exp(t["logprob"])
    s = p["yes"] + p["no"]
    if not s:
        raise VisionError("the model answered neither yes nor no")
    return p["yes"] / s


def ask(picture, description, base_url, model, timeout=30.0):
    with open(picture, "rb") as f:
        data = base64.b64encode(f.read()).decode()
    body = {"model": model, "temperature": 0, "max_tokens": 1, "logprobs": True, "top_logprobs": 20,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}},
                {"type": "text", "text": QUESTION % description}]}]}
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode())
    return yes_probability(out["choices"][0]["logprobs"]["content"][0]["top_logprobs"])


def score(ids, description, folder, base_url, model, ask=ask):
    """{grape id: P(the grape fits the description)} for the ids that have a picture. VisionError if none has one or
    a request fails: a partial answer could silently leave grapes out."""
    have = [i for i in ids if folder and os.path.exists(picture_path(folder, i))]
    if not have:
        raise VisionError("no pictures of these grapes")

    def one(i):
        return i, ask(picture_path(folder, i), description, base_url, model)
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            return dict(ex.map(one, have))
    except VisionError:
        raise
    except Exception as e:
        raise VisionError("%s: %s" % (type(e).__name__, e))
