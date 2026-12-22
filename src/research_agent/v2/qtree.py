"""問いの木（仕様書 3.3）。何を調べるか（問い）と、分かったこと（答え）を、この木だけで持つ。根の問い q0（依頼そのもの）の下に、
対象ごとの問い（対象が 1 つなら省く）と、観点ごとの葉の問いを雛形で作る。

    qtree = {"q0": QNode, "q1": QNode, ...}

- 葉の問いは「(対象, 観点, ?)」の値の問い。観点は V1.0 と同じく LLM が対象の種類のお手本から作る（CLASSIFY_SYSTEM）
- 重みと目標（仕様書 3.5 の 1）:
    依頼の文に観点の名前か検索の言葉が出てくる → 必須（目標: 確認済み）
    対象の種類のお手本（aspects.toml）にある観点 → 標準（目標: 出典あり = 出典不足でもよい）
    そのほか（LLM が足した観点）→ 任意（目標なし）
- 葉の答えの判定（3.3.4）は、網羅表の行（V1.0 の coverage.build_coverage）の状態で決める
- 段をたどる依頼（chain）の葉は、前の段の答えが決まるまで「待ち」。決まったら変数（?x）を置き換える（bind）
- 一覧の問い（kind = list）の答えは、見つかった対象の名前。項目ごとに作業の問いが生える
- 消した問い（条件に合わない候補・対象を決め直す前の葉）は、木に残して無効（disabled）にする。数えない・選ばない
- 葉の答え（answers。3.4）は、確かめた事実から組み立てる。同じ値の事実は 1 つの答えにまとめて根拠を束ね、
  数量が 5% より大きく違う別のサイトの答えどうしは、食い違いとして互いの id を持つ
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from urllib.parse import urlparse

from research_agent.agent import coverage as cov
from research_agent.v2.values import quantity

MUST, STANDARD, OPTIONAL = "必須", "標準", "任意"
GOAL = {MUST: cov.CONFIRMED, STANDARD: "出典あり", OPTIONAL: ""}
WEIGHT_VALUE = {MUST: 1.0, STANDARD: 0.6, OPTIONAL: 0.3}
OPEN, ANSWERED, UNANSWERED, SKIPPED, WAITING = "未着手", "回答済み", "答えられない", "飛ばした", "待ち"
FILE_ONLY = "資料のみ"    # 葉の状態: 渡された資料だけが根拠（Web の出典では確かめていない。6.7）
LIST_PREDICATE = "該当する対象"
CONFLICT_RATIO = 0.05    # 数量がこの割合より大きく違えば食い違い


def _n(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").replace(" ", "").replace("　", "").lower()


def weight_of(aspect: dict, request: str, checklist: set[str]) -> str:
    req = _n(request)
    words = [aspect["name"], *aspect.get("words", "").split()]
    if any(len(_n(w)) >= 2 and _n(w) in req for w in words):
        return MUST
    return STANDARD if aspect["name"] in checklist else OPTIONAL


_KANA = re.compile(r"[ぁ-ゖ]")


def similar_aspect(a: str, b: str) -> bool:
    """同じ観点の言い方の違いか。片方がもう片方を含む（「高さ」と「高さ・規模」）か、ひらがなを除いた骨組みが同じ・含む
    （「開業した年」と「開業年」。2026-12-22 に両方が観点に入り、同じ事実が 2 つの観点に割れていた）。"""
    x, y = _n(a), _n(b)
    if not x or not y:
        return False
    if x in y or y in x:
        return True
    sx, sy = _KANA.sub("", x), _KANA.sub("", y)
    return len(sx) >= 2 and len(sy) >= 2 and (sx in sy or sy in sx)


def root(request: str, kind: str = "value") -> dict:
    """根の問い q0（依頼そのもの）だけの木。"""
    return {"q0": {"id": "q0", "parent": None, "children": [], "combine": "and", "kind": kind, "text": request,
                   "subject": "", "predicate": "", "weight": MUST, "goal": "", "status": OPEN, "origin": "雛形",
                   "why": "依頼そのもの", "task": ""}}


_BRACKETS = re.compile(r"[「『【\[（(]([^」』】\]）)]{2,40})[」』】\]）)]")


def name_variants(label: str) -> list[str]:
    """名前と、その短い呼び名（括弧の中・括弧を外した前の部分）。「ジオスペース探査衛星「あらせ」（ERG）」→ あらせ・ERG・ジオスペース探査衛星。"""
    label = " ".join(label.split())
    inner = _BRACKETS.findall(label)
    outer = " ".join(_BRACKETS.sub(" ", label).split())
    return list(dict.fromkeys(v for v in [label, *inner, outer] if len(v) >= 2))


def query_name(label: str) -> str:
    """検索の言葉にする名前（括弧だけを外す。短い呼び名だけだと、同じ呼び名の別のものが当たるので、説明の語も残す）。"""
    return " ".join(_BRACKETS.sub(r" \1 ", label).split())


def _new_id(tree: dict) -> str:
    return f"q{len(tree)}"


def add_task(tree: dict, task: str, label: str, aspects: list[dict], subject_type: str, request: str,
             multi: bool, must: set[str] | None = None, kind: str = "value", why: str = "依頼にある対象",
             title: str = "") -> str:
    """作業（1 つの対象）の問いを足す。multi なら根の下に作業の問い（AND）を置き、その下に観点の葉を作る。
    単一の対象なら、観点の葉を根の直下に置く（S1 と同じ形）。must は必ず必須にする観点（比較の列）。作業の問いの id を返す。"""
    checklist = {a["name"] for a in cov.aspects_for(subject_type)}
    parent = "q0"
    if multi:
        parent = _new_id(tree)
        tree[parent] = {"id": parent, "parent": "q0", "children": [], "combine": "and", "kind": "value",
                        "text": title or f"{label}について", "subject": label, "predicate": "", "weight": MUST, "goal": "",
                        "status": OPEN, "origin": "雛形", "why": why, "task": task}
        tree["q0"]["children"].append(parent)
    for a in aspects:
        w = MUST if a["name"] in (must or set()) else weight_of(a, request, checklist)
        qid = _new_id(tree)
        reason = ("比べる観点" if must and a["name"] in must else "依頼の文に出てくる" if w == MUST
               else f"「{subject_type}」のお手本の観点" if w == STANDARD else "この対象に合わせて足した観点")
        tree[qid] = {"id": qid, "parent": parent, "children": [], "combine": "leaf", "kind": kind,
                     "text": f"{label}の{a['name']}は？", "subject": label, "predicate": a["name"],
                     "words": a.get("words", ""), "weight": w, "goal": GOAL[w], "status": OPEN, "origin": "雛形",
                     "why": reason, "task": task, "answers": []}
        tree[parent]["children"].append(qid)
    return parent


def build(request: str, target_label: str, aspects: list[dict], subject_type: str) -> dict:
    """単一の対象の木（S1）: 根と、観点ごとの葉（作業は t1）。"""
    tree = root(request)
    add_task(tree, "t1", target_label, aspects, subject_type, request, multi=False)
    return tree


def leaves(tree: dict) -> list[dict]:
    return [q for q in tree.values() if q["combine"] == "leaf" and not q.get("disabled")]


def leaf(tree: dict, task: str, predicate: str) -> dict | None:
    return next((q for q in leaves(tree) if q.get("task") == task and q["predicate"] == predicate), None)


# ---- 葉の答え（仕様書 3.4） ----
_AS_OF = re.compile(r"((?:19|20)\d{2})年(?:\d{1,2}月)?(?:\d{1,2}日)?(?:時点|現在|度)")


def site(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def _answers(qid: str, facts: list[dict], tier_of: Callable[[str], int]) -> list[dict]:
    """1 つの葉の答え。同じ値（表記の違いはそろえる）の事実は 1 つにまとめ、根拠を束ねる。"""
    by_value: dict[str, dict] = {}
    for f in facts:
        value = quantity(_AS_OF.sub("", unicodedata.normalize("NFKC", f["text"])))      # 「2020年現在の」の年は値ではない
        a = by_value.setdefault(_n(f["text"]), {"id": f"{qid}-{len(by_value) + 1}", "value": f["text"],
                                                "quantity": list(value) if value else None, "evidence": [], "conflicts": []})
        e = {"source": f["source"], "quote": f.get("quote", ""), "tier": tier_of(f["source"])}
        if e not in a["evidence"]:
            a["evidence"].append(e)
    found = list(by_value.values())
    for a in found:
        if when := _as_of(a):
            a["as_of"] = when
    for i, a in enumerate(found):
        for b in found[i + 1:]:
            if _conflict(a, b):
                a["conflicts"].append(b["id"])
                b["conflicts"].append(a["id"])
    return found


def _as_of(a: dict) -> str:
    """答えの時点（「2024年4月1日現在」→ 2024）。書かれていなければ空。"""
    for text in (a["value"], *(e["quote"] for e in a["evidence"])):
        if m := _AS_OF.search(unicodedata.normalize("NFKC", text)):
            return m.group(1)
    return ""


def from_file(a: dict) -> bool:
    """根拠が、渡された資料だけの答えか。"""
    return bool(a["evidence"]) and all(e["tier"] == 0 for e in a["evidence"])


def _digits(v: float) -> int:
    return len(f"{v:.10g}".replace(".", "").replace("-", "").strip("0")) or 1


def _rounded(v: float, other: float) -> float:
    """v を、粗いほうの桁数にそろえて丸めた値（3,776.12 と 3,776、3,776 と 3,800 は同じとみなす）。"""
    return float(f"{v:.{min(_digits(v), _digits(other))}g}")


def _conflict(a: dict, b: dict) -> bool:
    if not a["quantity"] or not b["quantity"]:
        return False
    if a.get("as_of") and b.get("as_of") and a["as_of"] != b["as_of"]:
        return False                     # 時点の違う値は、食い違いではなく別の答え
    (va, ua), (vb, ub) = a["quantity"], b["quantity"]
    big = max(abs(va), abs(vb))
    if ua != ub or big == 0:
        return False
    if from_file(a) != from_file(b):
        # 資料の値が公開の情報と合うかは、丸めの違いだけを許して比べる（3,676 m と 3,776 m は 2.6% しか違わないが、間違い）
        return _rounded(va, vb) != _rounded(vb, va)
    if abs(va - vb) / big <= CONFLICT_RATIO:
        return False
    return {site(e["source"]) for e in a["evidence"]} != {site(e["source"]) for e in b["evidence"]}


def set_answers(tree: dict, task: str, facts: list[dict], tier_of: Callable[[str], int]) -> list[str]:
    """作業の確かめた事実から、その作業の葉の答えを組み立て直す。答えが変わった問いの id を返す。
    どの葉の観点にも当てはまらない事実（「その他」）は木に入れない（確かめた事実の一覧には残り、報告の材料になる）。"""
    changed = []
    for q in leaves(tree):
        if q.get("task") != task:
            continue
        new = _answers(q["id"], [f for f in facts if f.get("aspect") == q["predicate"]], tier_of)
        if new != q.get("answers", []):
            q["answers"] = new
            changed.append(q["id"])
    return changed


def best_tier(answer: dict) -> int:
    return min((e["tier"] for e in answer["evidence"] if e["tier"] > 0), default=9)


def ranked_answers(q: dict) -> list[dict]:
    """葉の答えを、信頼度の高い（Tier の小さい）順・根拠の多い順に並べる。"""
    return sorted(q.get("answers", []), key=lambda a: (best_tier(a), -len(a["evidence"])))


def met(q: dict, status: str, file_only_ok: bool = False) -> bool:
    """葉の問いの目標に届いたか（status は網羅表の状態）。"""
    if q["goal"] == cov.CONFIRMED:
        return status == cov.CONFIRMED or file_only_ok and status == FILE_ONLY
    return status in (cov.CONFIRMED, cov.WEAK, FILE_ONLY)       # 目標のない任意の観点は、何か出典があれば答えたとみなす


def _combine(kids: list[dict], final: bool) -> str:
    kids = [k for k in kids if not k.get("disabled")]
    done = all(k["status"] == ANSWERED or k["weight"] != MUST for k in kids) and any(k["status"] == ANSWERED for k in kids)
    return ANSWERED if done else (UNANSWERED if final else OPEN)


def judge(tree: dict, coverage: list[dict] | dict[str, list[dict]], final: bool = False) -> list[str]:
    """網羅表から葉の状態を決め、作業の問い・根へ伝える。状態が変わった問いの id を返す。
    coverage は作業 → 網羅表の行（一覧だけを渡したら、すべての作業に同じ行を使う）。final なら、届いていない葉を「答えられない」にする。"""
    by_task = coverage if isinstance(coverage, dict) else None
    changed = []
    for q in leaves(tree):
        if q["status"] == SKIPPED or (q["status"] == WAITING and not final):
            continue
        rows = by_task.get(q.get("task", ""), []) if by_task is not None else coverage
        row = next((r for r in rows if r["aspect"] == q["predicate"]), {})
        s = row.get("status", cov.MISSING)
        new = ANSWERED if met(q, s, row.get("file_only_ok", False)) else (UNANSWERED if final else OPEN)
        if q["status"] != new or q.get("coverage") != s:
            q["status"], q["coverage"] = new, s
            changed.append(q["id"])
    inner = [q for q in tree.values() if q["combine"] != "leaf" and q["id"] != "q0" and not q.get("disabled")]
    for q in [*inner, tree["q0"]]:
        if q["status"] == WAITING and not final:
            continue
        new = _combine([tree[k] for k in q["children"]], final) if q["children"] else q["status"]
        if q["status"] != new:
            q["status"] = new
            changed.append(q["id"])
    return changed


def goals_met(tree: dict, task: str | None = None) -> bool:
    """必須の葉がすべて目標に届き、標準の葉がすべて出典ありになったか（早く終えてよい。仕様書 3.6）。task で作業を絞る。"""
    return all(q["status"] == ANSWERED for q in leaves(tree)
               if q["weight"] in (MUST, STANDARD) and (task is None or q.get("task") == task))


def tasks(tree: dict) -> list[dict]:
    """作業の問い（根の直下で、葉でないもの）。単一の対象の木では空。"""
    return [tree[k] for k in tree["q0"]["children"] if tree[k]["combine"] != "leaf" and not tree[k].get("disabled")]


def open_leaves(tree: dict, task: str | None = None) -> list[dict]:
    return [q for q in leaves(tree) if q["status"] == OPEN and (task is None or q.get("task") == task)]


def created_event(q: dict) -> dict:
    return {"qid": q["id"], "parent": q["parent"], "text": q["text"],
            "form": {"subject": q["subject"], "predicate": q["predicate"], "var": q.get("var", "")}, "status": q["status"],
            "kind": q["kind"], "combine": q["combine"], "weight": q["weight"], "goal": q["goal"], "task_id": q.get("task", ""),
            "origin": q["origin"], "why": q["why"]}


def update_event(q: dict) -> dict:
    """問いの状態・答えが変わったときに画面へ送る question.update。"""
    return {"qid": q["id"], "status": q["status"], "coverage": q.get("coverage", ""), "answers": q.get("answers", []),
            **({"text": q["text"], "bindings": q["bindings"]} if q.get("bindings") else {})}


# ---- 木の操作（仕様書 3.3.3） ----
def task_node(tree: dict, task: str) -> dict | None:
    return next((q for q in tasks(tree) if q.get("task") == task), None)


def add_stage(tree: dict, task: str, subject: str, predicate: str, var: str, why: str, waiting: bool) -> str:
    """多段の 1 段: 作業の問いと、その下の葉 1 つ。前の段を待つものは「待ち」にする。葉の id を返す。"""
    parent = _new_id(tree)
    text = f"{subject} の {predicate} は？"
    status = WAITING if waiting else OPEN
    tree[parent] = {"id": parent, "parent": "q0", "children": [], "combine": "and", "kind": "value", "text": text, "subject": subject,
                    "predicate": "", "weight": MUST, "goal": "", "status": status, "origin": "LLM", "why": why, "task": task}
    tree["q0"]["children"].append(parent)
    qid = _new_id(tree)
    tree[qid] = {"id": qid, "parent": parent, "children": [], "combine": "leaf", "kind": "value", "text": text, "subject": subject,
                 "predicate": predicate, "words": predicate, "weight": MUST, "goal": cov.CONFIRMED, "status": status,
                 "origin": "LLM", "why": why, "task": task, "answers": [], "var": var}
    tree[parent]["children"].append(qid)
    return qid


def add_leaf(tree: dict, task: str, label: str, aspect: dict, weight: str, why: str, origin: str = "見直し") -> str:
    """作業に葉の問いを 1 つ足す（調べている途中で出てきた問い。3.3.3 の追加）。作業の問いがあればその下、なければ根の下。"""
    node = task_node(tree, task)
    parent = node["id"] if node else "q0"
    qid = _new_id(tree)
    tree[qid] = {"id": qid, "parent": parent, "children": [], "combine": "leaf", "kind": "value",
                 "text": f"{label}の{aspect['name']}は？", "subject": label, "predicate": aspect["name"],
                 "words": aspect.get("words", ""), "weight": weight, "goal": GOAL[weight], "status": OPEN, "origin": origin,
                 "why": why, "task": task, "answers": []}
    tree[parent]["children"].append(qid)
    return qid


def bind(tree: dict, task: str, bindings: dict[str, str]) -> list[str]:
    """待っていた段の変数を、決まった名前に置き換えて動けるようにする。変えた問いの id を返す。"""
    changed = []
    for q in tree.values():
        if q.get("task") != task or q["status"] != WAITING:
            continue
        for var, value in bindings.items():
            q["text"], q["subject"] = q["text"].replace(var, value), q["subject"].replace(var, value)
        q["bindings"], q["status"] = dict(bindings), OPEN
        changed.append(q["id"])
    return changed


def disable(tree: dict, task: str, why: str) -> list[str]:
    """作業の問いとその葉を無効にする（消さずに残す）。無効にした問いの id を返す。"""
    changed = []
    for q in tree.values():
        if q.get("task") == task and not q.get("disabled"):
            q["disabled"], q["disabled_why"] = True, why
            changed.append(q["id"])
    return changed


def key(s: str) -> str:
    """同じ名前かを比べるための鍵（全角・半角、空白、大文字・小文字の違いをそろえる）。"""
    return _n(s)
