"""Tool registry: turn typed Python functions into JSON-schema tools for an LLM.

    reg = ToolRegistry()

    @reg.tool
    def run_sta(netlist: str, clock_ns: float = 5.0) -> dict:
        '''Run OpenSTA on a gate-level netlist and return worst setup slack.'''
        ...

    reg.schemas()            # -> list of OpenAI-style tool schemas
    reg.call("run_sta", '{"netlist": "x.v"}')   # -> JSON string result

Design rules for EDA tools wrapped this way (see Week 8 lecture):
  * Return small, structured dicts (numbers + short text), never raw 10k-line logs.
  * Always return `ok` (bool) so the agent gets a deterministic success signal.
  * Validate arguments; raise ToolError with an actionable message.
"""
from __future__ import annotations

import inspect
import json
import time
import traceback
import typing
from dataclasses import dataclass
from typing import Any, Callable


class ToolError(Exception):
    """An error the agent should see and can recover from."""


_PY2JSON = {str: "string", int: "integer", float: "number", bool: "boolean",
            list: "array", dict: "object"}


def _json_type(annotation) -> dict:
    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        vals = list(typing.get_args(annotation))
        return {"type": _PY2JSON.get(type(vals[0]), "string"), "enum": vals}
    if origin in (list, typing.List):
        args = typing.get_args(annotation)
        item = _json_type(args[0]) if args else {}
        return {"type": "array", "items": item}
    if origin is typing.Union:  # Optional[X]
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _json_type(args[0]) if args else {"type": "string"}
    return {"type": _PY2JSON.get(annotation, "string")}


def _param_docs(doc: str) -> dict[str, str]:
    """Parse 'name: description' lines in an Args: section."""
    out, in_args = {}, False
    for line in doc.splitlines():
        s = line.strip()
        if s.lower().startswith(("args:", "arguments:", "parameters:")):
            in_args = True
            continue
        if in_args:
            if not s:
                continue
            if ":" in s and not s.startswith("Returns"):
                name, desc = s.split(":", 1)
                out[name.strip().split(" ")[0]] = desc.strip()
            else:
                break
    return out


@dataclass
class Tool:
    name: str
    fn: Callable
    schema: dict
    dangerous: bool = False   # governance: requires approval at low autonomy


class ToolRegistry:
    def __init__(self):
        self.tools: dict[str, Tool] = {}
        self.log: list[dict] = []

    def tool(self, fn: Callable | None = None, *, dangerous: bool = False, name: str | None = None):
        def deco(f):
            sig = inspect.signature(f)
            hints = typing.get_type_hints(f)
            doc = inspect.getdoc(f) or ""
            pdoc = _param_docs(doc)
            props, required = {}, []
            for p in sig.parameters.values():
                t = _json_type(hints.get(p.name, str))
                if p.name in pdoc:
                    t["description"] = pdoc[p.name]
                if p.default is inspect.Parameter.empty:
                    required.append(p.name)
                else:
                    t["default"] = p.default
                props[p.name] = t
            summary = doc.split("\n\n")[0].replace("\n", " ")
            schema = {"type": "function", "function": {
                "name": name or f.__name__, "description": summary,
                "parameters": {"type": "object", "properties": props, "required": required}}}
            self.tools[name or f.__name__] = Tool(name or f.__name__, f, schema, dangerous)
            return f
        return deco(fn) if fn else deco

    def schemas(self, only: list[str] | None = None) -> list[dict]:
        return [t.schema for n, t in self.tools.items() if only is None or n in only]

    def call(self, name: str, arguments: str | dict) -> str:
        """Execute a tool; always returns a JSON string (errors included) for the LLM."""
        t0 = time.time()
        entry: dict[str, Any] = {"tool": name, "args": arguments}
        try:
            if name not in self.tools:
                raise ToolError(f"Unknown tool {name!r}. Available: {sorted(self.tools)}")
            args = json.loads(arguments) if isinstance(arguments, str) and arguments.strip() else (arguments or {})
            if not isinstance(args, dict):
                raise ToolError("Arguments must be a JSON object")
            sig = inspect.signature(self.tools[name].fn)
            unknown = set(args) - set(sig.parameters)
            if unknown:
                raise ToolError(f"Unknown argument(s) {sorted(unknown)} for {name}; expected {list(sig.parameters)}")
            result = self.tools[name].fn(**args)
            if not isinstance(result, dict):
                result = {"ok": True, "result": result}
            result.setdefault("ok", True)
        except ToolError as e:
            result = {"ok": False, "error": str(e)}
        except json.JSONDecodeError as e:
            result = {"ok": False, "error": f"Arguments were not valid JSON: {e}"}
        except Exception as e:  # surface unexpected crashes to the agent, compactly
            tb = traceback.format_exc(limit=2)
            result = {"ok": False, "error": f"{type(e).__name__}: {e}", "trace": tb[-600:]}
        entry.update(result=result, seconds=round(time.time() - t0, 3))
        self.log.append(entry)
        return json.dumps(result, default=str)
