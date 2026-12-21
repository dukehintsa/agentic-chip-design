"""acd - shared, offline-first helpers for *Agentic Chip Design: Atoms to Systems*.

Modules
-------
llm         local OpenAI-compatible LLM client (loopback only by default)
tools       Python-function -> JSON-schema tool registry
agent       ReAct tool-calling loop with JSONL tracing and governance hooks
memory      SQLite design memory with Pareto queries
governance  autonomy levels L1-L5 and human approval gates
eda         subprocess runner, SKY130 PDK paths, log parsers
"""
__version__ = "0.1.0"
