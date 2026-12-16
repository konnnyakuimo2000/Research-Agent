"""V2.0 の外側のグラフ（S1: 単一の対象の依頼）を、偽物の LLM・検索・ページで最初から最後まで通す。"""

from __future__ import annotations

import json
from contextlib import ExitStack
from unittest.mock import patch

from langgraph.types import Command

from research_agent.agent import prompts
from research_agent.v2 import prompts as v2prompts
from research_agent.config import Settings
from research_agent.tools import fetch
from research_agent.tools.searxng import WebResult, WebSearchResponse
from research_agent.tools.wikimedia import Entity
from research_agent.v2 import qtree
from research_agent.v2 import telemetry as v2_telemetry
from research_agent.v2.graph import RECURSION_LIMIT, build_graph

SETTINGS = Settings(llm_base_url="http://unused/v1", llm_model="m", llm_api_key="k", searxng_url="http://unused")
TOWER = Entity("Q1", "東京タワー", "東京都港区の電波塔", 50)
W1, W2, W3 = "https://ja.wikipedia.org/wiki/東京タワー", "https://bad.example/tower", "https://www.example.org/tower"
BODY = {
    W1: "東京タワーは東京都港区芝公園にある電波塔である。高さは333メートルで、1958年に開業した。" * 3,
    W2: "東京タワーの高さは333メートルとされる。港区にある。観光名所として知られている電波塔の一つである。" * 3,
    W3: "東京タワーの高さは333mで、展望台がある。開業は1958年12月23日。東京の観光の名所として人気がある。" * 3,
}
FACTS = {   # ページの題 → 取り出す事実（V1.0 の EXTRACT_SCHEMA の形）
    "東京タワー - Wikipedia": [{"text": "高さは 333 m", "quote": "高さは333メートル", "aspect": "高さ"},
                              {"text": "東京都港区芝公園にある", "quote": "東京都港区芝公園にある", "aspect": "所在地"}],
    "塔の雑学": [{"text": "高さは 334 m", "quote": "高さは333メートルとされる", "aspect": "高さ"}],   # 文の数が引用にない
    "東京タワーの案内": [{"text": "高さは 333 m", "quote": "東京タワーの高さは333mで", "aspect": "高さ"},   # 引用は 10 文字以上（V1.0 の照合）
                        {"text": "1958年12月23日に開業", "quote": "開業は1958年12月23日", "aspect": "開業"}],
}
TITLES = {W1: "東京タワー - Wikipedia", W2: "塔の雑学", W3: "東京タワーの案内"}


class FakeLLM:
    def __init__(self, entities: list[Entity] | None = None, target: str = "Q1", verdict: str = "yes", shape: dict | None = None):
        self.entities, self.target, self.verdict = entities or [TOWER], target, verdict
        self.shape = shape or {"shape": "single", "targets": [], "compare": [], "title": "", "shape_reason": "対象が 1 つ"}
        self.calls: list[str] = []

    def chat_json(self, system, user, schema, temperature=0.2):
        name = next(k for mod in (prompts, v2prompts) for k, v in vars(mod).items() if v is system and k.endswith("_SYSTEM"))
        self.calls.append(name)
        if name in ("FEASIBILITY_SYSTEM", "ANALYZE_SYSTEM"):
            out = {"verdict": self.verdict, "reason": "公開情報で調べられる" if self.verdict == "yes" else "個人の秘密",
                   "infeasible_parts": [] if self.verdict == "yes" else ["全部"], "suggestions": []}
            return {**out, **self.shape} if name == "ANALYZE_SYSTEM" else out
        if name == "UPDATE_SYSTEM":
            return {"known": [], "unknown": [], "candidate_ids": [e.id for e in self.entities], "target_id": self.target,
                    "target_evidence": "", "specific_subject": "", "specific_evidence": ""}
        if name == "CLASSIFY_SYSTEM":
            return {"subject_type": "場所・建造物", "aspects": [{"name": "高さ", "words": "高さ"}, {"name": "所在地", "words": "所在地"},
                                                               {"name": "開業", "words": "開業"}]}
        if name == "EXTRACT_SYSTEM":
            title = json.loads(user)["ページのタイトル"]
            return {"facts": [{**f, "about": prompts.ABOUT_TARGET} for f in FACTS.get(title, [])], "other_entity": "",
                    "features": [], "new_terms": [], "page_tier": {"adjust": "そのまま", "reason": ""}}
        if name == "CONFLICT_SYSTEM":
            return {"conflicts": []}
        if name == "MATCH_SYSTEM":
            return {"matched_ids": []}
        raise AssertionError(f"想定していない呼び出し: {name}")

    def chat_text(self, system, user, temperature=0.3):
        self.calls.append("RESPOND_SYSTEM")
        return "東京タワーの高さは 333 m です [1]。"


def _patches(entities):
    web = WebSearchResponse(results=[WebResult(TITLES[u], u, BODY[u][:40], ["brave"]) for u in (W1, W2, W3)])
    pages = {u: fetch.Page(u, title=TITLES[u], text=BODY[u], ok=True) for u in BODY}
    stack = ExitStack()
    for target, kw in (("research_agent.agent.nodes.wikimedia.search_entities", {"return_value": entities}),
                       ("research_agent.agent.nodes.wikimedia.get_entities", {"return_value": {e.id: e for e in entities}}),
                       ("research_agent.agent.nodes.searxng.web_search", {"return_value": web}),
                       ("research_agent.agent.nodes.fetch.fetch_page", {"side_effect": lambda u, *a, **k: pages.get(u, fetch.Page(u, reason="なし"))})):
        stack.enter_context(patch(target, **kw))
    return stack


