"""Example: an agent with steps and panels, and no UI code (docs/oss_webui_design.md 5.2).

It pretends to research the request: makes a plan, "reads" a few sources, and writes a report.
Everything you see in the activity pane comes from `run.panel(...)` and `run.artifact(...)` calls below.

    uv run uvicorn --factory examples.panels_agent:create_app --port 8110

Then register http://localhost:8110 in Settings > Agents (or config/agents.toml).
"""

from __future__ import annotations

import time

from research_agent.agentkit.runs import Cancelled, Done, Run, RunManager
from research_agent.agentkit.service import agent_app

MANIFEST = {
    "id": "panels-demo", "name": "Panels demo", "version": "1.0.0", "protocol": "1",
    "description": "Shows every panel widget without any UI code",
    "levels": [0, 1],
    "extensions": [],
    "capabilities": ["cancel", "pause"],
    "settings_schema": {"type": "object", "properties": {
        "delay": {"type": "number", "title": "Seconds per step", "default": 0.4, "minimum": 0, "maximum": 5}}},
    # optional: fix the order of the tabs before any event arrives
    "panels": [{"id": "plan", "title": "Plan", "widget": "list"},
               {"id": "sources", "title": "Sources", "widget": "table"}],
    "ui": {"greeting": "What should I look into?", "placeholder": "Type anything"},
}

SOURCES = [("https://en.wikipedia.org/wiki/Example", "Example - Wikipedia", 2),
           ("https://www.example.org/", "Example Domain", 1),
           ("https://example.com/blog/post", "A blog post", 3)]


class PanelRuns(RunManager):
    def work(self, run: Run, payload: tuple[str, object]) -> Done | Cancelled:
        delay = float((run.settings or {}).get("delay", 0.4))
        steps = ["Plan", "Search", "Read sources", "Write report"]

        def pause() -> bool:
            time.sleep(delay)
            return run.checkpoint()

        run.panel("plan", "list", title="Plan",
                  items=[{"id": s, "title": s, "status": "planned"} for s in steps])
        run.panel("progress", "progress", title="Progress", value=0, max=len(steps), label="Starting")
        run.panel("pipeline", "graph", title="Pipeline", nodes=[{"id": s, "label": s} for s in steps],
                  edges=[[a, b] for a, b in zip(steps, steps[1:])])
        for i, step in enumerate(steps):
            run.emit("step.start", node=step)
            run.panel("plan", "list", op="upsert", items=[{"id": step, "status": "running"}])
            run.panel("pipeline", "graph", op="upsert", nodes=[{"id": step, "status": "running"}])
            if step == "Read sources":
                for n, (url, title, tier) in enumerate(SOURCES, 1):
                    if pause():
                        return Cancelled()
                    run.panel("sources", "table", op="upsert", key="url", title="Sources",
                              columns=[{"id": "title", "title": "Title"}, {"id": "url", "title": "URL", "format": "link"},
                                       {"id": "tier", "title": "Tier", "format": "badge"}],
                              rows=[{"url": url, "title": title, "tier": tier, "status": "done",
                                     "details": {"markdown": f"Read **{title}**: {run.request} is mentioned {n} time(s)."}}])
                    run.panel("stats", "metrics", title="Numbers",
                              items=[{"id": "pages", "label": "Pages read", "value": n, "max": len(SOURCES)},
                                     {"id": "time", "label": "Elapsed", "value": round((i + n) * delay, 1), "unit": "s"}])
                run.panel("topics", "tree", title="Topics", nodes=[
                    {"id": "q", "label": run.request, "status": "done"},
                    {"id": "a", "parent": "q", "label": "Background", "status": "done", "badge": "2 sources"},
                    {"id": "b", "parent": "q", "label": "Details", "status": "done"},
                    {"id": "b1", "parent": "b", "label": "Open question", "status": "skipped"}])
            elif pause():
                return Cancelled()
            run.emit("step.end", node=step, seconds=delay)
            run.panel("plan", "list", op="upsert", items=[{"id": step, "status": "done", "sub": f"{delay:.1f} s"}])
            run.panel("pipeline", "graph", op="upsert", nodes=[{"id": step, "status": "done"}])
            run.panel("progress", "progress", value=i + 1, max=len(steps), label=step)
        report = f"# {run.request}\n\nThis demo read {len(SOURCES)} sources [1] [2] and found nothing surprising."
        run.panel("summary", "markdown", title="Summary", text=report)
        run.panel("settings", "kv", title="Settings", items=[{"label": "Seconds per step", "value": delay}])
        run.artifact("sources.csv", "Sources", "text/csv",
                     "title,url,tier\n" + "\n".join(f"{t},{u},{r}" for u, t, r in SOURCES))
        run.result["artifacts"] = [{"id": "sources.csv", "title": "Sources", "media_type": "text/csv"}]
        return Done(report)


def create_app(key: str | None = None):
    return agent_app(MANIFEST, PanelRuns(), lambda: {"checks": {}}, key=key)
