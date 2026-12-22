"""行動計画（仕様書 3.5）と、次の手順の選び方（3.6。「重み × (効いた度合い + まだ試していない分) ÷ 見積もりの秒数」の最良優先）。

    plan = {"steps": [PlanStep, ...], "est_seconds": 合計, "revisions": [...]}
    PlanStep = {id, kind, group, questions: [葉の id], args, est_seconds, status, result, origin, why}

手順の並び（グループ）は V1.0 の調べる順（guard.research_step）に合わせる:
    0 先に引く（渡された資料・分野別データベース） → 1 読む（最初に見つけたページ） → 2 観点を狙う（観点ごとの検索と読み込み）
    → 3 確かめる（食い違い） → 4 画像
選び方: いちばん前のグループのうち、点（_score）が最も大きい手順。点 = まだ答えていない葉の重みの和 ×
(効いた度合い Q + c·√(ln N / n)) ÷ 見積もりの秒数。Q と n は、この調査の中での（作業, 手順の種類）ごとの実績。
目標に届いた葉だけのための手順は「飛ばした」にする（早く終える）。
"""

from __future__ import annotations

import math
import tomllib
from functools import lru_cache

from research_agent.agent import coverage as cov
from research_agent.agent.guard import pages_to_read
from research_agent.config import REPO_ROOT
from research_agent.v2 import qtree

PLAN_FILE = REPO_ROOT / "config" / "plan.toml"
PLANNED, RUNNING, DONE, EMPTY, SKIPPED = "予定", "実行中", "済み", "空振り", "飛ばした"
GROUPS = {0: "先に引く", 1: "読む", 2: "観点を狙う", 3: "確かめる", 4: "画像"}
UCB_C = 0.3              # まだ試していない手順に機会を回す強さ
FILE_UNITS_PER_READ = 4  # 渡された資料を 1 回に読む単位の数
LIST_SEARCHES = 3        # 一覧の問いの、はじめの検索の数の上限
V1_NODE = {"file": "read_pages", "list": "read_pages", "list_search": "search", "lookup": "read_pages", "official": "read_pages", "read": "read_pages", "search": "search",
           "conflicts": "check_conflicts", "images": "find_images"}   # 画面の流れの図（V1.0 の部品）の作業の名前


@lru_cache(maxsize=1)
def seconds() -> dict[str, float]:
    try:
        return {k: float(v) for k, v in tomllib.loads(PLAN_FILE.read_text(encoding="utf-8"))["seconds"].items()}
    except (OSError, KeyError, ValueError):
        return {"file": 30, "list": 45, "list_search": 6, "lookup": 8, "official": 3, "search": 6, "read": 45, "conflicts": 20, "images": 90}


def _step(plan: list, kind: str, group: int, questions: list[str], why: str, origin: str = "計画", task: str = "t1", **args) -> dict:
    s = {"id": f"a{len(plan) + 1}", "kind": kind, "group": group, "questions": questions, "args": args, "task": task,
         "est_seconds": seconds().get(kind, 10.0), "status": PLANNED, "result": {}, "origin": origin, "why": why}
    plan.append(s)
    return s


def add_task_steps(steps: list, tree: dict, task: str, label: str, *, has_target: bool, wants_images: bool,
                   file_reads: list[list[str]] | None = None, web: bool = True) -> None:
    """1 つの作業（対象）の手順を足す。葉は必須 → 標準 → 任意の順に、観点を狙う検索と読み込みの組を並べる。
    file_reads は渡された資料の読む単位（1 回に読む分ごと）。web が False なら資料だけで答える。"""
    leaves = [q for q in qtree.leaves(tree) if q.get("task", "t1") == task]
    all_q = [q["id"] for q in leaves]
    who = f"「{label}」の" if len({q.get("task") for q in qtree.leaves(tree)}) > 1 else ""
    for urls in file_reads or []:
        _step(steps, "file", 0, all_q, f"{who}渡された資料を先に読む", task=task, urls=urls)
    if not web:
        return
    if has_target:
        _step(steps, "lookup", 0, all_q, f"{who}対象の種類に合う分野別データベースを先に引く（信頼度が高い一次情報）", task=task)
    _step(steps, "read", 1, all_q, f"{who}最初の検索で見つけたページを、Tier の高い順に読む", task=task)
    order = {qtree.MUST: 0, qtree.STANDARD: 1, qtree.OPTIONAL: 2}
    for q in sorted(leaves, key=lambda q: order[q["weight"]]):
        query = f"{qtree.query_name(label)} {q.get('words') or q['predicate']}".strip()
        _step(steps, "search", 2, [q["id"]], f"{who}観点「{q['predicate']}」（{q['weight']}）を狙って検索する", task=task,
              query=query, aspect=q["predicate"])
        _step(steps, "read", 2, [q["id"]], f"{who}観点「{q['predicate']}」の検索で見つけたページを読む", task=task)
    _step(steps, "conflicts", 3, all_q, f"{who}別々のサイトの事実どうしの食い違いを確かめる", task=task)
    if wants_images:
        _step(steps, "images", 4, [], f"{who}対象の画像を探して確かめる", task=task)