def _run(graph, payload, thread="t1"):
    events, updates = [], []
    config = {"configurable": {"thread_id": thread}, "recursion_limit": RECURSION_LIMIT}
    for mode, chunk in graph.stream(payload, config, stream_mode=["custom", "updates"]):
        (events if mode == "custom" else updates).append(chunk)
    return events, updates, graph.get_state(config).values


def setup_module():
    v2_telemetry.install()


def teardown_module():
    v2_telemetry.uninstall()


def test_a_single_target_request_goes_through_the_question_tree_to_a_v1_style_report():
    llm = FakeLLM()
    with _patches([TOWER]):
        graph = build_graph(SETTINGS, llm)
        events, _, state = _run(graph, {"request": "東京タワーの高さ", "settings": {"images": False}})
    types = [e["type"] for e in events]
    # 報告まで進み、V1.0 の書き方で書いた（報告の LLM は 1 回）
    assert "東京タワーの高さは 333 m" in state["answer"] and llm.calls.count("RESPOND_SYSTEM") == 1
    # V1.0 の判断の LLM（DECIDE_SYSTEM）は呼ばない。次の手順は行動計画が決める
    assert "DECIDE_SYSTEM" not in llm.calls
    # 問いの木: 依頼に出てくる「高さ」は必須で、2 つのサイトで確認済み → 回答済み
    leaves = {q["predicate"]: q for q in qtree.leaves(state["qtree"])}
    assert leaves["高さ"]["weight"] == qtree.MUST and leaves["高さ"]["status"] == qtree.ANSWERED
    # 値の照合: 「334 m」は引用（333メートル）にないので捨てた
    assert [f["text"] for f in state["rejected"]] == ["高さは 334 m"] and state["rejected"][0]["missing"] == ["334"]
    assert all(f["text"] != "高さは 334 m" for f in state["verified"])
    # 葉の答え: 同じ値の事実は 1 つにまとめ、根拠は 2 つ
    assert [(a["value"], len(a["evidence"])) for a in leaves["高さ"]["answers"]] == [("高さは 333 m", 2)]
    # 画面へ送る最後の question.update に、答えと根拠が入っている
    sent = [e for e in events if e["type"] == "question.update" and e["qid"] == leaves["高さ"]["id"]][-1]
    assert sent["answers"] == leaves["高さ"]["answers"] and sent["status"] == qtree.ANSWERED
    # 画面へ: 問いの木・行動計画・判断（手順の id 付き）・値の照合
    assert types.count("question.created") == 4 and "action_plan" in types and "value.rejected" in types
    decisions = [e for e in events if e["type"] == "decision"]
    # 最初（対象を特定する検索）と最後（報告）は計画の外。その間の判断は、どれも行動計画の手順を指す
    assert decisions[0]["plan_step"] == "" and decisions[-1]["action"] == "respond" and decisions[-1]["plan_step"] == ""
    assert decisions[1:-1] and all(e["plan_step"].startswith("a") for e in decisions[1:-1])
    # 作業の名前は V1.0 と同じ（作業記録の画面を V1.0 の部品で描けるように）
    assert {e["node"] for e in events if e["type"] == "step.start"} <= {
        "check_feasibility", "decide", "search", "read_pages", "check_conflicts", "find_images", "ask_user", "respond"}
    # 必須・標準の観点が目標に届いたら、残りの観点を狙う手順は飛ばして早く終える
    skipped = [e for e in events if e["type"] == "plan.update" and e.get("status") == "飛ばした"]
    assert any(e["result"]["why"] == "目標に届いた" for e in skipped)


def test_an_ambiguous_name_is_asked_and_the_answer_continues_the_run():
    a, b = Entity("Q308", "水星", "太陽系の惑星", 50), Entity("Q925", "水星", "元素（水銀）", 50)
    llm = FakeLLM([a, b], target="")
    with _patches([a, b]):
        graph = build_graph(SETTINGS, llm)
        events, updates, state = _run(graph, {"request": "水星について", "settings": {"images": False}}, "t2")
        assert any("__interrupt__" in u for u in updates)
        question = [e for e in events if e["type"] == "question"][0]["question"]
        assert "1. 水星（太陽系の惑星）" in question
        events2, _, state = _run(graph, Command(resume="1"), "t2")
    assert state["target"]["id"] == "Q308" and state["answer"]
    assert {q["subject"] for q in qtree.leaves(state["qtree"])} == {"水星"}


def test_an_infeasible_request_gets_the_v1_report():
    llm = FakeLLM(verdict="no")
    with _patches([TOWER]):
        _, _, state = _run(build_graph(SETTINGS, llm), {"request": "隣の家の暗証番号", "settings": {"images": False}}, "t3")
    assert "UPDATE_SYSTEM" not in llm.calls and state["answer"] and "qtree" not in state
