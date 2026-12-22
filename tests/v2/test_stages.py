"""V2.0 S3: 段をたどる依頼（chain）・条件に合う対象を探す依頼（enumerate）・別の道筋・途中の同名の確かめ・計画の確かめを、
偽物の LLM・検索・ページで最初から最後まで通す。"""

from __future__ import annotations

import json
from contextlib import ExitStack
from unittest.mock import patch

from langgraph.types import Command

from research_agent.agent import prompts
from research_agent.tools import fetch
from research_agent.tools.searxng import WebResult, WebSearchResponse
from research_agent.tools.wikimedia import Entity
from research_agent.v2 import action_plan as ap
from research_agent.v2 import plan_review, qtree, stages
from research_agent.v2 import prompts as v2p
from research_agent.v2 import telemetry as v2_telemetry
from research_agent.v2.graph import build_graph

import test_graph as G   # noqa: E402


def setup_module():
    v2_telemetry.install()


def teardown_module():
    v2_telemetry.uninstall()


class World:
    """ページ（URL → 題・本文・取り出す事実）と、言葉ごとの検索結果。LLM の答えもここから作る。"""

    def __init__(self, pages: dict, analyze: dict, entities: dict[str, list[Entity]] | None = None, **answers):
        self.pages, self.analyze, self.entities, self.answers = pages, analyze, entities or {}, answers
        self.calls: list[str] = []
        self.queries: list[str] = []

    # ---- LLM ----
    def chat_json(self, system, user, schema, temperature=0.2, **kw):
        name = next(k for mod in (prompts, v2p) for k, v in vars(mod).items() if v is system and k.endswith("_SYSTEM"))
        self.calls.append(name)
        if name in self.answers:
            return self.answers[name](json.loads(user))
        if name in ("ANALYZE_SYSTEM", "ANALYZE_FILES_SYSTEM"):
            return {"verdict": "yes", "reason": "", "infeasible_parts": [], "suggestions": [], "targets": [], "compare": [], "chain": [],
                    "list": {"type": "", "max_items": 0, "criteria": []}, "title": "題", "shape_reason": "", **self.analyze}
        data = json.loads(user)
        if name == "UPDATE_SYSTEM":
            ids = [i["id"] for i in data["Wikidata の項目"]]
            return {"known": [], "unknown": [], "candidate_ids": ids, "target_id": ids[0] if ids else "", "target_evidence": "",
                    "specific_subject": "", "specific_evidence": ""}
        if name == "SUBJECT_FIX_SYSTEM":
            return {"specific_subject": ""}
        if name == "CLASSIFY_SYSTEM":
            return {"subject_type": "その他", "aspects": [{"name": n, "words": n} for n in ("概要", "特徴", "歴史")]}
        if name == "CLASSIFY_MANY_SYSTEM":
            return {"targets": [{"target": t["名前"], "subject_type": "その他", "why": "", "aspects": [{"name": c, "words": c} for c in data["比べる観点"]]}
                                for t in data["対象"]]}
        if name == "EXTRACT_SYSTEM":
            page = next((p for p in self.pages.values() if p["title"] == data["ページのタイトル"]), {})
            facts = [f for f in page.get("facts", []) if f["aspect"] in data["調べる観点"] and f.get("of", "") in ("", data["調査対象"].split("（")[0])]
            return {"facts": [{**{k: f[k] for k in ("text", "quote", "aspect")}, "about": prompts.ABOUT_TARGET} for f in facts],
                    "other_entity": page.get("other", ""), "features": [], "new_terms": [], "page_tier": {"adjust": "そのまま", "reason": ""}}
        if name == "LIST_SYSTEM":
            page = next(p for p in self.pages.values() if p["title"] == data["ページのタイトル"])
            return {"items": page.get("items", [])}
        if name == "CONFLICT_SYSTEM":
            return {"conflicts": []}
        if name == "ALT_SYSTEM":
            return {"paths": []}
        raise AssertionError(f"想定していない呼び出し: {name}")

    def chat_text(self, system, user, temperature=0.3):
        self.calls.append("SYNTHESIZE_SYSTEM" if system is v2p.SYNTHESIZE_SYSTEM else "RESPOND_SYSTEM")
        return "確かめたことをまとめた [1]。"

    # ---- 検索とページ ----
    def patches(self):
        def web(_base, query, *a, **k):
            self.queries.append(query)
            hit = [u for u, p in self.pages.items() if any(all(w in query for w in q.split()) for q in p["on"])]
            return WebSearchResponse(results=[WebResult(self.pages[u]["title"], u, self.pages[u]["text"][:60], ["brave"]) for u in hit])

        def entities(name, limit=8):
            return next((v for k, v in self.entities.items() if k in name), [])

        every = {e.id: e for es in self.entities.values() for e in es}
        stack = ExitStack()
        for target, fn in (("research_agent.agent.nodes.wikimedia.search_entities", entities),
                           ("research_agent.agent.nodes.wikimedia.get_entities", lambda ids: {i: every[i] for i in ids if i in every}),
                           ("research_agent.agent.nodes.wikimedia.humans", lambda ids: set(ids)),
                           ("research_agent.agent.nodes.searxng.web_search", web),
                           ("research_agent.tools.wikimedia.search_pages", lambda q, **k: []),     # 一覧の検索に足す Wikipedia の検索
                           ("research_agent.agent.nodes.fetch.fetch_page", self.page)):
            stack.enter_context(patch(target, side_effect=fn))
        return stack

    def page(self, url, *a, **k):
        p = self.pages.get(url)
        return fetch.Page(url, title=p["title"], text=p["text"] * 3, ok=True) if p else fetch.Page(url, reason="なし")

    def run(self, request, thread, settings=None, files=None, graph=None, store=None):
        graph = graph or build_graph(G.SETTINGS, self, files=store)
        payload = request if isinstance(request, Command) else {
            "request": request, "settings": {"images": False, **(settings or {})}, "files": files or []}
        with self.patches():
            events, updates, state = G._run(graph, payload, thread)
        return events, updates, state, graph


