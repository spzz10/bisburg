"""The one model call: llama.cpp's llama-server on the player's own PC (D-owner-2026-12-04-localedit.1).

OpenAI-style /v1/chat/completions on 127.0.0.1, its reply forced into commands.SCHEMA (json_schema), thinking
off, temperature 0. Standard library only. No other model, no account, no key: the app works offline.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from . import prompt
from .commands import SCHEMA

DEFAULT_URL = "http://127.0.0.1:18570"


class ModelError(Exception):
    pass


def ask(request: str, characters: list[dict], selected: str | None, url: str = DEFAULT_URL,
        timeout: float = 120.0) -> tuple[list[dict], dict]:
    """(commands, info) for one request; info has the raw reply, its time and token counts."""
    body = {
        "model": "local",
        "messages": prompt.messages(request, characters, selected),
        "temperature": 0,
        "max_tokens": 600,
        "response_format": {"type": "json_schema", "json_schema": {"name": "commands", "schema": SCHEMA}},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ModelError(f"the model server did not answer: {e}") from e
    text = data["choices"][0]["message"].get("content") or ""
    info = {"raw": text, "seconds": round(time.monotonic() - t0, 2), "usage": data.get("usage", {})}
    try:
        cmds = json.loads(text)["commands"]
    except (ValueError, KeyError, TypeError) as e:
        raise ModelError(f"the model's reply is not the command list: {text[:200]}") from e
    return cmds, info
