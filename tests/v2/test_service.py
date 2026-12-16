"""V2.0 の枠（実装の段階 S0.5。仕様書 1.5・8.0・11.2）: V1.0 と並べてゲートウェイに載り、Open WebUI と画面の両方から
別々に頼める。V1.0 は名前だけが「Research-Agent V1.0」に変わる。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from research_agent.agents import research, research_v2
from research_agent.agent import telemetry as v1_telemetry
from research_agent.gateway.app import create_app
from research_agent.gateway.registry import AgentClient, AgentEntry, Registry
from research_agent.v2 import telemetry as v2_telemetry

from test_gateway import SETTINGS, FakeLLM, _tagged_graph   # noqa: E402  （tests/test_gateway.py の偽物のグラフ）
from research_agent.agents import chat


def wait_for(cond, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def _stack(tmp_path):
    v1_app = research.create_app(graph=_tagged_graph(), settings=SETTINGS, key="")
    v2_app = research_v2.create_app(graph=_tagged_graph(), settings=SETTINGS, key="")
    chat_app = chat.create_app(llm=FakeLLM(), settings=SETTINGS, key="")
    registry = Registry([
        AgentClient(AgentEntry("research", "http://testserver", "", "research-agent"), TestClient(v1_app)),
        AgentClient(AgentEntry("research-v2", "http://testserver", "", "research-agent-v2"), TestClient(v2_app)),
        AgentClient(AgentEntry("chat", "http://testserver", "", "", True), TestClient(chat_app))])
    return TestClient(create_app(registry=registry, runs_dir=tmp_path, api_key="", catalog=False)), v1_app, v2_app


def teardown_function():
    v2_telemetry.uninstall()          # create_app が入れた差し替えを、ほかのテストに持ち越さない


def test_v1_and_v2_introduce_themselves_by_version():
    assert research.MANIFEST["id"] == "research" and research.MANIFEST["name"] == "Research-Agent V1.0"
    assert research_v2.MANIFEST["id"] == "research-v2" and research_v2.MANIFEST["name"] == "Research-Agent V2.0"
    assert research_v2.MANIFEST["version"].startswith("2.")
    # 実装した能力だけを名乗る（画面は、これを見て添付のボタンなどを出す）。前の調査（prior_runs）は S6
    assert set(research_v2.MANIFEST["capabilities"]) - set(research.MANIFEST["capabilities"]) == {"tasks", "files"}
    assert research_v2.MANIFEST["extensions"] == ["research/v2", "research/v1"] and research.MANIFEST["extensions"] == ["research/v1"]
    assert "files" not in research.MANIFEST and "confirm_plan" not in research.MANIFEST["settings_schema"]["properties"]


def test_events_are_named_after_the_extension_that_draws_them():
    assert research_v2.named({"type": "question.update", "qid": "q1"})["type"] == "research/v2:question.update"
    assert research_v2.named({"type": "page.done"})["type"] == "research/v1:page.done"
    assert research_v2.named({"type": "task.created"})["type"] == "task.created"          # 共通のイベントはそのまま


def test_creating_the_v2_service_installs_task_tagging_only_there():
    research_v2.create_app(graph=_tagged_graph(), settings=SETTINGS, key="")
    assert v1_telemetry.emitter is v2_telemetry.emitter
    v2_telemetry.uninstall()
    assert v1_telemetry.emitter is not v2_telemetry.emitter


def test_the_gateway_lists_both_and_marks_the_background_agent(tmp_path):
    c, _, _ = _stack(tmp_path)
    agents = {a["id"]: a for a in c.get("/api/agents").json()["agents"]}
    assert agents["research"]["name"] == "Research-Agent V1.0" and agents["research-v2"]["name"] == "Research-Agent V2.0"
    assert [agents[k]["background"] for k in ("research", "research-v2", "chat")] == [False, False, True]
    assert [m["id"] for m in c.get("/v1/models").json()["data"]] == ["research-agent", "research-agent-v2"]


def test_a_run_for_v2_goes_to_v2_and_is_recorded_as_v2(tmp_path):
    c, v1_app, v2_app = _stack(tmp_path)
    r = c.post("/api/runs", json={"request": "マーキュリーについて調べて", "agent": "research-v2"}).json()
    assert r["agent"] == "research-v2"
    assert wait_for(lambda: v2_app.state.manager.runs) and not v1_app.state.manager.runs
    assert [x["agent"] for x in c.get("/api/runs").json()["runs"]] == ["research-v2"]


def test_open_webui_model_names_pick_the_agent(tmp_path):
    c, v1_app, v2_app = _stack(tmp_path)
    body = {"model": "research-agent-v2", "messages": [{"role": "user", "content": "マーキュリーについて調べて"}]}
    r = c.post("/v1/chat/completions", json=body)
    assert r.status_code == 200 and "どれのことですか" in r.json()["choices"][0]["message"]["content"]
    assert v2_app.state.manager.runs and not v1_app.state.manager.runs