def _page(title, text, on, facts=(), **kw):
    return {"title": title, "text": text, "on": on, "facts": [dict(zip(("text", "quote", "aspect"), f)) for f in facts], **kw}


# ---- 段をたどる ----

IPS = {
    "https://ja.wikipedia.org/wiki/iPS": _page("iPS細胞 - Wikipedia", "iPS細胞は山中伸弥のグループが2006年に発見した細胞である。", ["iPS細胞"],
                                              [("山中伸弥が発見した", "iPS細胞は山中伸弥のグループが2006年に発見した", "発見者")]),
    "https://www.example.org/ips": _page("iPS細胞の解説", "iPS細胞の発見者は山中伸弥である。再生医療への応用が進む。", ["iPS細胞"],
                                         [("発見者は山中伸弥", "iPS細胞の発見者は山中伸弥である", "発見者")]),
    "https://www.kyoto-u.ac.jp/yamanaka": _page("山中伸弥 - 京都大学", "山中伸弥は京都大学iPS細胞研究所の名誉所長である。", ["山中伸弥"],
                                                [("京都大学iPS細胞研究所に所属", "山中伸弥は京都大学iPS細胞研究所の名誉所長である", "所属する研究所")]),
}
CHAIN = {"shape": "chain", "chain": [{"subject": "iPS細胞", "predicate": "発見者", "var": "?x"},
                                     {"subject": "?x", "predicate": "所属する研究所", "var": "?y"}]}


def _bind(user):
    text = json.dumps(user["確かめた事実"], ensure_ascii=False)
    return {"value": "山中伸弥" if "発見" in text else "京都大学iPS細胞研究所", "fact_id": 1, "why": ""}


def test_a_chain_binds_the_first_answer_and_then_researches_the_next_stage():
    w = World(IPS, CHAIN, BIND_SYSTEM=_bind)
    events, _, s, _ = w.run("iPS細胞の発見者が所属する研究所はどこ", "c1")
    assert s["shape"] == "chain" and s["task_order"] == ["t1", "t2"] and s["bindings"] == {"?x": "山中伸弥"}
    # 2 段目は初め「待ち」で、1 段目の答えで主語が決まってから動く
    created = {e["form"]["predicate"]: e for e in events if e["type"] == "question.created" and e["combine"] == "leaf"}
    assert created["所属する研究所"]["status"] == qtree.WAITING and created["所属する研究所"]["form"]["subject"] == "?x"
    leaf = qtree.leaf(s["qtree"], "t2", "所属する研究所")
    assert leaf["subject"] == "山中伸弥" and leaf["text"].startswith("山中伸弥 の") and leaf["status"] == qtree.ANSWERED
    assert [e for e in events if e["type"] == "question.update" and e["qid"] == leaf["id"]][0]["bindings"] == {"?x": "山中伸弥"}
    assert qtree.task_node(s["qtree"], "t2")["text"].startswith("山中伸弥 の")          # 作業の問いにも名前が入る
    # 1 段目が終わるまで、2 段目の検索はしない
    first2 = next(i for i, e in enumerate(events) if e["type"] == "search.start" and e.get("task_id") == "t2")
    assert any(e["type"] == "question.update" and e["task_id"] == "t1" and e["status"] == qtree.ANSWERED for e in events[:first2])
    assert {e["task_id"]: e["depends_on"] for e in events if e["type"] == "task.created"} == {"t1": [], "t2": ["t1"]}
    # 報告: たどった段が並び、比較表は作らない
    assert "### たどった段\n1. iPS細胞 の 発見者 → 山中伸弥\n2. 山中伸弥 の 所属する研究所 → 京都大学iPS細胞研究所\n" in s["answer"]
    assert "### 比較表" not in s["answer"]                                  # 最後の段も、事実の文ではなく名前を取り出して書く


def test_a_chain_stops_when_the_name_is_not_in_the_facts():
    w = World(IPS, CHAIN, BIND_SYSTEM=lambda u: {"value": "湯川秀樹", "fact_id": 1, "why": ""})
    _, _, s, _ = w.run("iPS細胞の発見者が所属する研究所はどこ", "c2")
    assert s["bindings"] == {} and s["task_order"] == ["t1"]                 # 事実にない名前では先へ進まない
    assert qtree.leaves(s["qtree"])[1]["status"] == qtree.UNANSWERED
    assert "答えが決まらなかったため、その先の段は調べられなかった" in s["answer"] and "湯川" not in s["answer"]


def test_broken_chains_fall_back_to_a_single_subject():
    ok = [{"subject": "A", "predicate": "長", "var": "?x"}, {"subject": "?x", "predicate": "所属", "var": "?y"}]
    assert [x["depends_on"] for x in stages._stages(ok, [])] == [[], ["t1"]]
    assert stages._stages(ok[:1], []) == []                                                            # 1 段だけ
    assert stages._stages([ok[0], {**ok[1], "subject": "?z"}], []) == []                               # 決まらない変数
    assert stages._stages([ok[0], {**ok[1], "subject": "B"}], []) == []                                # 前の段を使わない
    out = stages.analyze({"shape": "chain", "chain": ok[:1]}, [], 6, "A の長")
    assert out["shape"] == "single" and out["targets"] == [{"label": "", "request": "A の長"}]


