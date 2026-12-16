"""V2.0 S1 の部品: 値の照合（values）・問いの木と葉の答え（qtree）・行動計画と選び方（action_plan）。"""

from __future__ import annotations

from research_agent.agent import coverage as cov
from research_agent.v2 import action_plan as ap
from research_agent.v2 import qtree
from research_agent.v2.values import missing_values, quantity


# ---- 値の照合（仕様書 3.4.3） ----

def test_numbers_in_the_fact_must_be_in_the_quote():
    assert missing_values("高さは 333 m", "東京タワーの高さは333メートル") == []
    assert missing_values("高さは 334 m", "東京タワーの高さは333メートル") == ["334"]
    assert missing_values("人口は約1,234人", "人口は１２３４人") == []                 # 全角・桁区切りをそろえる
    assert missing_values("1958年に開業", "昭和33年に開業した") == []                  # 和暦は西暦に直す
    assert missing_values("平成元年に完成", "1989年に完成") == []                       # 文の和暦の年の数（元）は確かめない
    assert missing_values("面積は4.50 km2", "面積は4.5平方キロ") == []


def test_one_digit_numbers_and_numbers_in_the_name_are_not_checked():
    assert missing_values("はやぶさ2は小惑星を探査した", "小惑星リュウグウを探査した") == []   # 1 桁は名前の一部のことが多い
    assert missing_values("iPhone 13 は2021年発売", "2021年に発売", ignore=["iPhone 13"]) == []
    assert missing_values("iPhone 13 は2021年発売", "2021年に発売") == ["13"]


def test_quantity_reads_the_first_value_and_unit():
    assert quantity("高さは 333 m") == (333.0, "m")
    assert quantity("距離は 2.5 km") == (2500.0, "m")
    assert quantity("人口は23万人") == (230000.0, "人")
    assert quantity("詳しくはない") is None


# ---- 問いの木（仕様書 3.3） ----

ASPECTS = [{"name": "高さ", "words": "高さ 標高"}, {"name": "所在地", "words": "所在地"}, {"name": "愛称", "words": "愛称"}]


def test_weights_follow_the_request_and_the_checklist():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    w = {q["predicate"]: (q["weight"], q["goal"]) for q in qtree.leaves(tree)}
    assert w == {"高さ": (qtree.MUST, cov.CONFIRMED), "所在地": (qtree.STANDARD, "出典あり"), "愛称": (qtree.OPTIONAL, "")}
    assert tree["q0"]["children"] == ["q1", "q2", "q3"]


# ---- 葉の答え（仕様書 3.4） ----

def _fact(text, quote, source, aspect="高さ"):
    return {"text": text, "quote": quote, "source": source, "aspect": aspect}


def test_same_value_facts_become_one_answer_and_different_quantities_conflict():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    tiers = {"https://ja.wikipedia.org/wiki/X": 2, "https://example.org/y": 3}
    facts = [_fact("高さは 333 m", "333メートル", "https://ja.wikipedia.org/wiki/X"),
             _fact("高さは　333 m", "333m", "https://example.org/y"),            # 表記の違いだけなら根拠を束ねる
             _fact("高さは 300 m", "300m", "https://example.net/z"),
             _fact("高さは 332 m", "332m", "https://example.com/w"),
             _fact("夜は光る", "夜はライトアップされる", "https://example.com/w", "その他")]   # 葉のない観点は木に入れない
    assert qtree.set_answers(tree, "t1", facts, lambda u: tiers.get(u, 4)) == ["q1"]
    a, c, d = tree["q1"]["answers"]
    assert [len(x["evidence"]) for x in (a, c, d)] == [2, 1, 1]
    # 333 と 332 は 5% 以内なので食い違いにしない。300 はどちらとも 5% より大きく違う
    assert a["conflicts"] == [c["id"]] and c["conflicts"] == [a["id"], d["id"]] and d["conflicts"] == [c["id"]]
    assert qtree.ranked_answers(tree["q1"])[0] is a and qtree.best_tier(a) == 2
    # 事実が変わらなければ、変わった問いはない（画面へ送らない）
    assert qtree.set_answers(tree, "t1", facts, lambda u: tiers.get(u, 4)) == []
    assert qtree.update_event(tree["q1"])["answers"] == tree["q1"]["answers"]


