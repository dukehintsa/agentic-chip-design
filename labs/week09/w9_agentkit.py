"""Small helpers that make `acd.Agent` practical with a 4B local model (Weeks 9 and 10).

* `WindowedLLM` keeps the prompt small: system + goal + the last `keep` messages (cut at an assistant
  turn so tool-call / tool-result pairs stay intact). It also pins a sampling seed and temperature.
* `ScriptedLLM` replays canned assistant messages: used by the pytest suite so the agent loop is
  tested without any LLM.
* `tool_call()` builds an OpenAI-style tool call message (for scripts and tests).
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field

from acd.llm import Usage

_ids = itertools.count(1)


def tool_call(name: str, **args) -> dict:
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": f"call_{next(_ids)}", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


def final(text: str) -> dict:
    return {"role": "assistant", "content": "FINAL: " + text}


@dataclass
class ScriptedLLM:
    """A fake LLM: returns the next message of `script` on every chat() call."""
    script: list
    usage: Usage = field(default_factory=Usage)
    seen: list = field(default_factory=list)

    def chat(self, messages, tools=None, **kw):
        self.seen.append(len(messages))
        self.usage.calls += 1
        if not self.script:
            return final("script exhausted")
        return dict(self.script.pop(0))


class RetryLLM:
    """Wraps an LLM client and waits out a temporarily unreachable server (connection refused, 503)
    instead of failing the agent. A shared server that restarts mid-run is an infrastructure fault,
    not a model failure, and must not be counted as one. `waits` counts the retries."""

    def __init__(self, llm, tries: int = 60, wait_s: float = 15.0):
        self.llm, self.tries, self.wait_s, self.waits = llm, tries, wait_s, 0

    def __getattr__(self, name):
        return getattr(self.llm, name)

    def chat(self, *args, **kwargs):
        import time
        for k in range(self.tries):
            try:
                return self.llm.chat(*args, **kwargs)
            except RuntimeError as e:
                if "Cannot reach" not in str(e) or k == self.tries - 1:
                    raise
                self.waits += 1
                time.sleep(self.wait_s)


@dataclass
class WindowedLLM:
    llm: object
    keep: int = 14
    seed: int | None = None
    temperature: float | None = None
    max_seen: int = 0

    @property
    def usage(self):
        return self.llm.usage

    def chat(self, messages, tools=None, **kw):
        k = next((i for i, m in enumerate(messages) if m["role"] == "assistant"), len(messages))
        head = list(messages[:k])                              # system prompt(s) + goal
        tail = messages[k:]
        if len(tail) > self.keep:
            tail = tail[-self.keep:]
            while tail and tail[0]["role"] != "assistant":   # never start with an orphan tool result
                tail = tail[1:]
            head = head + [{"role": "user", "content": "(older steps omitted; call get_history for a summary)"}]
        msgs = head + tail
        self.max_seen = max(self.max_seen, sum(len(json.dumps(m)) for m in msgs))
        extra = {}
        if self.seed is not None:
            extra["seed"] = self.seed
        if self.temperature is not None:
            extra["temperature"] = self.temperature
        return self.llm.chat(msgs, tools=tools, **extra, **kw)