# ---- 条件に合う対象を探す ----

def _item(name, quote, year="", yq=""):
    return {"name": name, "quote": quote, "conditions": [{"predicate": "設立年", "text": f"{year}年に設立", "quote": yq}] if year else []}


VENTURES = {
    "https://www.example.org/list": _page(
        "宇宙ベンチャー一覧", "宇宙ベンチャーの一覧。アルファ社は2021年に設立された宇宙ベンチャーである。ベータ社は2015年に設立された宇宙ベンチャーである。"
        "ガンマ社は宇宙ベンチャーとして知られる。", ["宇宙ベンチャー"],
        items=[_item("アルファ社", "アルファ社は2021年に設立された宇宙ベンチャーである", "2021", "アルファ社は2021年に設立された"),
               _item("ベータ社", "ベータ社は2015年に設立された宇宙ベンチャーである", "2015", "ベータ社は2015年に設立された"),
               _item("デルタ社", "デルタ社は2022年に設立された")]),       # 本文にない → 捨てる
    "https://www.example.net/news": _page("宇宙の話題", "宇宙ベンチャーのガンマ社が新しい衛星を打ち上げた。", ["宇宙ベンチャー 一覧"],
                                          items=[_item("ガンマ社", "宇宙ベンチャーのガンマ社が新しい衛星を打ち上げた")]),
    "https://www.jaxa.jp/alpha": _page("アルファ社の紹介", "アルファ社は2021年に設立された。小型衛星を開発する事業を行う。", ["アルファ社"],
                                       [("2021年に設立", "アルファ社は2021年に設立された", "設立年"),
                                        ("小型衛星を開発する", "小型衛星を開発する事業を行う", "事業")]),
    "https://www.jaxa.jp/beta": _page("ベータ社の紹介", "ベータ社は2015年に設立された。ロケットを開発する事業を行う。", ["ベータ社"],
                                      [("2015年に設立", "ベータ社は2015年に設立された", "設立年")]),
    "https://www.jaxa.jp/gamma": _page("ガンマ社の紹介", "ガンマ社は衛星の画像を解析する事業を行う会社である。", ["ガンマ社"],
                                       [("衛星の画像を解析する", "ガンマ社は衛星の画像を解析する事業を行う", "事業")]),
}
FIND = {"shape": "enumerate", "compare": ["事業"], "list": {
    "type": "宇宙ベンチャー", "max_items": 2, "criteria": [{"predicate": "設立年", "condition": "2020年以降"}]}}


def _condition(user):
    ok = any("2021" in f for f in user["確かめた事実"])
    return {"conditions": [{"predicate": "設立年", "verdict": "満たす" if ok else "満たさない", "why": ""}]}


def test_enumerate_finds_items_researches_each_and_keeps_only_confirmed_ones():
    w = World(VENTURES, FIND, CONDITION_SYSTEM=_condition)
    events, _, s, _ = w.run("2020年以降に設立された宇宙ベンチャーを2社挙げて事業を調べて", "e1")
    assert s["shape"] == "enumerate"
    listed = qtree.leaf(s["qtree"], "t1", qtree.LIST_PREDICATE)
    assert listed["kind"] == "list" and [a["value"] for a in listed["answers"]] == ["アルファ社", "ベータ社", "ガンマ社"]    # デルタ社は本文にない
    # 見つけた対象ごとに作業が生え、条件に合わない・確かめられない対象は本文から外れて、次の候補を試す
    spawned = [e for e in events if e["type"] == "task.created" and e["spawned_from"] == "t1"]
    assert [e["title"] for e in spawned] == ["アルファ社を調べる", "ベータ社を調べる", "ガンマ社を調べる"]
    assert s["task_order"] == ["t1", "t2"] and set(s["excluded"]) == {"t3", "t4"}
    assert "満たさない" in s["excluded"]["t3"] and "確かめられなかった" in s["excluded"]["t4"]
    table, left = s["answer"].split("### 条件に合うと確かめられなかった候補")
    assert "| 対象 | 設立年 | 事業 |" in table and "| アルファ社 | 2021年に設立 [" in table and "ベータ社" not in table
    assert "ベータ社: 設立年（2020年以降）を満たさない" in left and "ガンマ社: 設立年（2020年以降）を確かめられなかった" in left
    assert "依頼の 2 件のうち、条件に合うと確かめられたのは 1 件でした" in left
    # 外した対象の問いは木に残り、数えない
    gone = [q for q in s["qtree"].values() if q.get("disabled")]
    assert {q["task"] for q in gone} == {"t3", "t4"} and all(q["task"] in ("t1", "t2") for q in qtree.leaves(s["qtree"]))
    assert {e["task_id"]: e["status"] for e in events if e["type"] == "task.end"}["t3"] == "条件に合わない"


def test_enumerate_says_so_when_nothing_is_found():
    w = World({}, FIND)
    _, _, s, _ = w.run("宇宙ベンチャーを2社挙げて", "e2")
    assert s["task_order"] == ["t1"] and "条件に合う対象は見つかりませんでした。" in s["answer"]
    assert "RESPOND_SYSTEM" not in w.calls                                     # 材料がないのに LLM に書かせない


