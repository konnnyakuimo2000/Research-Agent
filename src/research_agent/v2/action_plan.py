"""行動計画（仕様書 3.5）と、次の手順の選び方（3.6。S1 は「重み ÷ 見積もりの秒数」の最良優先）。

    plan = {"steps": [PlanStep, ...], "est_seconds": 合計, "revisions": [...]}
    PlanStep = {id, kind, group, questions: [葉の id], args, est_seconds, status, result, origin, why}

手順の並び（グループ）は V1.0 の調べる順（guard.research_step）に合わせる:
    0 先に引く（分野別データベース） → 1 読む（最初に見つけたページ） → 2 観点を狙う（観点ごとの検索と読み込み）
    → 3 確かめる（食い違い） → 4 画像
選び方: いちばん前のグループのうち、まだ答えていない葉の重みの和 ÷ 見積もりの秒数が最も大きい手順。
目標に届いた葉だけのための手順は「飛ばした」にする（早く終える）。
"""

from __future__ import annotations

import tomllib
from functools import lru_cache

from research_agent.agent import coverage as cov
from research_agent.agent.guard import pages_to_read
from research_agent.config import REPO_ROOT
from research_agent.v2 import qtree

PLAN_FILE = REPO_ROOT / "config" / "plan.toml"
PLANNED, RUNNING, DONE, EMPTY, SKIPPED = "予定", "実行中", "済み", "空振り", "飛ばした"
GROUPS = {0: "先に引く", 1: "読む", 2: "観点を狙う", 3: "確かめる", 4: "画像"}
V1_NODE = {"lookup": "read_pages", "official": "read_pages", "read": "read_pages", "search": "search",
           "conflicts": "check_conflicts", "images": "find_images"}   # 画面の流れの図（V1.0 の部品）の作業の名前


@lru_cache(maxsize=1)
def seconds() -> dict[str, float]:
    try:
        return {k: float(v) for k, v in tomllib.loads(PLAN_FILE.read_text(encoding="utf-8"))["seconds"].items()}
    except (OSError, KeyError, ValueError):
        return {"lookup": 8, "official": 3, "search": 6, "read": 45, "conflicts": 20, "images": 90}


def _step(plan: list, kind: str, group: int, questions: list[str], why: str, origin: str = "計画", **args) -> dict:
    s = {"id": f"a{len(plan) + 1}", "kind": kind, "group": group, "questions": questions, "args": args,
         "est_seconds": seconds().get(kind, 10.0), "status": PLANNED, "result": {}, "origin": origin, "why": why}
    plan.append(s)
    return s


def build(tree: dict, label: str, *, has_target: bool, wants_images: bool) -> dict:
    """最初の行動計画。葉は必須 → 標準 → 任意の順に、観点を狙う検索と読み込みの組を並べる。"""
    leaves = qtree.leaves(tree)
    all_q = [q["id"] for q in leaves]
    steps: list = []
    if has_target:
        _step(steps, "lookup", 0, all_q, "対象の種類に合う分野別データベースを先に引く（信頼度が高い一次情報）")
    _step(steps, "read", 1, all_q, "最初の検索で見つけたページを、Tier の高い順に読む")
    order = {qtree.MUST: 0, qtree.STANDARD: 1, qtree.OPTIONAL: 2}
    for q in sorted(leaves, key=lambda q: order[q["weight"]]):
        query = f"{label} {q.get('words') or q['predicate']}".strip()
        _step(steps, "search", 2, [q["id"]], f"観点「{q['predicate']}」（{q['weight']}）を狙って検索する",
              query=query, aspect=q["predicate"])
        _step(steps, "read", 2, [q["id"]], f"観点「{q['predicate']}」の検索で見つけたページを読む")
    _step(steps, "conflicts", 3, all_q, "別々のサイトの事実どうしの食い違いを確かめる")
    if wants_images:
        _step(steps, "images", 4, [], "対象の画像を探して確かめる")
    return {"steps": steps, "est_seconds": round(sum(s["est_seconds"] for s in steps), 1), "revisions": []}


