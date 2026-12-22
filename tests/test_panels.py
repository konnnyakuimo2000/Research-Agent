"""パネル（docs/oss_webui_design.md 5.2）: SDK の形の確かめ、例のエージェント（コードなしの画面）をゲートウェイ越しに動かす。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from examples import echo_agent, panels_agent
from research_agent.agentkit import panels, protocol
from research_agent.gateway.app import create_app
from research_agent.gateway.registry import AgentClient, AgentEntry, Registry
from tests.test_gateway import wait_for


def test_panel_events_are_checked():
    e = panels.panel_event("src", "table", "upsert", title="Sources", key="url", rows=[{"url": "a"}], task_id="t1")
    assert e == {"type": "panel", "id": "src", "widget": "table", "op": "upsert", "title": "Sources", "key": "url",
                 "rows": [{"url": "a"}], "task_id": "t1"}
    with pytest.raises(ValueError):
        panels.panel_event("x", "chart")
    with pytest.raises(ValueError):
        panels.panel_event("x", "list", "merge")
    with pytest.raises(ValueError):
        panels.panel_event("", "list")
    assert "panel" in protocol.LEVEL1_TYPES     # 共通のイベント（拡張の名前を付けない）
    env = protocol.to_v1({"seq": 1, "t": 0, "type": "panel", "id": "a", "widget": "kv"}, "r1", "research/v1")
    assert env["type"] == "panel" and env["data"] == {"id": "a", "widget": "kv"}


def _envs(text: str) -> list[dict]:
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:") and '"v"' in line]


def _stack(tmp_path, app, id_):
    reg = Registry([AgentClient(AgentEntry(id_, "http://testserver", ""), TestClient(app))])
    gw = create_app(registry=reg, runs_dir=tmp_path, api_key="", catalog=None)
    return gw, TestClient(gw)


def test_the_panels_example_shows_every_widget_through_the_gateway(tmp_path):
    gw, c = _stack(tmp_path, panels_agent.create_app(key=""), "panels-demo")
    agent = c.get("/api/agents").json()["agents"][0]
    assert agent["panels"][0] == {"id": "plan", "title": "Plan", "widget": "list"}
    assert agent["ui"]["greeting"]
    run = c.post("/api/runs", json={"request": "tea", "agent": "panels-demo", "settings": {"delay": 0}}).json()
    assert wait_for(lambda: gw.state.gateway.store.get(run["id"])["status"] == "done")
    envs = _envs(c.get(f"/api/runs/{run['id']}/events").text)
    widgets = {e["data"]["widget"] for e in envs if e["type"] == "panel"}
    assert widgets == set(panels.WIDGETS) - {"images"}
    assert any(e["type"] == "artifact" and e["data"]["media_type"] == "text/csv" for e in envs)
    plan = [e["data"] for e in envs if e["type"] == "panel" and e["data"]["id"] == "plan"]
    assert plan[-1]["op"] == "upsert" and plan[-1]["items"] == [{"id": "Write report", "status": "done", "sub": "0.0 s"}]


def test_the_echo_example_needs_no_model(tmp_path):
    gw, c = _stack(tmp_path, echo_agent.create_app(key=""), "echo")
    run = c.post("/api/runs", json={"request": "hello", "agent": "echo"}).json()
    assert wait_for(lambda: gw.state.gateway.store.get(run["id"])["status"] == "done")
    envs = _envs(c.get(f"/api/runs/{run['id']}/events").text)
    assert [e["type"] for e in envs][:3] == ["run.start", "message.delta", "run.end"]
    assert envs[2]["data"]["report"] == "hello"