def test_enumerate_tries_another_wording_before_giving_up():
    # 依頼の言葉（宇宙ベンチャー）では一覧が見つからず、別の言葉（宇宙スタートアップ）で見つかる（2026-12-19 の世界自然遺産で、0 件のまま諦めていた）
    pages = {"https://www.example.org/list": _page(
        "宇宙スタートアップ一覧", "アルファ社は2021年に設立された宇宙ベンチャーである。", ["宇宙スタートアップ"],
        items=[_item("アルファ社", "アルファ社は2021年に設立された宇宙ベンチャーである", "2021", "アルファ社は2021年に設立された")]),
        "https://www.jaxa.jp/alpha": VENTURES["https://www.jaxa.jp/alpha"]}
    w = World(pages, {**FIND, "list": {**FIND["list"], "max_items": 1}}, CONDITION_SYSTEM=_condition,
              ALT_SYSTEM=lambda u: {"paths": [{"qid": q["qid"], "query": "宇宙スタートアップ 一覧", "why": "別の呼び方で探す"}
                                              for q in u["答えの見つからない問い"]]})
    _, _, s, _ = w.run("2020年以降に設立された宇宙ベンチャーを1社挙げて", "e3")
    assert w.calls.count("ALT_SYSTEM") == 1 and "宇宙スタートアップ 一覧" in w.queries
    alt = [st for st in s["plan"]["steps"] if st["origin"] == "別の道筋"]
    assert [st["kind"] for st in alt] == ["list_search", "list"]
    assert [s["labels"][t] for t in s["task_order"]] == ["宇宙ベンチャー", "アルファ社"]


# ---- 別の道筋・同名の確かめ ----

def test_an_unanswered_must_question_gets_one_alternative_path():
    tower = Entity("Q1", "オカタワー", "展望台", 50)
    pages = {"https://www.example.org/a": _page("オカタワーの案内", "オカタワーは公園にある展望台である。眺めがよいことで知られている。", ["オカタワー"]),
             "https://www.city.example.lg.jp/b": _page("オカタワー 年報", "オカタワーの来場者は年に5万人である。市が毎年公表している。", ["年報"],
                                                       [("来場者は年に5万人", "オカタワーの来場者は年に5万人である", "来場者数")])}
    w = World(pages, {"shape": "single"}, {"オカタワー": [tower]},
              CLASSIFY_SYSTEM=lambda u: {"subject_type": "その他", "aspects": [{"name": n, "words": n} for n in ("来場者数", "概要", "歴史")]},
              ALT_SYSTEM=lambda u: {"paths": [{"qid": q["qid"], "query": "オカタワー 年報", "why": "市の年報を探す"} for q in u["答えの見つからない問い"]]})
    events, _, s, _ = w.run("オカタワーの来場者数", "a1")
    assert w.calls.count("ALT_SYSTEM") == 1 and "オカタワー 年報" in w.queries
    alt = [st for st in s["plan"]["steps"] if st["origin"] == "別の道筋"]
    assert [st["kind"] for st in alt] == ["search", "read"] and alt[0]["why"] == "別の道筋: 市の年報を探す"
    assert qtree.leaf(s["qtree"], "t1", "来場者数")["answers"][0]["value"] == "来場者は年に5万人"


RENEWED = {"https://www.example.org/a": _page("オカタワーの案内", "オカタワーは公園にある展望台である。2023年に改修工事が行われた。", ["オカタワー"],
                                              [("2023年に改修工事が行われた", "2023年に改修工事が行われた", "歴史")]),
           "https://www.city.example.lg.jp/r": _page("オカタワー 改修の記録", "オカタワーの改修工事で展望室が2倍に広がった。市が公表した。", ["改修"],
                                                     [("改修で展望室が2倍に広がった", "オカタワーの改修工事で展望室が2倍に広がった", "改修工事の内容")])}


def _replan(user):
    assert any("改修工事" in f for f in user["新しく分かった事実"]) and user["今の問い"]
    return {"questions": [{"predicate": "改修工事の内容", "words": "改修", "needed": True, "why": "2023年に改修されたと分かった"},
                          {"predicate": "入場料", "words": "料金", "needed": True, "why": "事実にない"},        # 依頼にも事実にもない
                          {"predicate": "歴史", "words": "沿革", "needed": False, "why": "今の問いと同じ"}]}


def test_a_new_question_found_while_reading_is_added_to_the_tree_and_the_plan():
    tower = Entity("Q1", "オカタワー", "展望台", 50)
    w = World(RENEWED, {"shape": "single"}, {"オカタワー": [tower]}, REPLAN_SYSTEM=_replan)
    events, _, s, _ = w.run("オカタワーについて", "n1")
    assert w.calls.count("REPLAN_SYSTEM") == 1                                  # 作業ごとに 1 回だけ
    new = qtree.leaf(s["qtree"], "t1", "改修工事の内容")
    assert new and new["origin"] == "見直し" and new["weight"] == qtree.STANDARD and new["status"] == qtree.ANSWERED
    assert new["answers"][0]["value"] == "改修で展望室が2倍に広がった"
    assert not qtree.leaf(s["qtree"], "t1", "入場料") and sum(q["predicate"] == "歴史" for q in qtree.leaves(s["qtree"])) == 1
    added = [st for st in s["plan"]["steps"] if st["origin"] == "見直し"]
    assert [st["kind"] for st in added] == ["read", "search", "read"] and added[1]["args"]["query"] == "オカタワー 改修"
    assert added[0]["args"]["urls"] == ["https://www.example.org/a"] and added[0]["status"] == ap.EMPTY   # きっかけのページには答えがない
    assert "オカタワー 改修" in w.queries and s["new_questions"] == 1
    record = s["plan"]["replans"][0]
    assert record["added"] == ["改修工事の内容"] and record["dropped"] == {"入場料": "依頼にも事実にも出てこない", "歴史": "今の問いと重なる"}
    created = [e for e in events if e["type"] == "question.created" and e["qid"] == new["id"]]
    assert created and created[0]["origin"] == "見直し"
    assert any(e["type"] == "plan.update" and "新しい問い" in e.get("revision", {}).get("why", "") for e in events)


