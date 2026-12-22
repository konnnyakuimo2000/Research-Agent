"""V2.0 の問いの木と行動計画を、共通の画面のパネルでも出す（v2/panels.py）。"""

from research_agent.v2.panels import PanelMirror


def test_questions_and_plan_become_panels():
    m = PanelMirror()
    [q0] = m.feed({"type": "question.created", "qid": "q0", "parent": None, "text": "東京タワーは？", "status": "未着手",
                   "form": {"predicate": "高さ"}})
    assert q0["type"] == "panel" and q0["widget"] == "tree" and q0["op"] == "upsert"
    assert q0["nodes"] == [{"id": "q0", "parent": None, "label": "東京タワーは？", "status": "planned"}]
    [up] = m.feed({"type": "question.update", "qid": "q0", "status": "回答済み", "coverage": "確認済み",
                   "answers": [{"value": "333 m", "evidence": [{"source": "https://x", "quote": "", "tier": 1}]}]})
    assert up["nodes"][0]["status"] == "done" and up["nodes"][0]["sub"] == "333 m" and up["nodes"][0]["badge"] == "確認済み"
    [plan] = m.feed({"type": "action_plan", "steps": [{"id": "s1", "kind": "search", "questions": ["q0"], "args": {},
                                                        "status": "予定", "origin": "計画"}]})
    assert plan["op"] == "set" and plan["items"] == [{"id": "s1", "title": "検索 高さ", "status": "planned"}]
    [done] = m.feed({"type": "plan.update", "step_id": "s1", "status": "済み", "result": {"claims": 3}})
    assert done["items"] == [{"id": "s1", "status": "done", "badge": "+3"}]
    assert [p["op"] for p in m.feed({"type": "question.op", "op": "reset"})] == ["clear", "clear"]
    assert m.feed({"type": "page.done"}) == []
