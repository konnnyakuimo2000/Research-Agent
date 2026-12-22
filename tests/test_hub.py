"""Hub（docs/oss_webui_design.md P3）: 画面・記録・モデルの窓口が 1 つのプロセス。モデルがない状態から、
ローカルのサーバー（Ollama の形）を足し、画面から足したエージェントがそのモデルで答える。"""

from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from examples import echo_agent
from research_agent.hub import create_hub
from tests.test_gateway import wait_for
from tests.test_modelgw import sse


def ollama(request: httpx.Request) -> httpx.Response:
    """Ollama の OpenAI 互換の入口の代わり。"""
    if request.url.path == "/v1/models":
        return httpx.Response(200, json={"object": "list", "data": [{"id": "llama3.2"}, {"id": "nomic-embed-text"}]})
    sent = json.loads(request.content)
    assert sent["model"] == "llama3.2"
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse(["Hello", " from llama"]))


def test_hub_starts_empty_then_a_local_model_and_an_agent_are_added_in_the_ui(tmp_path):
    hub = create_hub(tmp_path, api_key="", model_http=httpx.Client(transport=httpx.MockTransport(ollama)))
    c = TestClient(hub)
    assert c.get("/api/agents").json()["agents"] == []
    assert c.get("/v1/models").json()["data"] == []
    assert c.post("/v1/chat/completions", json={"model": "role:chat", "messages": [{"role": "user", "content": "x"}]}).status_code == 503
    assert c.get("/ui/").status_code in (200, 503)                       # 画面（ビルドしていなければ案内）

    found = c.post("/api/models/local/check", json={"url": "http://ollama:11434"}).json()
    assert found["url"] == "http://ollama:11434/v1"
    assert [m["model"] for m in found["models"]] == ["llama3.2"]          # 埋め込みのモデルは外す
    added = c.post("/api/models/local", json={"url": "http://ollama:11434", "models": found["models"]}).json()
    assert added["provider"] == "local" and added["base_url"] == "http://ollama:11434/v1"
    listed = c.get("/api/models").json()
    model = listed["models"][0]
    assert listed["default"] == model["id"] and model["external"] is False and model["price"] == {}

    # 画面からエージェントを足す（名乗りを読んで確かめる）。エージェントは Hub の /v1 を role:chat で呼ぶ
    echo = TestClient(echo_agent.create_app(key="", model_url="http://hub/v1", http=c))
    hub.state.gateway.registry.add("http://echo.local", http=echo)
    agents = c.get("/api/agents").json()["agents"]
    assert [(a["id"], a["removable"]) for a in agents] == [("echo", True)]
    run = c.post("/api/runs", json={"request": "hi", "agent": "echo"}).json()
    assert wait_for(lambda: hub.state.gateway.store.get(run["id"])["status"] == "done", 10)
    assert c.get(f"/api/runs/{run['id']}/result").json()["report"] == "Hello from llama"
    assert (tmp_path / ".secrets" / "agents.json").exists()               # 立ち上げ直しても残る

    assert c.delete("/api/agents/echo").json()["removed"] is True
    assert c.get("/api/agents").json()["agents"] == []
    assert c.delete(f"/api/models/keys/{added['id']}").status_code == 200
    assert c.get("/v1/models").json() == {"object": "list", "default": "", "roles": {}, "data": []}


def test_agents_added_in_the_ui_come_back_after_a_restart(tmp_path):
    hub = create_hub(tmp_path, api_key="")
    echo = TestClient(echo_agent.create_app(key="", model_url=""))
    hub.state.gateway.registry.add("http://echo.local", key="secret", http=echo)
    again = create_hub(tmp_path, api_key="")
    client = again.state.gateway.registry.clients["echo"]
    assert client.entry.url == "http://echo.local" and client.entry.key == "secret" and client.entry.user


def test_adding_an_agent_checks_its_manifest(tmp_path):
    hub = create_hub(tmp_path, api_key="")
    c = TestClient(hub)
    assert c.post("/api/agents", json={"url": "ftp://x"}).status_code == 400
    r = c.post("/api/agents", json={"url": "http://127.0.0.1:1"})
    assert r.status_code == 502 and "Cannot reach" in r.json()["detail"]