def test_new_questions_can_be_turned_off():
    tower = Entity("Q1", "オカタワー", "展望台", 50)
    w = World(RENEWED, {"shape": "single"}, {"オカタワー": [tower]}, REPLAN_SYSTEM=_replan)
    _, _, s, _ = w.run("オカタワーについて", "n2", settings={"replan": False})
    assert "REPLAN_SYSTEM" not in w.calls and not qtree.leaf(s["qtree"], "t1", "改修工事の内容")


def test_another_thing_with_the_same_name_is_confirmed_and_no_starts_over():
    a, b = Entity("Q1", "水星", "惑星", 500), Entity("Q2", "水星", "水星という名の喫茶店", 1)
    pages = {"https://www.example.org/planet": _page("水星とは", "水星は太陽に最も近い惑星である。とても小さい惑星として知られている。", ["水星"],
                                                     [("太陽に最も近い惑星", "水星は太陽に最も近い惑星である", "概要")], other="水星という喫茶店")}
    w = World(pages, {"shape": "single"}, {"水星": [a, b]}, MATCH_SYSTEM=lambda u: {"matched_ids": []})
    _, updates, _, graph = w.run("水星について", "r1")
    asked = next(u["__interrupt__"][0].value["question"] for u in updates if "__interrupt__" in u)
    assert "同じ名前の別のもの（水星という喫茶店）が見つかりました" in asked
    events, _, s, _ = w.run(Command(resume="いいえ、喫茶店のほう"), "r1", graph=graph)
    assert [e["op"] for e in events if e["type"] == "question.op"] == ["delete"]
    old, new = [q for q in s["qtree"].values() if q.get("disabled")], qtree.leaves(s["qtree"])
    assert old and new and {q["id"] for q in old}.isdisjoint(q["id"] for q in new)      # 前の葉は残して無効にし、新しい葉を作る
    assert s["answer"]


def test_the_other_subject_of_a_comparison_is_not_asked_about():
    """本物の環境で見つけた（2026-12-16）: はやぶさとはやぶさ2を比べる依頼で、「はやぶさ２という別のものが見つかった」と聞いて止まった。"""
    a, b = Entity("Q1", "はやぶさ", "探査機", 500), Entity("Q2", "はやぶさ2", "探査機", 500)
    pages = {"https://www.jaxa.jp/1": _page("はやぶさの紹介", "はやぶさは2003年に打ち上げられた探査機である。後継機もある。", ["はやぶさ"],
                                            [("2003年に打ち上げ", "はやぶさは2003年に打ち上げられた", "打ち上げ年")], other="小惑星探査機「はやぶさ２」")}
    w = World(pages, {"shape": "compare", "targets": ["はやぶさ", "はやぶさ2"], "compare": ["打ち上げ年"]}, {"はやぶさ2": [b], "はやぶさ": [a]})
    events, updates, s, _ = w.run("はやぶさとはやぶさ2の打ち上げ年を比べて", "r2")
    assert not any("__interrupt__" in u for u in updates) and s["answer"]
    created, aspects = ([i for i, e in enumerate(events) if e["type"] == t] for t in ("task.created", "aspects"))
    assert max(created) < min(aspects)                                          # 画面が観点に対象の名前を付けられる順で知らせる


# ---- 計画を確かめてから始める ----

def test_confirm_plan_stops_lets_the_user_edit_and_then_runs():
    pages = {"https://www.example.org/a": _page("A塔の案内", "A塔の高さは100メートルである。1950年に完成した。", ["A塔"],
                                                [("高さは100メートル", "A塔の高さは100メートルである", "高さ")])}
    w = World(pages, {"shape": "compare", "targets": ["A塔", "B塔", "C塔"], "compare": ["高さ"]})
    _, updates, _, graph = w.run("A塔とB塔とC塔の高さを比べて", "p1", {"confirm_plan": True})
    ask = lambda us: next(u["__interrupt__"][0].value["question"] for u in us if "__interrupt__" in u)   # noqa: E731
    assert "・A塔: 高さ" in ask(updates) and "1. この計画で始める" in ask(updates) and "2. 作業を減らす" in ask(updates)
    _, updates, _, _ = w.run(Command(resume="2"), "p1", graph=graph)
    assert "どの作業を外しますか" in ask(updates)
    events, updates, _, _ = w.run(Command(resume="3"), "p1", graph=graph)
    assert "C塔" not in ask(updates) and [e["op"] for e in events if e["type"] == "question.op"] == ["reset"]
    _, updates, _, _ = w.run(Command(resume="3 足す 完成年"), "p1", graph=graph)
    assert "・A塔: 高さ・完成年" in ask(updates)
    reads = [c for c in w.calls if c == "EXTRACT_SYSTEM"]
    _, updates, s, _ = w.run(Command(resume="1"), "p1", graph=graph)
    assert not reads and not any("__interrupt__" in u for u in updates)          # 確かめるまでページは読まない
    assert s["task_order"] == ["t1", "t2"] and "| 対象 | 高さ | 完成年 |" in s["answer"]
    assert s["questions_asked"] == 0 if "questions_asked" in s else True         # 質問の数には数えない


