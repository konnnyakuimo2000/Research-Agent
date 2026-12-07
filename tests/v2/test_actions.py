"""V2.0 の Action（V1.0 の行動を包んだ層。仕様書 3.2・S0）: V1.0 のノードを直接呼んだときと同じ結果になり、
作業の状態に差分が当たり、作業の文脈の中で出たイベントに task_id が付く。"""

from __future__ import annotations

import copy
from unittest.mock import patch

import httpx
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from research_agent.agent import prompts
from research_agent.agent import telemetry as v1_telemetry
from research_agent.agent.nodes import Nodes
from research_agent.config import Settings
from research_agent.tools.searxng import WebResult, WebSearchResponse
from research_agent.tools.wikimedia import Entity
from research_agent.v2 import telemetry as v2_telemetry
from research_agent.v2.actions import Actions, initial_state, merge

import http_mock  # noqa: E402  （tests/http_mock.py。tests/conftest.py の置き場が import の道に入る）

SETTINGS = Settings(llm_base_url="http://unused/v1", llm_model="m", llm_api_key="k", searxng_url="http://unused")
PLANET = Entity("Q308", "水星", "太陽系第一惑星", 274)
WEB = WebSearchResponse(results=[
    WebResult("水星とは", "https://example.com/mercury", "水星は…", ["brave"]),
    WebResult("水星の温度", "https://example.com/temp", "昼は…", ["brave"]),
])


class FakeLLM:
    """検索の判断（known・対象）と、食い違いの判定を返す偽物。"""

    def chat_json(self, system, user, schema, temperature=0.2):
        if "conflicts" in schema.get("properties", {}):
            return {"conflicts": [{"kind": prompts.REAL_CONFLICT, "topic": "温度", "fact_ids": [1, 2]}]}
        return {"known": [{"text": "水星は最も内側の惑星", "source": "W1"}], "unknown": [],
                "candidate_ids": ["Q308"], "target_id": "Q308"}


def _search_patches():
    return (patch("research_agent.agent.nodes.wikimedia.search_entities", return_value=[PLANET]),
            patch("research_agent.agent.nodes.wikimedia.get_entities", return_value={"Q308": PLANET}),
            patch("research_agent.agent.nodes.searxng.web_search", return_value=WEB))


def test_search_matches_the_v1_node_and_applies_the_delta():
    state = initial_state("太陽系の惑星の水星について調べて")
    p1, p2, p3 = _search_patches()
    with p1, p2, p3:
        direct = Nodes(SETTINGS, FakeLLM()).search(
            {**copy.deepcopy(state), "decision": {"action": "search", "query": "水星", "names": ["水星"], "aspect": "", "site": ""}})
        res = Actions(Nodes(SETTINGS, FakeLLM())).search(state, "水星", ["水星"])
    assert res.ok and res.delta == direct                      # 包んでも V1.0 のノードと同じ差分
    assert res.target["id"] == "Q308"
    assert res.reading == ["https://example.com/mercury", "https://example.com/temp"]
    # 出典にできるページ: 検索結果と、Wikidata の項目（V1.0 と同じ）
    assert set(res.pages) == {"https://example.com/mercury", "https://example.com/temp", "https://www.wikidata.org/wiki/Q308"}
    # 差分が作業の状態に当たり、次の検索は「検索した言葉」を覚えている
    assert state["searched"] == ["水星"] and state["target"]["id"] == "Q308"
    assert state["trace"] and state["trace"][0]["node"] == "search"


def test_a_failing_action_does_not_raise():
    state = initial_state("水星")
    with patch("research_agent.agent.nodes.wikimedia.search_entities", side_effect=RuntimeError("boom")), \
         patch.object(Nodes, "search", side_effect=RuntimeError("壊れた")):
        res = Actions(Nodes(SETTINGS, FakeLLM())).search(state, "水星")
    assert not res.ok and res.failures == ["search: RuntimeError: 壊れた"]
    assert "searched" not in state                              # 失敗した Action の差分は当てない


