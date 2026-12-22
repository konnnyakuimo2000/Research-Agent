"""調べている途中で出てきた新しい問いを、問いの木と行動計画に足す（仕様書 3.7 の 7。見直し）。

ページを読んで新しい事実が取れたとき、作業ごとに 1 回だけ、LLM に「今の問いで足りない、依頼に答えるのに要る問い」を挙げさせる
（REPLAN_SYSTEM）。例:「〜研究所の現在の所長」を調べていて「2022年に所長が交代した」と分かった → 「後任の所長」を足す。

LLM が決めるのは問いの言葉だけ。足すかどうか・重み・手順はプログラムが決める:
- 観点の名前か検索の言葉が、依頼か新しく分かった事実（引用を含む）に出てくるものだけ（作った問いを足さない）
- 今の問いと同じ・言い換え（片方がもう片方を含む）は足さない。葉の数の上限（max_leaves）を超えない
- 1 回の依頼で足すのは MAX_NEW まで。残りの時間が MIN_SECONDS より少なければ見直さない
- 重み: 依頼の文に出てくれば必須、LLM が「欠かせない」とすれば標準、ほかは任意
- 足した問いの観点は作業の観点にも入れる（次の読み込みから、その観点の事実も取り出す）。手順は、その観点を狙う検索と読み込み
"""

from __future__ import annotations

import copy
import re

from research_agent.agent import coverage as cov
from research_agent.agent.guard import time_over
from research_agent.v2 import action_plan as ap
from research_agent.v2 import prompts as v2p
from research_agent.v2 import qtree, telemetry
from research_agent.v2 import settings as v2s

MAX_NEW = 3            # 1 回の依頼で足す問いの数の上限
MIN_SECONDS = 150      # 見直すのに要る、残りの秒数（足した問いを調べる時間）
NAME_CHARS = 20
DETAIL = re.compile(r"(詳細|詳しい内容|補足|内訳)$")
MAX_REREAD = 2         # 新しい問いの観点で読み直すページの数


def wanted(flow, s: dict, tid: str, step: dict | None) -> bool:
    """この手順の後に見直すか。"""
    spec = (s.get("specs") or {}).get(tid, {})
    return bool(step and step["kind"] in ("read", "file") and step["result"].get("claims")
                and v2s.value(s, "replan") and spec.get("kind") == "research" and not s.get("stages")
                and not (len(s.get("task_order", [])) > 1 and s.get("compare"))   # 比べる表の列をそろえる
                and tid not in s.get("replanned", []) and s.get("new_questions", 0) < MAX_NEW
                and flow._time_left(s) >= MIN_SECONDS and not time_over(s)
                and len(qtree.leaves(s["qtree"])) < v2s.value(s, "max_leaves"))


def _best(q: dict) -> str:
    answers = qtree.ranked_answers(q)
    return answers[0]["value"][:60] if answers else ""


def _grounded(names: list[str], text: str) -> bool:
    body = qtree.key(text)
    return any(len(qtree.key(n)) >= 2 and qtree.key(n) in body for n in names)


def _overlaps(name: str, existing: list[str]) -> bool:
    """今の問いと同じか（言い換えの 1 文字違いまで。「所長」と「所長名」）。「後任の所長」「定員の変更」のように
    言葉を足して別のことを聞く問いは重ならない（前は含むだけで重なるとして、所長の交代を調べなかった。2026-12-22）。"""
    k = qtree.key(name)
    return any(k == e or (k in e or e in k) and abs(len(k) - len(e)) <= 1 or qtree.similar_aspect(name, x) and not (k in e or e in k)
               for x in existing if (e := qtree.key(x)))


def _sources(facts: list[dict]) -> list[str]:
    """きっかけになった事実の出典（読み直すページ。渡された資料は除く）。"""
    return list(dict.fromkeys(f["source"] for f in facts if f.get("source", "").startswith("http")))[:MAX_REREAD]