def _open_weight(step: dict, tree: dict) -> float:
    return sum(qtree.WEIGHT_VALUE[tree[q]["weight"]] for q in step["questions"] if tree[q]["status"] == qtree.OPEN)


def _skip_reason(s: dict, tree: dict, state: dict) -> str:
    """今この手順を飛ばす理由（なければ空）。その手順のグループの番が来たときだけ判定する（先のグループの手順は、
    まだ材料がそろっていないだけなので判定しない。前は、事実が 1 件もないうちに食い違いの手順を飛ばしていた）。"""
    if s["kind"] in ("lookup", "read", "search") and s["questions"] and not any(
            tree[q]["status"] == qtree.OPEN for q in s["questions"]):
        return "目標に届いた"
    if s["kind"] == "read" and not pages_to_read(state):
        return "読むページがない"
    if s["kind"] == "read" and state.get("stale_reads", 0) >= 2:
        return "続けて新しい事実が出なかった（収束）"
    if s["kind"] == "conflicts" and not cov.facts_to_compare(state.get("verified", [])):
        return "別々のサイトの事実がそろった観点がない"
    if s["kind"] == "lookup" and (not state.get("target") or not state.get("subject_type") or state.get("databases_checked")):
        return "引くデータベースがない（引き済み）"
    return ""


def _waits_for_search(s: dict, plan: dict) -> bool:
    """観点を狙う読み込みは、その観点の検索が済んでから（検索で見つけたページを読むため）。"""
    return s["kind"] == "read" and s["group"] == 2 and any(
        t["kind"] == "search" and t["status"] == PLANNED and t["questions"] == s["questions"] for t in plan["steps"])


def select(plan: dict, tree: dict, state: dict) -> tuple[dict | None, list[tuple[dict, str]]]:
    """次に実行する手順と、選ぶ前に飛ばした手順（理由付き）。実行する手順がなければ None。
    いちばん前のグループから見て、そのグループに実行できる手順がなくなったら次のグループへ進む。"""
    skipped: list[tuple[dict, str]] = []
    while True:
        planned = [s for s in plan["steps"] if s["status"] == PLANNED]
        if not planned:
            return None, skipped
        group = min(s["group"] for s in planned)
        ready = []
        for s in (s for s in planned if s["group"] == group):
            if _waits_for_search(s, plan):
                continue
            reason = _skip_reason(s, tree, state)
            if reason:
                s["status"], s["result"] = SKIPPED, {"why": reason}
                skipped.append((s, reason))
            else:
                ready.append(s)
        if ready:
            best = max(ready, key=lambda s: (_open_weight(s, tree) / s["est_seconds"], -int(s["id"][1:])))
            return best, skipped
        if any(s["status"] == PLANNED and s["group"] == group for s in plan["steps"]):
            return None, skipped      # 待っている手順だけが残った（起きないはずだが、回り続けないように）


def add_read(plan: dict, tree: dict, why: str) -> dict | None:
    """読むページが残り、答えていない必須・標準の葉があれば、読む手順を足す（見直し）。足した手順を返す。"""
    if any(s["kind"] == "read" and s["status"] == PLANNED for s in plan["steps"]):
        return None
    open_q = [q["id"] for q in qtree.open_leaves(tree) if q["weight"] in (qtree.MUST, qtree.STANDARD)]
    if not open_q:
        return None
    s = _step(plan["steps"], "read", 1, open_q, why, origin="見直し")
    plan["revisions"].append({"added": s["id"], "why": why})
    return s


def event(plan: dict, budget: float) -> dict:
    """画面へ送る action_plan（7.1）。"""
    return {"steps": [{k: s[k] for k in ("id", "kind", "group", "questions", "args", "est_seconds", "status", "origin", "why")}
                      for s in plan["steps"]],
            "groups": GROUPS, "est_seconds": plan["est_seconds"], "budget_seconds": budget}