def test_web_failure_is_reported_as_a_failure():
    state = initial_state("水星")
    with patch("research_agent.agent.nodes.wikimedia.search_entities", return_value=[PLANET]), \
         patch("research_agent.agent.nodes.wikimedia.get_entities", return_value={"Q308": PLANET}), \
         patch("research_agent.agent.nodes.searxng.web_search", side_effect=httpx.ConnectError("refused")):
        res = Actions(Nodes(SETTINGS, FakeLLM())).search(state, "水星")
    assert not res.ok and res.failures == ["Web 検索（SearXNG）に接続できなかった（ConnectError）"]


def test_conflicts_matches_the_v1_node():
    verified = [{"text": "昼は 430 度", "aspect": "温度", "quote": "430", "source": "https://a.example/x"},
                {"text": "昼は 400 度", "aspect": "温度", "quote": "400", "source": "https://b.example/y"}]
    state = initial_state("水星", target={"id": "Q308", "label": "水星"})
    state.update(verified=verified, aspects=[{"name": "温度", "words": "温度"}])
    direct = Nodes(SETTINGS, FakeLLM()).check_conflicts(copy.deepcopy(state))
    res = Actions(Nodes(SETTINGS, FakeLLM())).conflicts(state)
    assert res.delta == direct
    assert [c["topic"] for c in res.value] == ["温度"] and state["conflicts_checked_at"] == 2


def test_lookup_needs_a_target_and_a_type():
    res = Actions(Nodes(SETTINGS, FakeLLM())).lookup(initial_state("水星"))
    assert not res.ok and res.failures == ["lookup: 対象と種類が決まっていない"]


def test_fetch_reads_a_public_page_and_gives_the_tier_of_the_final_url(monkeypatch):
    html = "<html><head><title>水星</title></head><body><article><p>" + "水星は太陽系で最も内側を回る惑星である。" * 20 + "</p></article></body></html>"
    http_mock.install(monkeypatch, lambda req: httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=html))
    res = Actions(Nodes(SETTINGS, FakeLLM())).fetch("https://ja.wikipedia.org/wiki/水星")
    assert res.ok and res.value.ok and "最も内側" in res.value.text
    assert res.delta["tier"] == 2                               # Wikipedia は Tier 2（source_tiers.toml）


def test_fetch_failure_is_a_result_not_an_exception(monkeypatch):
    http_mock.install(monkeypatch, lambda req: httpx.Response(404))
    res = Actions(Nodes(SETTINGS, FakeLLM())).fetch("https://example.com/missing")
    assert not res.ok and res.failures == ["fetch: 取得できない（HTTP 404）"]


def test_merge_adds_trace_and_replaces_the_rest():
    s = {"trace": [{"node": "a"}], "searched": ["x"]}
    merge(s, {"trace": [{"node": "b"}], "searched": ["x", "y"]})
    assert s == {"trace": [{"node": "a"}, {"node": "b"}], "searched": ["x", "y"]}


# ---- 作業の文脈と task_id（仕様書 5.6・7.1） ----

class _S(TypedDict, total=False):
    n: int


def _events_from(node_fn) -> list[dict]:
    g = StateGraph(_S)
    g.add_node("x", node_fn)
    g.add_edge(START, "x")
    g.add_edge("x", END)
    return [c for mode, c in g.compile().stream({"n": 0}, stream_mode=["custom", "updates"]) if mode == "custom"]


def test_events_inside_a_task_get_its_id_and_others_do_not():
    v2_telemetry.install()
    try:
        def node(_state):
            v1_telemetry.emitter()("outside")                      # 外側のノード: task_id なし
            with v2_telemetry.task("t2"):
                v1_telemetry.emitter()("search.start", query="水星")   # V1.0 の Action の中と同じ呼び方
                v1_telemetry.emitter()("page.done", task_id="t9")     # もう付いていれば残す
            return {"n": 1}
        events = _events_from(node)
    finally:
        v2_telemetry.uninstall()
    assert [(e["type"], e.get("task_id")) for e in events] == [("outside", None), ("search.start", "t2"), ("page.done", "t9")]


def test_without_install_v1_events_are_unchanged():
    def node(_state):
        with v2_telemetry.task("t2"):
            v1_telemetry.emitter()("search.start")
        return {"n": 1}
    assert [e.get("task_id") for e in _events_from(node)] == [None]   # V1.0 のプロセスでは何も変わらない
