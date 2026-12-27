"""V2.0 S2: 複数の対象を比べる依頼（仕様書 1.2 の compare・5.10）を、偽物の LLM・検索・ページで最初から最後まで通す。"""

from __future__ import annotations

import json
from contextlib import ExitStack
from unittest.mock import patch

from research_agent.agent import prompts
from research_agent.tools import fetch
from research_agent.tools.searxng import WebResult, WebSearchResponse
from research_agent.tools.wikimedia import Entity
from research_agent.v2 import action_plan as ap
from research_agent.v2 import prompts as v2prompts
from research_agent.v2 import qtree
from research_agent.v2 import telemetry as v2_telemetry
from research_agent.v2.graph import build_graph

import test_graph as G   # noqa: E402

H1, H2 = Entity("Q100", "はやぶさ", "小惑星探査機", 40), Entity("Q200", "はやぶさ2", "小惑星探査機", 40)
P = {  # URL → (題, 本文)
    "https://ja.wikipedia.org/wiki/はやぶさ": ("はやぶさ - Wikipedia", "はやぶさは2003年5月9日に打ち上げられた小惑星探査機である。小惑星イトカワから試料を持ち帰ることを目的とした。" * 2),
    "https://www.example.org/hayabusa": ("探査機の雑学", "日本の探査機について。はやぶさの打ち上げは2003年5月9日だった。数々の困難を乗り越えて地球に帰還した。" * 2),
    "https://ja.wikipedia.org/wiki/はやぶさ2": ("はやぶさ2 - Wikipedia", "はやぶさ2は2014年12月3日に打ち上げられた小惑星探査機である。はやぶさの後継機として開発された。" * 2),
    "https://www.example.net/hayabusa2": ("はやぶさ2の解説", "はやぶさ2の解説。小惑星リュウグウの試料を採取することが目的である。2020年に地球へ試料を届けた。" * 2),
}
FACTS = {
    "はやぶさ - Wikipedia": [{"text": "2003年に打ち上げ", "quote": "はやぶさは2003年5月9日に打ち上げられた", "aspect": "打ち上げ年"},
                            {"text": "小惑星イトカワの試料を持ち帰る", "quote": "小惑星イトカワから試料を持ち帰ることを目的とした", "aspect": "目的"}],
    "探査機の雑学": [{"text": "2003年に打ち上げ", "quote": "はやぶさの打ち上げは2003年5月9日だった", "aspect": "打ち上げ年"}],
    "はやぶさ2 - Wikipedia": [{"text": "2014年に打ち上げ", "quote": "はやぶさ2は2014年12月3日に打ち上げられた", "aspect": "打ち上げ年"}],
    "はやぶさ2の解説": [{"text": "リュウグウの試料を採取する", "quote": "小惑星リュウグウの試料を採取することが目的である", "aspect": "目的"}],
}
SHAPE = {"shape": "compare", "targets": ["はやぶさ", "はやぶさ2"], "compare": ["打ち上げ年", "目的"],
         "title": "はやぶさとはやぶさ2の比較", "shape_reason": "2 つの探査機を比べる"}


class MultiLLM(G.FakeLLM):
    def __init__(self):
        super().__init__(shape=SHAPE)

    def chat_json(self, system, user, schema, temperature=0.2):
        if system in (prompts.UPDATE_SYSTEM, v2prompts.UPDATE_SYSTEM):
            items = json.loads(user)["Wikidata の項目"]
            self.calls.append("UPDATE_SYSTEM")
            return {"known": [], "unknown": [], "candidate_ids": [i["id"] for i in items], "target_id": items[0]["id"] if items else "",
                    "target_evidence": "", "specific_subject": "", "specific_evidence": ""}
        if system is v2prompts.CLASSIFY_MANY_SYSTEM:
            self.calls.append("CLASSIFY_MANY_SYSTEM")
            return {"targets": [{"target": n, "subject_type": "製品・機械", "why": "探査機",
                                 "aspects": [{"name": "打ち上げ年", "words": "打ち上げ"}, {"name": "目的", "words": "目的"}]}
                                for n in ("はやぶさ", "はやぶさ2")]}
        if system is prompts.EXTRACT_SYSTEM:
            self.calls.append("EXTRACT_SYSTEM")
            title = json.loads(user)["ページのタイトル"]
            return {"facts": [{**f, "about": prompts.ABOUT_TARGET} for f in FACTS.get(title, [])], "other_entity": "",
                    "features": [], "new_terms": [], "page_tier": {"adjust": "そのまま", "reason": ""}}
        return super().chat_json(system, user, schema, temperature)

    def chat_text(self, system, user, temperature=0.3):
        if system is v2prompts.SYNTHESIZE_SYSTEM:
            self.calls.append("SYNTHESIZE_SYSTEM")
            return "はやぶさは2003年に、はやぶさ2は2014年に打ち上げられた [1][3]。"
        self.calls.append("RESPOND_SYSTEM")
        target = json.loads(user)["特定できた対象"] or {}
        return f"{target.get('label', '')}について確かめたことをまとめた [1]。"