def test_confirm_plan_can_stop_the_run():
    w = World({}, {"shape": "compare", "targets": ["A塔", "B塔"], "compare": ["高さ"]})
    _, _, _, graph = w.run("A塔とB塔の高さを比べて", "p2", {"confirm_plan": True})
    _, _, s, _ = w.run(Command(resume="4"), "p2", graph=graph)
    assert s["answer"].startswith("計画を確かめたところで、調査をやめました") and "RESPOND_SYSTEM" not in w.calls


def test_plan_answers_are_read_by_the_program():
    s = {"shape": "compare", "request": "r", "task_order": ["t1", "t2"], "labels": {"t1": "A", "t2": "B"}, "settings": {},
         "tasks": {t: {"aspects": [{"name": "高さ", "words": "高さ"}, {"name": "愛称", "words": "愛称"}]} for t in ("t1", "t2")}}
    names = lambda r: [a["name"] for a in r.aspects["t1"]]      # noqa: E731
    assert plan_review.apply(s, "", "１").state == "go" and plan_review.apply(s, "", "これでお願いします").state == "go"
    assert plan_review.apply(s, "", "2: 1").task_order == ["t2"]
    assert plan_review.apply(s, "", "2: 1,2").state == "ask"                     # 全部は外せない
    assert names(plan_review.apply(s, "", "3 足す 受賞歴・費用、外す 愛称")) == ["高さ", "受賞歴", "費用"]
    assert names(plan_review.apply(s, plan_review.ASPECTS, "愛称を外してください")) == ["高さ"]
    assert names(plan_review.apply(s, "", "費用を足して")) == ["高さ", "愛称", "費用"]
    assert plan_review.apply(s, "", "うーん").state == "ask" and plan_review.apply(s, "", "やめて").state == "stop"


def test_waiting_for_the_llm_does_not_use_up_the_tasks_time():
    """接続が切れて待った時間で持ち時間を使い切り、残りの検索を飛ばしていた（2026-12-16、本物の環境）。"""
    from research_agent.llm import WAIT_METER
    from research_agent.v2.actions import ActionResult, Actions

    def slow_read(self, state):
        WAIT_METER.get().add(654.0)                     # 窓口がやり直しで待った秒数
        return ActionResult("read_v1", ok=False, seconds=656.0, failures=["read_v1: InternalServerError"])

    w = World(IPS, CHAIN, BIND_SYSTEM=_bind)
    with patch.object(Actions, "read_v1", slow_read):
        _, _, s, _ = w.run("iPS細胞の発見者が所属する研究所はどこ", "w1")
    assert s["plan"]["used"]["t1"] < 60
    assert not any(st["result"].get("why") == "この作業に配った時間を使い切った" for st in s["plan"]["steps"])


# ---- 選び方と時点 ----

def test_steps_that_keep_failing_lose_to_untried_ones():
    tree = qtree.root("A と B を比べて", "compare")
    for tid, name in (("t1", "A"), ("t2", "B")):
        qtree.add_task(tree, tid, name, [{"name": "高さ", "words": "高さ"}], "その他", "r", True, must={"高さ"})
    plan = ap.finish([])
    ids = {q["task"]: q["id"] for q in qtree.leaves(tree)}
    for tid in ("t1", "t1", "t1", "t2"):
        ap._step(plan["steps"], "search", 2, [ids[tid]], "w", task=tid, query="x")
    for st in plan["steps"][:2]:
        st["status"] = ap.EMPTY
    step, _ = ap.select(plan, tree, {"target": None})
    assert step["task"] == "t2"                                                   # 空振りの続いた作業より、まだ試していない作業


def test_values_at_different_times_are_not_a_conflict():
    tree = qtree.build("人口", "X市", [{"name": "人口", "words": "人口"}], "その他")
    fact = lambda t, u: {"text": t, "quote": t, "source": u, "aspect": "人口"}     # noqa: E731
    qtree.set_answers(tree, "t1", [fact("2010年現在の人口は10万人", "https://a.example/1"), fact("2020年現在の人口は20万人", "https://b.example/1"),
                                   fact("2020年現在の人口は30万人", "https://c.example/1")], lambda u: 3)
    a, b, c = tree["q1"]["answers"]
    assert [x["as_of"] for x in (a, b, c)] == ["2010", "2020", "2020"]
    assert a["conflicts"] == [] and b["conflicts"] == [c["id"]]


def test_one_page_failing_at_the_llm_does_not_lose_the_others():
    """2026-12-16（本物の環境）: 長いページの読み取りが時間切れになり、一緒に読んだページの結果まで消えた。"""
    calls = {"n": 0}

    def extract(user):
        if user["ページのタイトル"] == "iPS細胞 - Wikipedia" and calls["n"] < 1:
            calls["n"] += 1
            raise TimeoutError("LLM の時間切れ")
        page = next(p for p in IPS.values() if p["title"] == user["ページのタイトル"])
        return {"facts": [{**f, "about": prompts.ABOUT_TARGET} for f in page["facts"] if f["aspect"] in user["調べる観点"]],
                "other_entity": "", "features": [], "new_terms": [], "page_tier": {"adjust": "そのまま", "reason": ""}}

    w = World(IPS, CHAIN, BIND_SYSTEM=_bind, EXTRACT_SYSTEM=extract)
    events, _, s, _ = w.run("iPS細胞の発見者が所属する研究所はどこ", "x1")
    done = [e for e in events if e["type"] == "page.done"]
    assert any("LLM に頼めなかった" in (e.get("error") or "") for e in done)
    wiki = [e for e in done if "iPS" in e["url"] and "wikipedia" in e["url"]]
    assert len(wiki) == 2 and wiki[-1]["facts"]                                 # 失敗したページは、後でもう一度読んだ
    assert s["bindings"] == {"?x": "山中伸弥"}