def add_list_steps(steps: list, tree: dict, task: str, queries: list[str]) -> None:
    """一覧の問いの手順: 条件に合う対象を探す検索と、見つけたページから候補を抜き出す読み込みの組。"""
    q = next(q for q in qtree.leaves(tree) if q.get("task") == task)
    for i, query in enumerate(queries[:LIST_SEARCHES]):
        _step(steps, "list_search", 1 if i == 0 else 2, [q["id"]], "条件に合う対象を探す", task=task, query=query)
        _step(steps, "list", 1 if i == 0 else 2, [q["id"]], "見つけたページから、条件に合う対象を抜き出す", task=task)


def add_list_read(plan: dict, task: str, qid: str) -> dict | None:
    if any(s["kind"] == "list" and s["status"] == PLANNED and s["task"] == task for s in plan["steps"]):
        return None
    why = "対象の数が足りず、読むページが残っている"
    s = _step(plan["steps"], "list", 1, [qid], why, origin="見直し", task=task)
    plan["revisions"].append({"added": s["id"], "why": why})
    return s


def add_alternative(plan: dict, q: dict, query: str, why: str) -> dict:
    """別の道筋（仕様書 3.6）: 手順を使い切っても答えられない問いに、別の検索と読み込みを足す。"""
    s = _step(plan["steps"], "search", 2, [q["id"]], why, origin="別の道筋", task=q.get("task", "t1"), query=query, aspect=q["predicate"])
    _step(plan["steps"], "read", 2, [q["id"]], f"「{q['predicate']}」の別の道筋で見つけたページを読む", origin="別の道筋", task=q.get("task", "t1"))
    plan["revisions"].append({"added": s["id"], "why": why})
    return s


def add_question_steps(plan: dict, q: dict, label: str, why: str, reread: list[str] | None = None) -> list[dict]:
    """見直しで足した問い: きっかけの事実があったページを新しい観点で読み直す手順（reread。先にする）と、
    その観点を狙う検索と、見つけたページの読み込みの組。"""
    task = q.get("task", "t1")
    first = [_step(plan["steps"], "read", 1, [q["id"]], f"新しい問い「{q['predicate']}」のきっかけになったページを、その観点で読み直す",
                   origin="見直し", task=task, urls=list(reread), aspects=[q["predicate"]])] if reread else []
    query = f"{qtree.query_name(label)} {q.get('words') or q['predicate']}".strip()
    s = _step(plan["steps"], "search", 2, [q["id"]], why, origin="見直し", task=task, query=query, aspect=q["predicate"])
    r = _step(plan["steps"], "read", 2, [q["id"]], f"新しい問い「{q['predicate']}」の検索で見つけたページを読む", origin="見直し", task=task)
    plan["revisions"].append({"added": s["id"], "why": why})
    return [*first, s, r]


def add_list_alternative(plan: dict, q: dict, query: str, why: str) -> dict:
    """一覧の問いの別の道筋: 別の言葉で探す検索と、見つけたページから候補を抜き出す読み込み。"""
    s = _step(plan["steps"], "list_search", 2, [q["id"]], why, origin="別の道筋", task=q.get("task", "t1"), query=query)
    _step(plan["steps"], "list", 2, [q["id"]], "別の道筋で見つけたページから、条件に合う対象を抜き出す", origin="別の道筋",
          task=q.get("task", "t1"))
    plan["revisions"].append({"added": s["id"], "why": why})
    return s


