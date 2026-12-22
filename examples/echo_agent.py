"""Example: the smallest agent (level 0). It answers with the model the hub gives it, or echoes the request.

    MODEL_URL=http://localhost:8100/v1 uv run uvicorn --factory examples.echo_agent:create_app --port 8111

- The model is called through the hub's OpenAI-compatible endpoint with model="role:chat",
  so the agent never holds an API key. Without MODEL_URL it just echoes.
"""

from __future__ import annotations

import json
import os

import httpx

from research_agent.agentkit.runs import Cancelled, Done, Run, RunManager
from research_agent.agentkit.service import agent_app

MANIFEST = {
    "id": "echo", "name": "Echo", "version": "1.0.0", "protocol": "1",
    "description": "Answers with the chosen model (or echoes)",
    "levels": [0], "extensions": [], "capabilities": ["cancel"],
    "model_roles": [{"role": "chat", "title": "Chat", "needs": []}],
}


class EchoRuns(RunManager):
    def __init__(self, model_url: str = "", key: str = "", http: httpx.Client | None = None) -> None:
        super().__init__()
        self.model_url, self.key = model_url.rstrip("/"), key
        self.http = http or httpx.Client(trust_env=False, timeout=120)

    def work(self, run: Run, payload: tuple[str, object]) -> Done | Cancelled:
        if not self.model_url:
            run.emit("message.delta", text=run.request)
            return Done(run.request)
        model = (run.models or {}).get("chat") or "role:chat"
        body = {"model": model, "stream": True, "messages": [{"role": "user", "content": run.request}]}
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        parts: list[str] = []
        with self.http.stream("POST", f"{self.model_url}/chat/completions", json=body, headers=headers) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if run.cancelled:
                    return Cancelled()
                if not line.startswith("data:") or line.strip() == "data: [DONE]":
                    continue
                delta = (json.loads(line[5:]).get("choices") or [{}])[0].get("delta", {}).get("content") or ""
                if delta:
                    parts.append(delta)
                    run.emit("message.delta", text=delta)
        return Done("".join(parts))


def create_app(key: str | None = None, model_url: str | None = None, http: httpx.Client | None = None):
    runs = EchoRuns(os.environ.get("MODEL_URL", "") if model_url is None else model_url, os.environ.get("MODEL_KEY", ""), http)
    return agent_app(MANIFEST, runs, lambda: {"checks": {}}, key=key)
