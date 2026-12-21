"""Minimal, dependency-free client for a *local* OpenAI-compatible chat endpoint.

Works with llama.cpp `llama-server --jinja`, Ollama (`/v1`), vLLM, LM Studio, ...
Nothing here talks to the public internet: the default URL is loopback, and
`assert_local()` refuses non-loopback hosts unless ACD_ALLOW_REMOTE=1.

Environment variables
---------------------
ACD_LLM_URL    base URL, default http://127.0.0.1:8080/v1
ACD_LLM_MODEL  model name sent in the request (llama-server ignores it)
ACD_LLM_TEMP   sampling temperature, default 0.2
ACD_ALLOW_REMOTE=1  permit a non-loopback endpoint (e.g. a lab GPU server)
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

DEFAULT_URL = "http://127.0.0.1:8080/v1"


def _is_loopback(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        try:
            return ipaddress.ip_address(socket.gethostbyname(host)).is_loopback
        except OSError:
            return False


def assert_local(url: str) -> None:
    host = urllib.parse.urlparse(url).hostname or ""
    if not _is_loopback(host) and os.environ.get("ACD_ALLOW_REMOTE") != "1":
        raise RuntimeError(
            f"Refusing to send design data to non-local endpoint {url!r}. "
            "Set ACD_ALLOW_REMOTE=1 if this is an on-premise server you trust."
        )


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return dict(calls=self.calls, prompt_tokens=self.prompt_tokens,
                    completion_tokens=self.completion_tokens,
                    seconds=round(self.seconds, 2))


@dataclass
class LocalLLM:
    url: str = field(default_factory=lambda: os.environ.get("ACD_LLM_URL", DEFAULT_URL))
    model: str = field(default_factory=lambda: os.environ.get("ACD_LLM_MODEL", "local"))
    temperature: float = field(default_factory=lambda: float(os.environ.get("ACD_LLM_TEMP", "0.2")))
    max_tokens: int = 2048
    timeout: float = 600.0
    usage: Usage = field(default_factory=Usage)

    def __post_init__(self):
        self.url = self.url.rstrip("/")
        assert_local(self.url)

    # ------------------------------------------------------------------ API
    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             temperature: float | None = None, seed: int | None = None,
             response_format: dict | None = None) -> dict:
        """Send a chat request. Returns the assistant message dict
        (keys: role, content, optionally tool_calls)."""
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": self.max_tokens,
        }
        if tools:
            body["tools"] = tools
        if seed is not None:
            body["seed"] = seed
        if response_format is not None:
            body["response_format"] = response_format
        t0 = time.time()
        data = self._post("/chat/completions", body)
        self.usage.calls += 1
        self.usage.seconds += time.time() - t0
        u = data.get("usage") or {}
        self.usage.prompt_tokens += int(u.get("prompt_tokens", 0))
        self.usage.completion_tokens += int(u.get("completion_tokens", 0))
        msg = data["choices"][0]["message"]
        msg.setdefault("content", "")
        if msg["content"] is None:
            msg["content"] = ""
        return msg

    def complete(self, prompt: str, system: str | None = None, **kw) -> str:
        """Convenience: single-turn text completion."""
        msgs = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
        return self.chat(msgs, **kw)["content"]

    def health(self) -> bool:
        base = self.url[:-3] if self.url.endswith("/v1") else self.url
        for path in (base + "/health", self.url + "/models"):
            try:
                with urllib.request.urlopen(path, timeout=5) as r:
                    if r.status == 200:
                        return True
            except (urllib.error.URLError, OSError):
                continue
        return False

    # ------------------------------------------------------------ internals
    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(
            self.url + path, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        last = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:  # server answered: don't retry 4xx
                detail = e.read().decode(errors="replace")[:500]
                if 400 <= e.code < 500:
                    raise RuntimeError(f"LLM HTTP {e.code}: {detail}") from e
                last = e
            except (urllib.error.URLError, OSError) as e:
                last = e
            time.sleep(2 * (attempt + 1))
        raise RuntimeError(
            f"Cannot reach local LLM at {self.url} ({last}). "
            "Start it with: bash setup/start_llm.sh") from last


def extract_json(text: str):
    """Pull the first JSON object/array out of an LLM reply (tolerates ```json fences)."""
    s = text.strip()
    if "```" in s:
        parts = s.split("```")
        for p in parts[1::2]:
            p = p[4:] if p.startswith("json") else p
            try:
                return json.loads(p.strip())
            except json.JSONDecodeError:
                pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        i = s.find(open_c)
        while i != -1:
            depth = 0
            for j in range(i, len(s)):
                if s[j] == open_c:
                    depth += 1
                elif s[j] == close_c:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(s[i:j + 1])
                        except json.JSONDecodeError:
                            break
            i = s.find(open_c, i + 1)
    raise ValueError(f"No JSON found in: {text[:200]!r}")