def drop_task(plan: dict, task: str, why: str) -> list[dict]:
    """作業の残りの手順を飛ばす（対象を決め直した・条件に合わなかった・利用者が外した）。"""
    dropped = [s for s in plan["steps"] if s["task"] == task and s["status"] == PLANNED]
    for s in dropped:
        s["status"], s["result"] = SKIPPED, {"why": why}
    return dropped


def finish(steps: list) -> dict:
    return {"steps": steps, "est_seconds": round(sum(s["est_seconds"] for s in steps), 1), "revisions": [], "budgets": {}, "used": {}}


def build(tree: dict, label: str, *, has_target: bool, wants_images: bool) -> dict:
    """単一の対象の最初の行動計画（作業 t1）。"""
    steps: list = []
    add_task_steps(steps, tree, "t1", label, has_target=has_target, wants_images=wants_images)
    return finish(steps)


def task_estimates(plan: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for s in plan["steps"]:
        if s["status"] in (PLANNED, RUNNING):
            out[s["task"]] = out.get(s["task"], 0.0) + s["est_seconds"]
    return out


def allot(plan: dict, total: float, waiting: float = 0.0) -> dict[str, float]:
    """残りの時間（total 秒）を、まだ手順の残る作業に、見積もりの比で配る（仕様書 5.3）。使った秒数は足しておく。
    waiting は、まだ始まっていない作業（待っている段・これから見つかる対象）の分として残す見積もりの秒数。"""
    est = task_estimates(plan)
    whole = (sum(est.values()) + waiting) or 1.0
    used = plan.get("used", {})
    plan["budgets"] = {t: round(used.get(t, 0.0) + max(0.0, total) * e / whole, 1) for t, e in est.items()}
    for t in used:
        plan["budgets"].setdefault(t, round(used[t], 1))
    return plan["budgets"]


def _open_weight(step: dict, tree: dict) -> float:
    return sum(qtree.WEIGHT_VALUE[tree[q]["weight"]] for q in step["questions"] if tree[q]["status"] == qtree.OPEN)


def _score(step: dict, tree: dict, plan: dict) -> float:
    """手順の点。効いた度合い Q は、同じ作業の同じ種類の手順が役に立った割合（初めは 0.5 を 1 回分として数える）。"""
    ran = [s for s in plan["steps"] if s["status"] in (DONE, EMPTY)]
    same = [s for s in ran if s["task"] == step["task"] and s["kind"] == step["kind"]]
    q = (0.5 + sum(s["status"] == DONE for s in same)) / (1 + len(same))
    explore = UCB_C * math.sqrt(math.log(1 + len(ran)) / (1 + len(same)))
    return _open_weight(step, tree) * (q + explore) / step["est_seconds"]


def _skip_reason(s: dict, tree: dict, state: dict, plan: dict | None = None) -> str:
    """今この手順を飛ばす理由（なければ空）。その手順のグループの番が来たときだけ判定する（先のグループの手順は、
    まだ材料がそろっていないだけなので判定しない。前は、事実が 1 件もないうちに食い違いの手順を飛ばしていた）。"""
    if s["kind"] in ("file", "list", "list_search", "lookup", "read", "search") and s["questions"] and not any(
            tree[q]["status"] == qtree.OPEN for q in s["questions"]):
        return "目標に届いた"
    if s["kind"] == "list" and not state.get("list_urls"):
        return "読むページがない"
    if s["kind"] == "read" and not s["args"].get("urls") and not pages_to_read(state):
        return "読むページがない"
    # 収束の判定は、作業の初めの読み込みにだけ使う。観点を狙った読み込みは、その観点の検索で見つけたページを読むので、
    # ほかの観点で空振りが続いていても読む（前は、観点 A で 2 回空振りすると、観点 B・C のページを読まずに終えていた）
    if s["kind"] == "read" and s["group"] != 2 and not s["args"].get("urls") and state.get("stale_reads", 0) >= 2:
        return "続けて新しい事実が出なかった（収束）"
    if s["kind"] == "conflicts" and not cov.facts_to_compare(state.get("verified", [])):
        return "別々のサイトの事実がそろった観点がない"
    if s["kind"] == "lookup" and (not state.get("target") or not state.get("subject_type") or state.get("databases_checked")):
        return "引くデータベースがない（引き済み）"
    if plan and plan.get("budgets") and s["kind"] in ("file", "list", "list_search", "search", "read", "lookup") and \
            plan.get("used", {}).get(s["task"], 0.0) >= plan["budgets"].get(s["task"], float("inf")):
        return "この作業に配った時間を使い切った"
    return ""


def _waits_for_search(s: dict, plan: dict) -> bool:
    """観点を狙う読み込みは、その観点の検索が済んでから（検索で見つけたページを読むため）。"""
    search = {"read": "search", "list": "list_search"}.get(s["kind"])
    return bool(search) and (s["group"] == 2 or s["kind"] == "list") and any(
        t["kind"] == search and t["status"] == PLANNED and t["group"] == s["group"] and t["questions"] == s["questions"]
        for t in plan["steps"])


def select(plan: dict, tree: dict, state) -> tuple[dict | None, list[tuple[dict, str]]]:
    """次に実行する手順と、選ぶ前に飛ばした手順（理由付き）。実行する手順がなければ None。
    いちばん前のグループから見て、そのグループに実行できる手順がなくなったら次のグループへ進む。
    state は作業の V1.0 の状態（作業が 1 つ）か、作業の id → 状態を返す関数（作業が複数）。"""
    state_of = state if callable(state) else (lambda task: state)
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
            reason = _skip_reason(s, tree, state_of(s["task"]), plan)
            if reason:
                s["status"], s["result"] = SKIPPED, {"why": reason}
                skipped.append((s, reason))
            else:
                ready.append(s)
        if ready:
            best = max(ready, key=lambda s: (_score(s, tree, plan), -int(s["id"][1:])))
            return best, skipped
        if any(s["status"] == PLANNED and s["group"] == group for s in plan["steps"]):
            return None, skipped      # 待っている手順だけが残った（起きないはずだが、回り続けないように）


def add_read(plan: dict, tree: dict, why: str, task: str = "t1") -> dict | None:
    """読むページが残り、答えていない必須・標準の葉があれば、読む手順を足す（見直し）。足した手順を返す。"""
    if any(s["kind"] == "read" and s["status"] == PLANNED and s["task"] == task for s in plan["steps"]):
        return None
    open_q = [q["id"] for q in qtree.open_leaves(tree, task) if q["weight"] in (qtree.MUST, qtree.STANDARD)]
    if not open_q:
        return None
    s = _step(plan["steps"], "read", 1, open_q, why, origin="見直し", task=task)
    plan["revisions"].append({"added": s["id"], "why": why})
    return s


def add_site_search(plan: dict, q: dict, label: str, site: str, from_task: str) -> dict | None:
    """横の流用（仕様書 3.7 の 4）: ほかの作業で同じ観点の事実が取れたサイトで、この作業の葉を探す手順を足す（組ごとに 1 回）。"""
    if any(s.get("args", {}).get("site") == site and s["questions"] == [q["id"]] for s in plan["steps"]):
        return None
    query = f"{qtree.query_name(label)} {q.get('words') or q['predicate']} site:{site}".strip()
    why = f"「{q['predicate']}」は別の対象でこのサイトから取れたので、同じサイトで探す"
    s = _step(plan["steps"], "search", 2, [q["id"]], why, origin="横の流用", task=q.get("task", "t1"),
              query=query, aspect=q["predicate"], site=site, from_task=from_task)
    _step(plan["steps"], "read", 2, [q["id"]], f"「{q['predicate']}」の横の流用の検索で見つけたページを読む", origin="横の流用",
          task=q.get("task", "t1"))
    plan["revisions"].append({"added": s["id"], "why": why, "from_task": from_task})
    return s


def event(plan: dict, budget: float) -> dict:
    """画面へ送る action_plan（7.1）。"""
    return {"steps": [{k: s[k] for k in ("id", "kind", "group", "questions", "args", "task", "est_seconds", "status", "origin", "why")}
                      for s in plan["steps"]],
            "groups": GROUPS, "est_seconds": plan["est_seconds"], "budget_seconds": budget, "budgets": plan.get("budgets", {})}
