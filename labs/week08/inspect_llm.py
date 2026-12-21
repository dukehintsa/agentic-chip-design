#!/usr/bin/env python3
"""Week 8 - what does the model actually see? And how fast is the local server?

1. Renders the first ReAct request (system prompt + tool JSON schemas + goal) through the
   server's own chat template (llama-server /apply-template) and saves the exact text the
   model receives to runs/week08/rendered_prompt.txt.
2. Counts tokens for each part (/tokenize).
3. Sends one tool-calling request and reports the raw assistant message and server timings
   (prompt processing and generation tokens/s).

llama.cpp-specific endpoints (/apply-template, /tokenize, "timings") are skipped gracefully
on other servers (Ollama, vLLM).        python labs/week08/inspect_llm.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import eda_tools as et  # noqa: E402
import run_agent as ra  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.llm import LocalLLM  # noqa: E402


def post(base: str, path: str, body: dict) -> dict | None:
    try:
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)
    except Exception as e:  # endpoint not available on this server
        print(f"  ({path} unavailable: {e})")
        return None


def ntok(base: str, text: str) -> int | None:
    r = post(base, "/tokenize", {"content": text})
    return len(r["tokens"]) if r else None


def main() -> int:
    llm = LocalLLM()
    base = llm.url[:-3] if llm.url.endswith("/v1") else llm.url
    reg = et.make_registry()
    tools = reg.schemas(["synthesize_and_time", "read_report"])
    msgs = [{"role": "system", "content": ra.SYSTEM}, {"role": "user", "content": ra.DEFAULT_GOAL}]
    out: dict = {}
    r = post(base, "/apply-template", {"messages": msgs, "tools": tools})
    if r:
        prompt = r["prompt"]
        (run_dir("week08") / "rendered_prompt.txt").write_text(prompt)
        out["rendered_chars"] = len(prompt)
        out["tokens"] = {"rendered_total": ntok(base, prompt), "system_prompt": ntok(base, ra.SYSTEM),
                         "tool_schemas_json": ntok(base, "\n".join(json.dumps(t) for t in tools)),
                         "goal": ntok(base, ra.DEFAULT_GOAL)}
        print("rendered prompt -> runs/week08/rendered_prompt.txt")
        print(json.dumps(out["tokens"]))
        # the raw text the model generates for this prompt (before the server parses tool calls)
        raw = post(base, "/completion", {"prompt": prompt, "n_predict": 160, "temperature": 0.0, "seed": 0})
        if raw:
            out["raw_generation"] = raw.get("content", "")
            print("raw generation:\n" + out["raw_generation"])
    # one real request with the raw HTTP body so we can see the server timings
    body = {"model": llm.model, "messages": msgs, "tools": tools, "temperature": 0.2, "seed": 0,
            "max_tokens": 256}
    resp = post(llm.url, "/chat/completions", body)
    if resp:
        msg = resp["choices"][0]["message"]
        out["assistant_message"] = msg
        out["usage"] = resp.get("usage")
        out["timings"] = resp.get("timings")
        print("assistant message:", json.dumps(msg))
        print("usage:", json.dumps(resp.get("usage")))
        t = resp.get("timings") or {}
        if t:
            print(f"prompt: {t['prompt_n']} tok at {t['prompt_per_second']:.0f} tok/s; "
                  f"generation: {t['predicted_n']} tok at {t['predicted_per_second']:.1f} tok/s "
                  f"(cached prompt tokens: {t.get('cache_n')})")
    props = None
    try:
        with urllib.request.urlopen(base + "/props", timeout=10) as f:
            props = json.load(f)
    except Exception:
        pass
    if props:
        out["server"] = {"n_ctx_per_slot": props.get("default_generation_settings", {}).get("n_ctx"),
                         "total_slots": props.get("total_slots"), "model_ftype": props.get("model_ftype"),
                         "model": Path(props.get("model_path", "")).name}
        print("server:", json.dumps(out["server"]))
    (run_dir("week08") / "llm_inspect.json").write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