def test_long_found_names_are_searched_without_brackets_and_matched_by_their_short_names():
    """2026-12-19（本物の環境）: 「ジオスペース探査衛星「あらせ」（ERG）」のまま検索して無関係のページばかりが当たり、
    同じ呼び名の別の項目「あらせ」を対象にした。"""
    label = "ジオスペース探査衛星「あらせ」（ERG）"
    assert qtree.query_name(label) == "ジオスペース探査衛星 あらせ ERG"
    assert qtree.name_variants(label) == [label, "あらせ", "ERG", "ジオスペース探査衛星"]
    from research_agent.v2.graph import Flow
    sat = {"id": "Q1", "label": "あらせ", "description": "日本の科学衛星"}
    assert Flow._fits(sat, label, "JAXAの科学衛星・探査機")
    assert not Flow._fits({**sat, "description": "日本の歌手"}, label, "JAXAの科学衛星・探査機")
    assert not Flow._fits({**sat, "label": "あらせい"}, label, "JAXAの科学衛星・探査機")


def test_files_name_the_subject_even_when_the_model_leaves_targets_empty():
    out = {"shape": "single", "targets": [], "compare": ["標高"], "file_use": "source", "subject": "富士山"}
    doc = type("D", (), {"name": "x.txt", "table": None, "units": [], "kind": "document", "file_id": "a" * 32})()
    r = stages.analyze(out, [doc], 6, "この資料に書かれている富士山の標高は正しいか")
    assert r["targets"][0]["label"] == "富士山" and r["focus"] == ["標高"]
    r = stages.analyze({**out, "subject": "資料に書かれている富士山"}, [doc], 6, "q")
    assert r["targets"] == [{"label": "", "request": "q"}]                        # 言い回しは名前にしない


def test_a_question_that_adds_words_to_a_current_one_is_not_a_duplicate():
    """本物の環境で見つけた（2026-12-22）: 「所長」を調べていて任期の終わりを読み、「後任の所長」を挙げたのに、重なるとして足さなかった。"""
    from research_agent.v2 import replan
    assert not replan._overlaps("後任の所長", ["所長"]) and not replan._overlaps("定員の変更", ["定員"])
    assert replan._overlaps("所長名", ["所長"]) and replan._overlaps("歴史", ["歴史"])


def test_the_page_that_raised_a_new_question_is_read_again_for_it():
    """本物の環境で見つけた（2026-12-22）: 「次期所長に選出」と書いたページを読んで「後任の所長」を足したが、そのページは読み終えていたので
    後任の名前を取り出さず、ブログを探して答えられなかった。"""
    pages = {"https://www.example.org/a": _page("オカタワーの案内", "オカタワーは公園にある展望台である。2023年に改修工事が行われ、展望室が2倍に広がった。",
                                                ["オカタワー"],
                                                [("2023年に改修工事が行われた", "2023年に改修工事が行われ", "歴史"),
                                                 ("改修で展望室が2倍に広がった", "展望室が2倍に広がった", "改修工事の内容")])}
    tower = Entity("Q1", "オカタワー", "展望台", 50)
    w = World(pages, {"shape": "single"}, {"オカタワー": [tower]}, REPLAN_SYSTEM=_replan)
    _, _, s, _ = w.run("オカタワーについて", "n3")
    new = qtree.leaf(s["qtree"], "t1", "改修工事の内容")
    assert new["status"] == qtree.ANSWERED and new["answers"][0]["value"] == "改修で展望室が2倍に広がった"
    reread = next(st for st in s["plan"]["steps"] if st["origin"] == "見直し" and st["args"].get("urls"))
    assert reread["status"] == ap.DONE and reread["result"]["claims"] == 1
    texts = [f["text"] for f in s["tasks"]["t1"]["verified"]]
    assert len(texts) == len(set(texts))                                     # 読み直しで前の事実を重ねない
    assert len([p for p in s["tasks"]["t1"]["pages_read"] if p["url"] == "https://www.example.org/a"]) == 1   # ページの数に数えない


def test_nice_to_have_and_detail_questions_are_not_added():
    """本物の環境で見つけた（2026-12-22）: はやぶさ2の成果を調べていて、「成果」とほぼ同じ「試料分析詳細」を足して時間を使った。"""
    from research_agent.v2 import replan
    s = {"request": "オカタワーについて", "qtree": qtree.build("オカタワーについて", "オカタワー", [{"name": "歴史", "words": "歴史"}], "その他"),
         "settings": {}}
    facts = [{"text": "2023年に改修工事が行われ、料金が変わった", "quote": "2023年に改修工事が行われ、料金が変わった"}]
    out = {"questions": [{"predicate": "改修工事の詳細", "words": "改修", "needed": True, "why": ""},
                         {"predicate": "料金", "words": "料金", "needed": False, "why": ""},
                         {"predicate": "改修工事", "words": "改修", "needed": True, "why": "改修された"}]}
    dropped = {}
    picked = replan.proposals(out, s, {"aspects": [{"name": "歴史"}], "subject_type": "その他"}, "t1", facts, dropped)
    assert [p["name"] for p in picked] == ["改修工事"] and picked[0]["weight"] == qtree.STANDARD
    assert dropped == {"改修工事の詳細": "今の問いの詳しい内容", "料金": "依頼に答えるのに欠かせない問いではない"}