def proposals(out: dict, s: dict, ts: dict, tid: str, facts: list[dict], dropped: dict | None = None) -> list[dict]:
    """LLM の答えを確かめて、足す問い（name・words・weight・why）にする。足さなかった案は dropped に理由を入れる。"""
    dropped = {} if dropped is None else dropped
    existing = [q["predicate"] for q in qtree.leaves(s["qtree"]) if q.get("task") == tid] + [a["name"] for a in ts.get("aspects", [])]
    evidence = " ".join([s["request"], *(f"{f['text']} {f.get('quote', '')}" for f in facts)])
    checklist = {a["name"] for a in cov.aspects_for(ts.get("subject_type", ""))}
    room = min(MAX_NEW - s.get("new_questions", 0), v2s.value(s, "max_leaves") - len(qtree.leaves(s["qtree"])))
    picked: list[dict] = []
    for q in out.get("questions", []):
        if not isinstance(q, dict):
            continue
        name = " ".join(str(q.get("predicate", "")).split())
        words = " ".join(str(q.get("words", "")).split()[:3])
        if len(picked) >= room:
            dropped[name] = "足せる数の上限"
        elif not 2 <= len(name) <= NAME_CHARS:
            dropped[name] = "名前の長さ"
        elif _overlaps(name, existing + [p["name"] for p in picked]):
            dropped[name] = "今の問いと重なる"
        elif not _grounded([name, *words.split()], evidence):
            dropped[name] = "依頼にも事実にも出てこない"      # 作った問いとみなす
        elif not q.get("needed") and not _grounded([name], s["request"]):
            dropped[name] = "依頼に答えるのに欠かせない問いではない"   # あると良い程度の問い（「試料分析の詳細」）で時間を使わない
        elif DETAIL.search(name):
            dropped[name] = "今の問いの詳しい内容"
        else:
            dropped.pop(name, None)
        if name in dropped:
            continue
        aspect = {"name": name, "words": words or name}
        weight = qtree.weight_of(aspect, s["request"], checklist)
        if weight != qtree.MUST:
            weight = qtree.STANDARD
        picked.append({**aspect, "weight": weight, "why": str(q.get("why", "")).strip()[:40] or "調べている途中で分かったことから"})
    return picked


def replan(flow, s: dict, tree: dict, plan: dict, tid: str, ts: dict, facts: list[dict]) -> list[str]:
    """新しい問いを木と計画に足す。足した葉の id を返す（tree・plan・ts を書き換える）。"""
    s["replanned"] = [*s.get("replanned", []), tid]
    label = flow_label(flow, s, tid)
    target = ts.get("target") or {}
    questions = [{**q, "best": _best(q)} for q in qtree.leaves(tree) if q.get("task") == tid]
    try:
        out = flow.nodes._llm("decide", ts).chat_json(
            v2p.REPLAN_SYSTEM, v2p.replan_user(s["request"], label, target.get("description", ""), questions, facts), v2p.REPLAN_SCHEMA)
    except Exception as e:  # noqa: BLE001 - 見直せなければ、今の計画のまま続ける
        plan.setdefault("replans", []).append({"task": tid, "error": f"{type(e).__name__}"})
        return []
    dropped: dict = {}
    picked = proposals(out, {**s, "qtree": tree}, ts, tid, facts, dropped)
    # 見直しの記録（行動計画の成果物に残る。LLM の案と、足したもの・足さなかった理由）
    record = {"task": tid, "proposed": out.get("questions", []), "added": [p["name"] for p in picked], "dropped": dropped}
    plan.setdefault("replans", []).append(record)
    ev = telemetry.emitter()
    if record["proposed"]:
        with flow._ctx(s, tid):
            ev("plan.update", replan=record)               # 画面の行動計画の欄に、LLM の案と足さなかった理由を出す
    if not picked:
        return []
    added_ids, steps = [], []
    for p in picked:
        qid = qtree.add_leaf(tree, tid, label, p, p["weight"], f"見直し: {p['why']}")
        added_ids.append(qid)
        ts["aspects"] = [*ts.get("aspects", []), {"name": p["name"], "words": p["words"]}]
        steps += ap.add_question_steps(plan, tree[qid], label, f"調べている途中で出てきた問い「{p['name']}」: {p['why']}",
                                       reread=_sources(facts))
    ts["coverage"] = flow._coverage(s, tid, ts)
    ts["stale_reads"] = 0                                   # 新しい問いのページは読む
    s["new_questions"] = s.get("new_questions", 0) + len(added_ids)
    if tid in plan.get("ended", []):
        plan["ended"].remove(tid)
    with flow._ctx(s, tid):
        for qid in added_ids:
            ev("question.created", **qtree.created_event(tree[qid]))
        ev("plan.update", revision={"added": steps, "skipped": [], "why": "調べている途中で新しい問いが出たので、問いと手順を足した"})
        # 観点の一覧を出し直す（Flow の網羅表に、足した観点の行を足す）
        ev("aspects", subject_type=ts.get("subject_type", ""), origin=ts.get("aspects_origin", "") or "LLM",
           aspects=[a["name"] for a in ts["aspects"]])
        flow._coverage_event(ts)
    return added_ids


def flow_label(flow, s: dict, tid: str) -> str:
    from research_agent.v2.graph import _label        # 循環の読み込みを避ける
    return _label(s, tid)


def apply(flow, s: dict, tid: str, step: dict | None) -> None:
    """見直しの入口（review から）: 条件に合えば新しい問いを足し、時間を配り直す。"""
    if not wanted(flow, s, tid, step):
        return
    ts = s["tasks"][tid]
    n = step["result"].get("claims", 0)
    facts = ts.get("verified", [])[-n:] if n else []
    tree, plan = copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
    if replan(flow, s, tree, plan, tid, ts, facts):
        flow._allot(s, plan)
        s["qtree"] = tree
    s["plan"] = plan                                       # 足さなかったときも、見直しの記録は残す
