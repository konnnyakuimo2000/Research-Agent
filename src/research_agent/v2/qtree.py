"""問いの木（制御。仕様書 3.3）。S1 は単一の対象の依頼だけ: 根の問い q0（依頼そのもの）の下に、観点ごとの葉の問いを雛形で作る。

    qtree = {"q0": QNode, "q1": QNode, ...}

- 葉の問いは「(対象, 観点, ?)」の値の問い。観点は V1.0 と同じく LLM が対象の種類のお手本から作る（CLASSIFY_SYSTEM）
- 重みと目標（仕様書 3.5 の 1）:
    依頼の文に観点の名前か検索の言葉が出てくる → 必須（目標: 確認済み）
    対象の種類のお手本（aspects.toml）にある観点 → 標準（目標: 出典あり = 出典不足でもよい）
    そのほか（LLM が足した観点）→ 任意（目標なし）
- 葉の答えの判定（3.3.4）は、網羅表の行（V1.0 の coverage.build_coverage）の状態で決める
"""

from __future__ import annotations

import unicodedata

from research_agent.agent import coverage as cov

MUST, STANDARD, OPTIONAL = "必須", "標準", "任意"
GOAL = {MUST: cov.CONFIRMED, STANDARD: "出典あり", OPTIONAL: ""}
WEIGHT_VALUE = {MUST: 1.0, STANDARD: 0.6, OPTIONAL: 0.3}
OPEN, ANSWERED, UNANSWERED, SKIPPED = "未着手", "回答済み", "答えられない", "飛ばした"


def _n(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").replace(" ", "").replace("　", "").lower()


def weight_of(aspect: dict, request: str, checklist: set[str]) -> str:
    req = _n(request)
    words = [aspect["name"], *aspect.get("words", "").split()]
    if any(len(_n(w)) >= 2 and _n(w) in req for w in words):
        return MUST
    return STANDARD if aspect["name"] in checklist else OPTIONAL


def build(request: str, target_label: str, aspects: list[dict], subject_type: str) -> dict:
    """根と葉を作る。葉の id は q1… で、観点の並び（LLM が作った順）に付ける。"""
    checklist = {a["name"] for a in cov.aspects_for(subject_type)}
    tree = {"q0": {"id": "q0", "parent": None, "children": [], "combine": "and", "kind": "value", "text": request,
                   "subject": "focus", "predicate": "", "weight": MUST, "goal": "", "status": OPEN, "origin": "雛形",
                   "why": "依頼そのもの", "task": ""}}
    for i, a in enumerate(aspects, 1):
        w = weight_of(a, request, checklist)
        qid = f"q{i}"
        why = ("依頼の文に出てくる" if w == MUST else f"「{subject_type}」のお手本の観点" if w == STANDARD
               else "この対象に合わせて足した観点")
        tree[qid] = {"id": qid, "parent": "q0", "children": [], "combine": "leaf", "kind": "value",
                     "text": f"{target_label}の{a['name']}は？", "subject": "focus", "predicate": a["name"],
                     "words": a.get("words", ""), "weight": w, "goal": GOAL[w], "status": OPEN, "origin": "雛形",
                     "why": why, "task": ""}
        tree["q0"]["children"].append(qid)
    return tree


def leaves(tree: dict) -> list[dict]:
    return [q for q in tree.values() if q["combine"] == "leaf"]


def met(q: dict, status: str) -> bool:
    """葉の問いの目標に届いたか（status は網羅表の状態）。"""
    if q["goal"] == cov.CONFIRMED:
        return status == cov.CONFIRMED
    if q["goal"] == "出典あり":
        return status in (cov.CONFIRMED, cov.WEAK)
    return status in (cov.CONFIRMED, cov.WEAK)       # 目標のない任意の観点は、何か出典があれば答えたとみなす


def judge(tree: dict, coverage: list[dict], final: bool = False) -> list[str]:
    """網羅表から葉の状態を決め、根へ伝える。状態が変わった問いの id を返す。final なら、届いていない葉を「答えられない」にする。"""
    status = {r["aspect"]: r["status"] for r in coverage}
    changed = []
    for q in leaves(tree):
        if q["status"] == SKIPPED:
            continue
        s = status.get(q["predicate"], cov.MISSING)
        new = ANSWERED if met(q, s) else (UNANSWERED if final else OPEN)
        if q["status"] != new or q.get("coverage") != s:
            q["status"], q["coverage"] = new, s
            changed.append(q["id"])
    root = tree["q0"]
    kids = [tree[k] for k in root["children"]]
    new_root = ANSWERED if all(k["status"] == ANSWERED or k["weight"] != MUST for k in kids) and \
        any(k["status"] == ANSWERED for k in kids) else (UNANSWERED if final else OPEN)
    if root["status"] != new_root:
        root["status"] = new_root
        changed.append("q0")
    return changed


def goals_met(tree: dict) -> bool:
    """必須の葉がすべて目標に届き、標準の葉がすべて出典ありになったか（早く終えてよい。仕様書 3.6）。"""
    return all(q["status"] == ANSWERED for q in leaves(tree) if q["weight"] in (MUST, STANDARD))


def open_leaves(tree: dict) -> list[dict]:
    return [q for q in leaves(tree) if q["status"] == OPEN]


def created_event(q: dict) -> dict:
    return {"qid": q["id"], "parent": q["parent"], "text": q["text"], "form": {"subject": q["subject"], "predicate": q["predicate"]},
            "kind": q["kind"], "combine": q["combine"], "weight": q["weight"], "goal": q["goal"], "task_id": q.get("task", ""),
            "origin": q["origin"], "why": q["why"]}