def _patches():
    def entities(name, limit=8):
        return [H2] if "はやぶさ2" in name else [H1]

    def web(base_url, query, *a, **k):          # searxng.web_search(base_url, query, limit=...)
        urls =[u for u in P if ("はやぶさ2" in u or "hayabusa2" in u) == ("はやぶさ2" in query)]
        return WebSearchResponse(results=[WebResult(P[u][0], u, P[u][1][:40], ["brave"]) for u in urls])

    pages = {u: fetch.Page(u, title=t, text=b, ok=True) for u, (t, b) in P.items()}
    stack = ExitStack()
    for target, kw in (("research_agent.agent.nodes.wikimedia.search_entities", {"side_effect": entities}),
                       ("research_agent.agent.nodes.wikimedia.get_entities", {"side_effect": lambda ids: {e.id: e for e in (H1, H2) if e.id in ids}}),
                       ("research_agent.agent.nodes.searxng.web_search", {"side_effect": web}),
                       ("research_agent.agent.nodes.fetch.fetch_page", {"side_effect": lambda u, *a, **k: pages.get(u, fetch.Page(u, reason="なし"))})):
        stack.enter_context(patch(target, **kw))
    return stack


def setup_module():
    v2_telemetry.install()


def teardown_module():
    v2_telemetry.uninstall()


def test_comparing_two_subjects_makes_one_task_each_and_a_comparison_report():
    llm = MultiLLM()
    with _patches():
        events, _, s = G._run(build_graph(G.SETTINGS, llm), {"request": "はやぶさとはやぶさ2の打ち上げ年と目的を比べて",
                                                              "settings": {"images": False}}, "m1")
    # 作業: 対象ごとに 1 つ。対象は Wikidata の候補で決まる
    assert s["shape"] == "compare" and s["task_order"] == ["t1", "t2"]
    assert [s["tasks"][t]["target"]["id"] for t in s["task_order"]] == ["Q100", "Q200"]
    assert llm.calls.count("ANALYZE_SYSTEM") == 1 and llm.calls.count("CLASSIFY_MANY_SYSTEM") == 1   # 判定と分類は 1 回ずつ
    # 問いの木: 根 → 作業 2 つ → 比べる観点の葉（必須）2 つずつ
    assert [q["task"] for q in qtree.tasks(s["qtree"])] == ["t1", "t2"]
    assert sorted((q["task"], q["predicate"], q["weight"]) for q in qtree.leaves(s["qtree"])) == [
        ("t1", "打ち上げ年", "必須"), ("t1", "目的", "必須"), ("t2", "打ち上げ年", "必須"), ("t2", "目的", "必須")]
    # 報告: 結論・比較表・対象ごとの節。出典番号は依頼全体で通し番号
    answer = s["answer"]
    for h in ("## はやぶさとはやぶさ2の比較", "### 結論", "### 比較表", "### はやぶさ\n", "### はやぶさ2\n", "### 出典"):
        assert h in answer, h
    assert "| 対象 | 打ち上げ年 | 目的 |" in answer
    row1 = next(line for line in answer.splitlines() if line.startswith("| はやぶさ |"))
    row2 = next(line for line in answer.splitlines() if line.startswith("| はやぶさ2 |"))
    assert "2003年に打ち上げ [" in row1 and "小惑星イトカワ" in row1
    assert "2014年に打ち上げ [" in row2 and "リュウグウ" in row2
    # 葉の答え: 対象ごとに分かれる。はやぶさの打ち上げ年は 2 つのサイトで確かめた
    assert {q["subject"] for q in qtree.leaves(s["qtree"])} == {"はやぶさ", "はやぶさ2"}
    launch1 = qtree.leaf(s["qtree"], "t1", "打ち上げ年")["answers"]
    assert len(launch1) == 1 and len(launch1[0]["evidence"]) == 2
    # 結果: 事実に作業の id が付く
    assert {f["task"] for f in s["verified"]} == {"t1", "t2"}