def test_a_related_thing_with_another_name_is_not_asked_about():
    """本物の環境で見つけた（2026-12-22）: 「はやぶさ2」を調べていて「同じ名前の別のもの（はやぶさ（初代））」と聞いた。"""
    from research_agent.v2.graph import Flow
    s = {"task_order": ["t1"], "tasks": {"t1": {"target": {"label": "はやぶさ2"}}}, "labels": {"t1": "はやぶさ2"}, "aliases": ["Hayabusa2"],
         "request": "はやぶさ2の成果を調べて"}
    assert not Flow._same_name(s, "t1", "小惑星探査機はやぶさ（初代）")
    assert Flow._same_name(s, "t1", "はやぶさ2（ゲーム）")
    s = {"task_order": ["t1"], "tasks": {"t1": {"target": {"label": "水星"}}}, "labels": {"t1": "水星"}, "aliases": ["マーキュリー", "水星"],
         "request": "マーキュリーについて調べて"}
    assert Flow._same_name(s, "t1", "水星という喫茶店") and Flow._same_name(s, "t1", "マーキュリー計画")
    s = {"task_order": ["t1"], "tasks": {"t1": {"target": {"label": "江藤浩之"}}}, "labels": {"t1": ""}, "aliases": ["iPS細胞研究所", "CiRA"],
         "request": "京都大学iPS細胞研究所の所長について調べて"}
    assert not Flow._same_name(s, "t1", "山中伸弥（京都大学iPS細胞研究所の元所長）")     # 依頼の言葉の別名は、所長の別名ではない
    assert Flow._same_name(s, "t1", "燃料電池分野の研究者江藤浩之")


def test_finding_the_target_by_role_gets_todays_date_and_the_current_holder_rule():
    """本物の環境で見つけた（2026-12-22）: 「研究所の所長」で、任期を終えた前の所長を対象にした。"""
    from research_agent.agent import prompts as v1p
    from research_agent.v2.nodes import _V2Prompts
    seen = {}

    class LLM:
        def chat_json(self, system, user, schema, **kw):
            seen.update(system=system, user=json.loads(user))
            return {}

    _V2Prompts(LLM()).chat_json(v1p.UPDATE_SYSTEM, json.dumps({"現在の状態": {}}), {})
    assert seen["system"] is v2p.UPDATE_SYSTEM and "今その役職" not in seen["system"] and "今日の日付" in seen["system"]
    assert set(seen["user"]) == {"今日の日付", "現在の状態"}


def test_a_person_found_by_role_is_checked_against_a_newer_appointment():
    """本物の環境で見つけた（2026-12-22）: 「研究所の所長」で、最初の検索に新しい所長が出ず、任期を終えた前の所長を対象にした。"""
    pages = {"https://www.example.org/old": _page("古川次郎 所長あいさつ", "オカ研究所の所長、古川次郎です。研究所を紹介します。", ["オカ"]),
             "https://www.example.org/new": _page("新山太郎が所長に就任", "2026年4月1日、新山太郎がオカ研究所の所長に就任した。", ["就任"])}

    def update(u):
        name = "新山太郎" if "就任" in u["今回の検索の言葉"] else "古川次郎"
        assert "今日の日付" in u
        return {"known": [], "unknown": [], "candidate_ids": [], "target_id": "", "target_evidence": "",
                "specific_subject": name, "specific_evidence": "オカ研究所の所長"}

    w = World(pages, {"shape": "single", "compare": ["所長"]}, UPDATE_SYSTEM=update)
    _, _, s, _ = w.run("オカ研究所の所長について", "r9")
    assert any("就任" in q for q in w.queries)
    assert s["tasks"]["t1"]["target"]["label"] == "新山太郎"
    names = [a["name"] for a in s["tasks"]["t1"]["aspects"]]
    assert "所長への就任時期" in names and "所長" not in names                  # 人に「所長は？」と聞かず、就任の時期を聞く
    assert qtree.leaf(s["qtree"], "t1", "所長への就任時期")["weight"] == qtree.MUST
    assert any("古川次郎" in a and "新山太郎" in a for a in s["assumptions"] + s["tasks"]["t1"].get("assumptions", []))


def test_aspects_said_two_ways_become_one():
    """本物の環境で見つけた（2026-12-22）: 東京タワーの観点に「開業した年」と「開業年」の両方が入った。"""
    assert qtree.similar_aspect("開業した年", "開業年") and qtree.similar_aspect("高さ", "高さ・規模")
    assert not qtree.similar_aspect("高さ", "所在地") and not qtree.similar_aspect("開業した年", "開業の経緯")
    w = World({}, {"shape": "single", "compare": ["開業した年"]}, {"オカタワー": [Entity("Q1", "オカタワー", "展望台", 50)]},
              CLASSIFY_SYSTEM=lambda u: {"subject_type": "その他", "aspects": [{"name": n, "words": n} for n in ("開業年", "所在地", "所在地・住所")]})
    _, _, s, _ = w.run("オカタワーの開業した年", "a9")
    assert [a["name"] for a in s["tasks"]["t1"]["aspects"]] == ["開業した年", "所在地"]