def test_different_values_on_the_same_site_are_not_a_conflict():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    qtree.set_answers(tree, "t1", [_fact("高さは 333 m", "333m", "https://example.org/a"),
                                   _fact("展望台の高さは 150 m", "150m", "https://example.org/b")], lambda u: 3)
    assert [a["conflicts"] for a in tree["q1"]["answers"]] == [[], []]


def test_judge_uses_coverage_and_goals():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    rows = [{"aspect": "高さ", "status": cov.WEAK}, {"aspect": "所在地", "status": cov.WEAK}, {"aspect": "愛称", "status": cov.MISSING}]
    qtree.judge(tree, rows)
    assert [tree[q]["status"] for q in ("q1", "q2", "q3")] == [qtree.OPEN, qtree.ANSWERED, qtree.OPEN]   # 必須は確認済みが要る
    assert not qtree.goals_met(tree)
    rows[0]["status"] = cov.CONFIRMED
    qtree.judge(tree, rows)
    assert qtree.goals_met(tree) and tree["q0"]["status"] == qtree.ANSWERED
    qtree.judge(tree, rows, final=True)
    assert tree["q3"]["status"] == qtree.UNANSWERED                     # 任意で出典のない葉は、最後に「答えられない」


# ---- 行動計画と選び方（仕様書 3.5・3.6） ----

def _state(**kw):
    return {"request": "東京タワーの高さ", "target": {"id": "Q1", "label": "東京タワー"}, "subject_type": "場所・建造物",
            "reading_list": ["https://a.example/1"], "verified": [], **kw}


def test_plan_orders_groups_and_puts_must_leaves_first():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    plan = ap.build(tree, "東京タワー", has_target=True, wants_images=False)
    kinds = [(s["kind"], s["group"], s["args"].get("aspect", "")) for s in plan["steps"]]
    assert kinds[:2] == [("lookup", 0, ""), ("read", 1, "")]
    assert [k for k in kinds if k[0] == "search"][0][2] == "高さ"            # 必須の観点を先に狙う
    assert kinds[-1] == ("conflicts", 3, "")
    assert plan["est_seconds"] == sum(s["est_seconds"] for s in plan["steps"])


def test_select_goes_group_by_group_and_skips_what_is_no_longer_needed():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    plan = ap.build(tree, "東京タワー", has_target=True, wants_images=False)
    step, skipped = ap.select(plan, tree, _state())
    assert step["kind"] == "lookup" and skipped == []
    step["status"] = ap.DONE
    step, _ = ap.select(plan, tree, _state())
    assert step["kind"] == "read" and step["group"] == 1
    step["status"] = ap.DONE
    # 必須の「高さ」が答えられたら、その検索と読み込みは飛ばし、次に重い標準の「所在地」の検索を選ぶ
    qtree.judge(tree, [{"aspect": "高さ", "status": cov.CONFIRMED}])
    step, skipped = ap.select(plan, tree, _state())
    assert step["kind"] == "search" and step["args"]["aspect"] == "所在地"
    assert {s["args"].get("aspect") for s, why in skipped if why == "目標に届いた"} == {"高さ", None}


def test_select_skips_reads_without_pages_and_conflicts_without_pairs():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS[:1], "場所・建造物")
    plan = ap.build(tree, "東京タワー", has_target=False, wants_images=False)
    state = _state(reading_list=[])
    step, skipped = ap.select(plan, tree, state)
    assert step["kind"] == "search" and [why for _, why in skipped] == ["読むページがない"]
    step["status"] = ap.DONE
    step, skipped = ap.select(plan, tree, state)                       # 読むページがない → 読み込みも食い違いも飛ばす
    assert step is None and {why for _, why in skipped} == {"読むページがない", "別々のサイトの事実がそろった観点がない"}


def test_add_read_only_when_needed():
    tree = qtree.build("東京タワーの高さ", "東京タワー", ASPECTS, "場所・建造物")
    plan = ap.build(tree, "東京タワー", has_target=True, wants_images=False)
    assert ap.add_read(plan, tree, "x") is None                         # 予定の読み込みが残っている
    for s in plan["steps"]:
        s["status"] = ap.DONE
    added = ap.add_read(plan, tree, "読むページが残っている")
    assert added["origin"] == "見直し" and plan["revisions"] == [{"added": added["id"], "why": "読むページが残っている"}]
