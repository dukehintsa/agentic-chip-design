"""Week 13 - typed JSON message contracts between the planner and the specialist agents.

Every message that crosses an agent boundary is a JSON object with a declared schema. The receiver
validates it in code before acting on it; a violation is a logged failure (never a silent guess).
The schema language is a deliberately tiny subset of JSON Schema (type, enum, minimum/maximum,
required, items, minItems/maxItems) so students can read the whole validator.

    WORK_ORDER        planner  -> orchestrator  (search region + budget split for one round)
    DEVICE_SHORTLIST  device agent  -> aggregator (via the submit_devices tool)
    IMPL_SHORTLIST    implementation agent -> aggregator (via the submit_impl tool)
    RELEASE_REQUEST   release agent -> governance gate (via the release tool)
"""
from __future__ import annotations

import json

NUM = ("number", "integer")

# --8<-- [start:work_order]
WORK_ORDER = {
    "type": "object",
    "required": ["vdd_min", "vdd_max", "phi_m_min", "phi_m_max", "t_si_options", "abc_scripts",
                 "budget_device", "budget_impl", "rationale"],
    "properties": {
        "vdd_min": {"type": "number", "minimum": 0.5, "maximum": 0.9},
        "vdd_max": {"type": "number", "minimum": 0.5, "maximum": 0.9},
        "phi_m_min": {"type": "number", "minimum": 4.4, "maximum": 4.6},
        "phi_m_max": {"type": "number", "minimum": 4.4, "maximum": 4.6},
        "t_si_options": {"type": "array", "minItems": 1, "maxItems": 5,
                         "items": {"type": "number", "minimum": 4, "maximum": 8}},
        "abc_scripts": {"type": "array", "minItems": 1, "maxItems": 2,
                        "items": {"type": "string", "enum": ["area", "delay", "default"]}},
        "budget_device": {"type": "integer", "minimum": 2, "maximum": 6},
        "budget_impl": {"type": "integer", "minimum": 2, "maximum": 5},
        "rationale": {"type": "string"},
    },
}

# --8<-- [end:work_order]
DEVICE_CAND = {"type": "object", "required": ["t_si", "phi_m", "vdd"],
               "properties": {"t_si": {"type": "number", "minimum": 4, "maximum": 8},
                              "phi_m": {"type": "number", "minimum": 4.4, "maximum": 4.6},
                              "vdd": {"type": "number", "minimum": 0.5, "maximum": 0.9}}}
DEVICE_SHORTLIST = {"type": "object", "required": ["candidates"],
                    "properties": {"candidates": {"type": "array", "minItems": 1, "maxItems": 3,
                                                  "items": DEVICE_CAND}}}

IMPL_CAND = {"type": "object", "required": ["clock_ns", "abc_script"],
             "properties": {"clock_ns": {"type": "number", "minimum": 6.0, "maximum": 10.0},
                            "abc_script": {"type": "string", "enum": ["area", "delay", "default"]}}}
IMPL_SHORTLIST = {"type": "object", "required": ["candidates"],
                  "properties": {"candidates": {"type": "array", "minItems": 1, "maxItems": 2,
                                                "items": IMPL_CAND}}}

RELEASE_REQUEST = {"type": "object", "required": ["trial_id", "justification"],
                   "properties": {"trial_id": {"type": "integer", "minimum": 1},
                                  "justification": {"type": "string"}}}


def validate(msg, schema: dict, path: str = "$") -> list[str]:
    """Return a list of human-readable violations (empty list = valid)."""
    errs: list[str] = []
    t = schema.get("type")
    if t == "object":
        if not isinstance(msg, dict):
            return [f"{path}: expected object, got {type(msg).__name__}"]
        for r in schema.get("required", []):
            if r not in msg:
                errs.append(f"{path}.{r}: required field missing")
        for k, sub in schema.get("properties", {}).items():
            if k in msg:
                errs += validate(msg[k], sub, f"{path}.{k}")
        return errs
    if t == "array":
        if not isinstance(msg, list):
            return [f"{path}: expected array, got {type(msg).__name__}"]
        if len(msg) < schema.get("minItems", 0):
            errs.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if len(msg) > schema.get("maxItems", 10 ** 9):
            errs.append(f"{path}: at most {schema['maxItems']} item(s) allowed, got {len(msg)}")
        for i, x in enumerate(msg):
            errs += validate(x, schema.get("items", {}), f"{path}[{i}]")
        return errs
    if t in NUM:
        if isinstance(msg, bool) or not isinstance(msg, (int, float)):
            return [f"{path}: expected number, got {json.dumps(msg)[:40]}"]
        if t == "integer" and int(msg) != msg:
            errs.append(f"{path}: expected integer")
        if "minimum" in schema and msg < schema["minimum"]:
            errs.append(f"{path}: {msg} < minimum {schema['minimum']}")
        if "maximum" in schema and msg > schema["maximum"]:
            errs.append(f"{path}: {msg} > maximum {schema['maximum']}")
        return errs
    if t == "string":
        if not isinstance(msg, str):
            return [f"{path}: expected string"]
        if "enum" in schema and msg not in schema["enum"]:
            errs.append(f"{path}: {msg!r} not in {schema['enum']}")
        return errs
    return errs


def repair_work_order(wo, default: dict) -> tuple[dict, list[str]]:
    """Validate a planner work order; replace each invalid/missing field by the default and say so."""
    if not isinstance(wo, dict):
        return dict(default), [f"work order is not a JSON object: {str(wo)[:80]}"]
    out, notes = {}, []
    for k, sub in WORK_ORDER["properties"].items():
        if k in wo and not validate(wo[k], sub, k):
            out[k] = wo[k]
        else:
            why = validate(wo[k], sub, k) if k in wo else [f"{k}: missing"]
            out[k] = default[k]
            notes.append("; ".join(why) + f" -> default {default[k]!r}")
    for lo, hi in (("vdd_min", "vdd_max"), ("phi_m_min", "phi_m_max")):
        if out[lo] > out[hi]:
            out[lo], out[hi] = out[hi], out[lo]
            notes.append(f"{lo} > {hi}: swapped")
    return out, notes
