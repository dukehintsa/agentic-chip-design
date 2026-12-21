"""Persistent design memory (Weeks 8 and 13).

A single SQLite file stores every evaluated design point (parameters, metrics,
status, which agent proposed it), plus free-text lessons/failure notes.
It supports Pareto-front queries and compact "what have we tried" summaries
that are injected into the LLM context instead of the full history.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path


class DesignMemory:
    def __init__(self, path: str | Path = "runs/memory.sqlite"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS trials(
            id INTEGER PRIMARY KEY, ts REAL, task TEXT, agent TEXT,
            params TEXT, metrics TEXT, status TEXT);
        CREATE TABLE IF NOT EXISTS notes(
            id INTEGER PRIMARY KEY, ts REAL, task TEXT, kind TEXT, text TEXT);
        """)

    # ---------------------------------------------------------------- trials
    def add_trial(self, task: str, params: dict, metrics: dict, status: str = "ok",
                  agent: str = "") -> int:
        cur = self.db.execute(
            "INSERT INTO trials(ts,task,agent,params,metrics,status) VALUES(?,?,?,?,?,?)",
            (time.time(), task, agent, json.dumps(params), json.dumps(metrics), status))
        self.db.commit()
        return cur.lastrowid

    def trials(self, task: str | None = None, status: str | None = None) -> list[dict]:
        q, a = "SELECT id,ts,task,agent,params,metrics,status FROM trials WHERE 1=1", []
        if task:
            q += " AND task=?"; a.append(task)
        if status:
            q += " AND status=?"; a.append(status)
        rows = self.db.execute(q + " ORDER BY id", a).fetchall()
        return [dict(id=r[0], ts=r[1], task=r[2], agent=r[3], params=json.loads(r[4]),
                     metrics=json.loads(r[5]), status=r[6]) for r in rows]

    def best(self, task: str, key: str, minimize: bool = True, where=None) -> dict | None:
        ts = [t for t in self.trials(task, "ok") if key in t["metrics"]
              and (where is None or where(t))]
        if not ts:
            return None
        return (min if minimize else max)(ts, key=lambda t: t["metrics"][key])

    def pareto(self, task: str, objectives: dict[str, str]) -> list[dict]:
        """objectives: {metric: 'min'|'max'}. Returns non-dominated ok-trials."""
        pts = [t for t in self.trials(task, "ok") if all(k in t["metrics"] for k in objectives)]

        def key(t):
            return [t["metrics"][k] * (1 if d == "min" else -1) for k, d in objectives.items()]

        front = []
        for t in pts:
            kt = key(t)
            dominated = any(all(a <= b for a, b in zip(key(o), kt)) and key(o) != kt for o in pts)
            if not dominated:
                front.append(t)
        return front

    # ----------------------------------------------------------------- notes
    def note(self, task: str, text: str, kind: str = "lesson"):
        self.db.execute("INSERT INTO notes(ts,task,kind,text) VALUES(?,?,?,?)",
                        (time.time(), task, kind, text))
        self.db.commit()

    def notes(self, task: str | None = None, kind: str | None = None) -> list[str]:
        q, a = "SELECT text FROM notes WHERE 1=1", []
        if task:
            q += " AND task=?"; a.append(task)
        if kind:
            q += " AND kind=?"; a.append(kind)
        return [r[0] for r in self.db.execute(q + " ORDER BY id", a).fetchall()]

    def summary(self, task: str, last: int = 8) -> str:
        """Compact text for the LLM context window."""
        ts = self.trials(task)
        lines = [f"{len(ts)} trials so far for task '{task}'."]
        for t in ts[-last:]:
            lines.append(f"- #{t['id']} [{t['status']}] params={json.dumps(t['params'])} "
                         f"metrics={json.dumps(t['metrics'])}")
        ns = self.notes(task)[-5:]
        if ns:
            lines.append("Lessons learned:")
            lines += [f"- {n}" for n in ns]
        return "\n".join(lines)