def test_events_carry_the_task_and_the_plan_borrows_sites_across_tasks():
    with _patches():
        events, _, s = G._run(build_graph(G.SETTINGS, MultiLLM()), {"request": "はやぶさとはやぶさ2の打ち上げ年と目的を比べて",
                                                                    "settings": {"images": False}}, "m2")
    created = [e for e in events if e["type"] == "task.created"]
    assert [e["task_id"] for e in created] == ["t1", "t2"]
    # 作業の中の Action のイベントには、その作業の id が付く（画面が作業ごとに絞って描くため。仕様書 7.1）
    searches = [e for e in events if e["type"] == "search.start"]
    assert {e.get("task_id") for e in searches} == {"t1", "t2"}
    assert all(e.get("task_id") for e in events if e["type"] == "page.done")
    assert {e["task_id"] for e in events if e["type"] == "task.end"} == {"t1", "t2"}
    table = [e for e in events if e["type"] == "compare.table"][0]
    assert table["columns"] == ["打ち上げ年", "目的"] and [r["task_id"] for r in table["rows"]] == ["t1", "t2"]
    # 横の流用: はやぶさの「目的」は Wikipedia（Tier 2）で取れたので、はやぶさ2 の「目的」も同じサイトで探す手順を足した
    borrowed = [st for st in s["plan"]["steps"] if st["origin"] == "横の流用" and st["kind"] == "search"]
    assert borrowed and borrowed[0]["task"] == "t2" and borrowed[0]["args"]["site"] == "ja.wikipedia.org"
    assert borrowed[0]["args"]["query"].endswith("site:ja.wikipedia.org")
    # 時間: 作業の数で上限を広げ、見積もりの比で作業に配った
    assert s["settings"]["max_seconds"] == 300 + 420 * 2
    assert set(s["plan"]["budgets"]) == {"t1", "t2"}
    assert all(st["status"] != ap.PLANNED for st in s["plan"]["steps"])


# ---- 再レビュー P1-1: 本文・比較表・成果物の出典番号が、同じ表から作られる ----

import re  # noqa: E402

import pytest  # noqa: E402

from research_agent.agents.research_v2 import result_of  # noqa: E402
from research_agent.tools.wikimedia import WikiSummary  # noqa: E402

WIKI_A, WIKI_B = "https://ja.wikipedia.org/wiki/はやぶさ", "https://ja.wikipedia.org/wiki/はやぶさ2"
SUMMARIES = {
    # 概要が、事実を取ったページと別（概要 A・概要 B・根拠…の順に並ぶ。前は成果物で番号がずれた）
    "separate": {"Q100": "https://ja.wikipedia.org/wiki/概要A", "Q200": "https://ja.wikipedia.org/wiki/概要B"},
    # 概要が、事実を取ったページと同じ
    "overlap": {"Q100": WIKI_A, "Q200": WIKI_B},
    # 2 つの対象が同じ概要のページを使う
    "shared": {"Q100": "https://ja.wikipedia.org/wiki/小惑星探査機", "Q200": "https://ja.wikipedia.org/wiki/小惑星探査機"},
}


def _report_numbers(answer: str) -> dict[int, str]:
    section = answer.split("### 出典", 1)[1]
    return {int(n): url for n, url in re.findall(r"^\[(\d+)\] .* — (\S+)$", section, flags=re.M)}


@pytest.mark.parametrize("case", list(SUMMARIES))
def test_report_numbers_comparison_ids_and_artifacts_use_one_source_table(case):
    def summary(entity_id, *a, **k):
        url = SUMMARIES[case][entity_id]
        return WikiSummary(url.rsplit("/", 1)[1], "小惑星探査機の概要。", url)

    with _patches(), patch("research_agent.agent.nodes.wikimedia.summary_for_entity", side_effect=summary):
        _, _, s = G._run(build_graph(G.SETTINGS, MultiLLM()), {"request": "はやぶさとはやぶさ2の打ち上げ年と目的を比べて",
                                                               "settings": {"images": False}}, f"src-{case}")
    numbers = _report_numbers(s["answer"])
    body = s["answer"].split("### 出典", 1)[0]
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", body)}
    assert cited and cited <= set(numbers), (cited, numbers)                 # 本文の番号は、どれも出典の一覧にある
    summary_urls = set(SUMMARIES[case].values())
    assert summary_urls <= set(numbers.values())                              # 各対象の概要も出典に並ぶ

    arts = {a["kind"]: a["data"] for a in result_of(s)["artifacts"]}
    by_id = {x["id"]: x["url"] for x in arts["research/v1:sources"]}
    assert by_id == {f"s{n}": url for n, url in numbers.items()}             # 成果物の s{n} = 本文の [n]
    cells = [c for row in arts["research/v2:comparison"]["rows"] for c in row["cells"]]
    ids = [i for c in cells for i in c["source_ids"]]
    assert ids and all(i in by_id for i in ids)                               # 比較表の出典 ID は、どれも成果物の出典にある
    for f in arts["research/v1:facts"]:                                       # 事実の出典 ID は、その事実の URL を指す
        assert by_id[f["source_id"]] == f["url"], f
    row1 = next(r for r in arts["research/v2:comparison"]["rows"] if r["entity"] == "はやぶさ")
    launch = row1["cells"][0]
    assert {by_id[i] for i in launch["source_ids"]} <= {WIKI_A, "https://www.example.org/hayabusa"}   # はやぶさの根拠だけを指す
