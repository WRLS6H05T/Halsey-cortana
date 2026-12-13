"""The brain: Halsey's model server on this PC.

Ollama runs on the same computer. No cloud and no key. This file is the
small link to it, so Cortana needs nothing from Halsey's own code.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

CHAT_MODEL = "qwen2.5:3b-instruct"   # small and fast for talk
DEEP_MODEL = "qwen2.5:7b-instruct"   # a hard question
CODE_MODEL = "qwen2.5-coder:7b"      # writes code

DEEP_ASK = re.compile(
    r"\b(?:think (?:hard|carefully|again)|take your time|in detail|"
    r"step by step|analy[sz]e|compare|prove|work (?:it )?out|solve|"
    r"make a plan|plan (?:for|out))\b", re.I)
CODE_ASK = re.compile(
    r"\b(?:code|script|program|function|sketch|python|arduino|c\+\+|ino)\b",
    re.I)


class BrainError(RuntimeError):
    """A model server problem the owner can act on."""


def base_url():
    """The server address. CORTANA_URL may point at another PC."""
    url = (os.environ.get("CORTANA_URL") or "http://127.0.0.1:11434").strip()
    if not url.startswith("http"):
        url = "http://" + url
    return url.rstrip("/")


def _setting(name, default):
    return (os.environ.get(name) or default).strip()


def chat_model():
    return _setting("CORTANA_CHAT_MODEL", CHAT_MODEL)


def deep_model():
    return _setting("CORTANA_DEEP_MODEL", DEEP_MODEL)


def code_model():
    return _setting("CORTANA_CODE_MODEL", CODE_MODEL)


def list_models():
    """The names of the models on the server."""
    req = urllib.request.Request(base_url() + "/api/tags",
                                 headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.URLError as exc:
        raise BrainError(
            "The model server is not running. Start Ollama on this PC."
        ) from exc
    return [m.get("name", "?") for m in data.get("models", [])]


def _same(left, right):
    """True when two model names point at the same model."""
    def base(name):
        return str(name).split(":")[0].strip().lower()
    return base(left) == base(right)


def has_model(name):
    """True when this model is on the server. A bad server means no."""
    try:
        return any(_same(n, name) for n in list_models())
    except BrainError:
        return False


def pick_model(text):
    """The model for this request, its token cap and its keep time.

    Code goes to the coder. A hard question goes to the big model. A normal
    reply stays on the small fast one. A model that is not there is skipped,
    so the answer still starts.
    """
    if CODE_ASK.search(text) and has_model(code_model()):
        return code_model(), 400, "10m"
    if DEEP_ASK.search(text) and has_model(deep_model()):
        return deep_model(), 400, "10m"
    return chat_model(), 62, "30m"


def chat(messages, model=None, temperature=0.6, num_predict=80,
         keep_alive="30m", num_ctx=2048):
    """Send the chat to the model and yield the answer in pieces."""
    payload = {
        "model": model or chat_model(),
        "messages": messages,
        "stream": True,
        "keep_alive": keep_alive,
        "options": {
            "temperature": temperature,
            "num_predict": num_predict,
            "num_thread": max(4, os.cpu_count() or 4),
            "num_ctx": num_ctx,
        },
    }
    req = urllib.request.Request(
        base_url() + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=900) as resp:
            for raw in resp:
                line = raw.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if data.get("error"):
                    raise BrainError(str(data["error"]))
                piece = (data.get("message") or {}).get("content") or ""
                if piece:
                    yield piece
                if data.get("done"):
                    return
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        hint = ""
        if exc.code == 404:
            hint = "\nThe model is not on the PC. Run: ollama pull " + str(
                model or chat_model())
        raise BrainError("HTTP %d from the model server.%s\n%s"
                         % (exc.code, hint, body)) from exc
    except urllib.error.URLError as exc:
        raise BrainError("Cannot reach the model server. Start Ollama on "
                         "this PC.") from exc


def speakable(text):
    """Cut an answer short at its last full sentence."""
    body = str(text or "").strip()
    if not body or body[-1] in ".!?\"')]}":
        return body
    cut = max(body.rfind("."), body.rfind("!"), body.rfind("?"))
    return body[:cut + 1] if cut >= 15 else body
