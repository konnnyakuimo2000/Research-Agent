"""依頼の型を決めることと、調べながら作業を増やすこと（仕様書 1.2 の chain・enumerate、3.3.3、3.6 の別の道筋）。

- analyze: 判定の LLM の答えを確かめて、依頼の型・はじめの作業・段・探し方にする。使えない答えは単一の対象に落とす
- advance: 作業が進むたびに呼ぶ。次の段の主語を決めて動かす、見つかった対象ごとの作業を作る、条件に合わない対象を外して次の候補を試す、
  手順を使い切っても答えられない必須の問いに別の道筋を足す
- LLM に任せるのは「事実から名前を取り出す」「条件に合うかを選ぶ」「検索の言葉を考える」だけ。どの答えも、確かめた事実にあるか・
  選択肢にあるかをプログラムで確かめる
"""

from __future__ import annotations

import copy
import re

from research_agent.agent import coverage as cov
from research_agent.agent.guard import time_over
from research_agent.agent.quotes import normalize
from research_agent.tools.files import FileDoc
from research_agent.v2 import action_plan as ap
from research_agent.v2 import files as v2files
from research_agent.v2 import prompts as v2p
from research_agent.v2 import qtree, telemetry

MAX_STAGES = 4
MAX_REPLACEMENTS = 2       # 条件に合わなかった対象の代わりに調べる候補の数の上限
SPARE_ITEMS = 2            # 一覧の問いで、依頼の数より多めに見つけておく数
MAX_STALE_LISTS = 2        # 新しい候補が出ない読み込みがこの回数続いたら、探すのをやめる（飽和）
ALT_MIN_SECONDS = 90       # 別の道筋を試すのに要る、残りの秒数
FILE_SUBJECT = "渡された資料"
_VAR = re.compile(r"\?[A-Za-z][A-Za-z0-9]*")


# ---- 依頼の型を決める ----

def _texts(values: object, limit: int) -> list[str]:
    items = values if isinstance(values, list) else []
    return list(dict.fromkeys(v.strip() for v in items if isinstance(v, str) and v.strip()))[:limit]


def analyze(out: dict, docs: list[FileDoc], cap: int, request: str) -> dict:
    """判定の答え → {shape, targets（_new_task の引数）, compare, stages, listing, file_use, expected, assumptions}。"""
    use = out.get("file_use") if docs and out.get("file_use") in v2p.FILE_USES else "none"
    if docs and use == "none":
        use = "source"                                # 利用者が付けたファイルは、調べる材料として読む
    r = {"shape": "single", "targets": [], "compare": _texts(out.get("compare"), 8), "stages": [], "listing": {}, "file_use": use,
         "expected": 1, "assumptions": [], "focus": [], "aliases": []}
    shape, names = out.get("shape"), _texts(out.get("targets"), 10)

    if use == "targets":
        if table := v2files.table_targets(docs, str(out.get("target_column", ""))):
            doc, rows = table
            _cap(r, [n for _, n in rows], cap)
            columns = r["compare"] or []
            r.update(shape="compare" if shape == "compare" else "list", expected=min(cap, len(rows)), targets=[
                {"label": name, "request": _about(name, columns), "context": f"渡された表「{doc.name}」にある", "row": [doc.file_id, n]}
                for n, name in rows[:cap]])
            return r
        r["file_use"] = use = "source"
        r["assumptions"].append("渡された表のどの列が調べる対象かを決められなかったため、表の中身を資料として使った")

    if shape == "chain" and (stages := _stages(out.get("chain"), docs if use == "seed" else [])):
        first = stages[0]
        r.update(shape="chain", compare=[], stages=stages, expected=len(stages))
        r["targets"] = [{"tid": first["tid"], "label": first["subject"], "request": f"{first['subject']}の{first['predicate']}について",
                         "kind": "file" if first["file"] else "research"}]
        return r
    if use == "seed":
        r["file_use"] = use = "source"

    if shape == "enumerate" and (listing := _listing(out.get("list"), cap)):
        r.update(shape="enumerate", listing=listing, expected=1 + listing["want"])
        r["targets"] = [{"label": listing["type"], "request": request, "kind": "list"}]
        return r

    if shape in ("list", "compare") and len(names) >= 2:
        _cap(r, names, cap)
        names = names[:cap]
        r.update(shape=shape, expected=len(names), targets=[{"label": n, "request": _about(n, r["compare"])} for n in names])
        return r

    r["compare"], focus = [], r["compare"]
    if use == "only":
        r["targets"] = [{"label": "・".join(d.name for d in docs)[:80], "request": request, "kind": "file"}]
        r["assumptions"].append("渡された資料だけで答えた（公開の情報では確かめていない）")
    elif use == "source" and (subject := _subject(out, names)):
        # 「この報告書の内容は最新か」のように、依頼の文だけでは対象が分からないので、資料から分かった対象の名前を使う
        r["targets"] = [{"label": subject, "request": f"{subject}について" + (f"（{'・'.join(focus)}）" if focus else "")}]
        r["focus"] = focus                            # 確かめる項目は、必須の観点にする
    else:
        r["targets"] = [{"label": "", "request": request}]
        r["focus"] = focus                            # 依頼で聞かれている項目（「高さ」「開業した年」）は、必須の観点にする
        r["aliases"] = _texts(out.get("aliases"), 3)  # 同じものの別の呼び方（同名の候補を探すのに使う）
    return r


_NOT_A_NAME = re.compile(r"資料|ファイル|報告書|文書|この|書かれ")


def _subject(out: dict, names: list[str]) -> str:
    """資料を確かめる依頼の、調べる対象の名前（「資料に書かれている〜」のような言い回しは名前にしない）。"""
    for n in [str(out.get("subject", "")).strip(), *names]:
        if n and len(n) <= 40 and not _NOT_A_NAME.search(n):
            return n
    return ""


def _about(name: str, columns: list[str]) -> str:
    return f"{name}について" + (f"（{'・'.join(columns)}）" if columns else "")


def _cap(r: dict, names: list[str], cap: int) -> None:
    if len(names) > cap:
        r["assumptions"].append(f"対象が多いため、先頭の {cap} 件（{'・'.join(names[:cap])}）だけを調べた")


def _stages(raw: object, docs: list[FileDoc]) -> list[dict]:
    """段の一覧を確かめる: 2〜4 段、変数は前の段で決まるものだけ、2 段目からは前の段の答えを使う。使えなければ空。"""
    items = [s for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []
    if not 2 <= len(items) <= MAX_STAGES:
        return []
    out: list[dict] = []
    owner: dict[str, str] = {}
    for i, s in enumerate(items, 1):
        subject, predicate, var = (str(s.get(k, "")).strip() for k in ("subject", "predicate", "var"))
        used = list(dict.fromkeys(_VAR.findall(subject)))
        if not subject or not predicate or any(v not in owner for v in used) or (i > 1) != bool(used):
            return []
        if not _VAR.fullmatch(var) or var in owner:
            var = f"?v{i}"
        tid = f"t{i}"
        owner[var] = tid
        out.append({"tid": tid, "subject": subject, "predicate": predicate[:20], "var": var, "uses": used,
                    "depends_on": [owner[v] for v in used], "file": False})
    if docs:
        out[0].update(subject=docs[0].name if len(docs) == 1 else FILE_SUBJECT, file=True)
    return out


def _listing(raw: object, cap: int) -> dict:
    if not isinstance(raw, dict) or not str(raw.get("type", "")).strip():
        return {}
    criteria = [{"predicate": str(c.get("predicate", "")).strip()[:20], "condition": str(c.get("condition", "")).strip()}
                for c in raw.get("criteria", []) if isinstance(c, dict) and c.get("predicate") and c.get("condition")][:4]
    try:
        want = int(raw.get("max_items") or 5)
    except (TypeError, ValueError):
        want = 5
    return {"type": str(raw["type"]).strip()[:60], "criteria": criteria, "want": max(1, min(cap, want)), "asked": want}


def criteria(s: dict) -> list[str]:
    return [c["predicate"] for c in (s.get("listing") or {}).get("criteria", [])]


def expected_tasks(s: dict) -> int:
    """この依頼で動かす作業の数の見込み（時間・ページの配り方に使う）。"""
    if s.get("stages"):
        return len(s["stages"])
    if s.get("listing"):
        return 1 + s["listing"]["want"]
    return max(1, len(s.get("task_order") or []))


def list_queries(listing: dict) -> list[str]:
    conditions = " ".join(c["condition"] for c in listing["criteria"])
    return list(dict.fromkeys(q.strip() for q in (f"{listing['type']} {conditions}", f"{listing['type']} 一覧", f"{listing['type']} 代表的")))


# ---- 一覧の問い（列挙） ----

def item_facts(ts: dict) -> list[dict]:
    """見つけた候補を、一覧の問いの答え（名前 = 事実の文）にする。"""
    return [{"text": i["name"], "quote": e["quote"], "aspect": qtree.LIST_PREDICATE, "source": e["source"]}
            for i in ts.get("items", []) for e in i["evidence"]]


def list_coverage(ts: dict, listing: dict) -> list[dict]:
    """一覧の問いの状態: 依頼の数より少し多く見つけたか、新しい候補が出なくなったら「確認済み」（仕様書 3.3.4）。"""
    items = ts.get("items", [])
    enough = len(items) >= listing["want"] + SPARE_ITEMS
    done = enough or bool(items) and (ts.get("list_done") or ts.get("list_stale", 0) >= MAX_STALE_LISTS)
    facts = item_facts(ts)
    sources = list(dict.fromkeys(f["source"] for f in facts))
    return [{"aspect": qtree.LIST_PREDICATE, "facts": len(items), "sources": sources, "best_tier": 0,
             "independent": cov.independent_sites(sources), "status": cov.CONFIRMED if done else cov.WEAK if items else cov.MISSING}]


def _ranked(ts: dict) -> list[dict]:
    """調べる順: 条件についての記述が多いもの → 多くのサイトに出てきたもの → 先に見つけたもの。"""
    return sorted(ts.get("items", []), key=lambda i: (-len({c["predicate"] for c in i["conditions"]}),
                                                      -cov.independent_sites([e["source"] for e in i["evidence"]])))


def merge_same(s: dict, fresh: list[str], ev) -> list[str]:
    """同じ対象の作業をまとめる（列挙で、別の名前の同じ対象が見つかったとき。仕様書 3.3.3 のマージ）。残す作業を返す。"""
    if s.get("shape") != "enumerate":
        return fresh
    seen: dict[str, str] = {}
    keep = []
    for tid in s["task_order"]:
        if s["specs"][tid]["kind"] == "list":
            keep.append(tid)
            continue
        target = s["tasks"][tid].get("target") or {}
        k = target.get("id") or qtree.key(target.get("label") or s["labels"][tid])
        if k in seen and tid in fresh:
            ev("question.op", op="merge", qids=[], into=[], task_ids=[tid], into_task=seen[k],
               why=f"「{s['labels'][tid]}」は「{s['labels'][seen[k]]}」と同じ対象")
            continue
        seen.setdefault(k, tid)
        keep.append(tid)
    s["task_order"] = keep
    return [t for t in fresh if t in keep]


# ---- 先へ進める ----

def advance(flow, s: dict, idle: bool) -> bool:
    """作業の進みに合わせて、次にできることを足す。新しい手順を足したら True（新しい作業は task_order に入る）。"""
    added = bool(s.get("listing")) and _advance_list(flow, s)
    if s.get("stages"):
        _advance_chain(flow, s)
    if idle and all(t in s["expanded"] for t in s["task_order"]):
        return _alternatives(flow, s) or added
    return added


def _planned(s: dict, tid: str) -> bool:
    return any(st["task"] == tid and st["status"] in (ap.PLANNED, ap.RUNNING) for st in s["plan"]["steps"])


def _advance_list(flow, s: dict) -> bool:
    """一覧の問いを進める。別の道筋の手順を足したら True。"""
    list_tid = next(t for t, spec in s["specs"].items() if spec["kind"] == "list")
    leaf = qtree.leaf(s["qtree"], list_tid, qtree.LIST_PREDICATE)
    if list_tid not in s["expanded"] or leaf is None:
        return False
    if not s.get("spawned"):
        if leaf["status"] != qtree.ANSWERED and _planned(s, list_tid):
            return False
        if leaf["status"] != qtree.ANSWERED and flow._time_left(s) >= ALT_MIN_SECONDS and not time_over(s):
            tree, plan = copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
            if _list_alternative(flow, s, tree, plan, list_tid, s["tasks"][list_tid]):
                s.update(qtree=tree, plan=plan)
                return True                                # 別の言葉で探してから、見つけた対象の作業を作る
            s["qtree"] = tree                              # 試したことの印（alt）は残す
        ts = {**s["tasks"][list_tid], "list_done": True}
        s["tasks"] = {**s["tasks"], list_tid: ts}
        ts["coverage"] = list_coverage(ts, s["listing"])
        tree = copy.deepcopy(s["qtree"])
        flow._judge(s, tree, s["tasks"])
        s.update(qtree=tree, spawned=True, spares=[])
        ranked = _ranked(ts)
        want = s["listing"]["want"]
        for item in ranked[:want]:
            _spawn(flow, s, list_tid, item)
        s["spares"] = ranked[want:want + MAX_REPLACEMENTS]
        return False
    for tid in [t for t in s["task_order"] if s["specs"][t].get("spawned_from") and t in s["expanded"]]:
        if tid in s.get("checked", {}) or (_planned(s, tid) and not qtree.goals_met(s["qtree"], tid)):
            continue
        _check_conditions(flow, s, list_tid, tid)
    return False


def _spawn(flow, s: dict, list_tid: str, item: dict) -> None:
    """見つけた対象の作業を作る。一覧のページで確かめた条件の記述は、初めの事実として渡す。"""
    ts = s["tasks"][list_tid]
    columns = list(dict.fromkeys([*criteria(s), *s.get("compare", [])]))
    item = {**item, "name": " ".join(item["name"].split())}
    facts = [{"text": c["text"], "quote": c["quote"], "aspect": c["predicate"], "source": c["source"]} for c in item["conditions"]]
    sources = {e["source"] for e in (*item["evidence"], *item["conditions"])}
    tid = flow._new_task(s, item["name"], _about(item["name"], columns), context=s["listing"]["type"], spawned_from=list_tid,
                   state={"verified": facts, "pages": {u: ts["pages"][u] for u in sources if u in ts.get("pages", {})}})
    s["item_evidence"] = {**s.get("item_evidence", {}), tid: item["evidence"][:3]}


def _check_conditions(flow, s: dict, list_tid: str, tid: str) -> None:
    """調べ終えた対象が条件に合うかを、確かめた事実だけで決める。合わない・分からない対象は報告の本文から外し、次の候補を試す。"""
    s["checked"] = {**s.get("checked", {}), tid: True}
    ts, name = s["tasks"][tid], s["labels"][tid]
    facts = [f for f in ts.get("verified", []) if f.get("aspect") in criteria(s)]
    # 一覧のページで「探す対象」として挙がっていた引用（種類に当てはまるかを決める材料）
    facts += [{"aspect": "種類", "text": name, "quote": e["quote"]} for e in s.get("item_evidence", {}).get(tid, [])]
    verdicts: dict[str, dict] = {}
    if facts or s.get("item_evidence", {}).get(tid):
        try:
            out = flow.nodes._llm("decide", ts).chat_json(v2p.CONDITION_SYSTEM, v2p.condition_user(
                name, [{"predicate": "種類", "condition": f"{s['listing']['type']}である"}, *s["listing"]["criteria"]], facts),
                                                          v2p.CONDITION_SCHEMA)
            verdicts = {c.get("predicate", ""): c for c in out.get("conditions", []) if isinstance(c, dict)}
        except Exception:  # noqa: BLE001 - 決められなければ「分からない」として扱う
            verdicts = {}
    have = {f["aspect"] for f in facts}
    unmet = []
    kind = verdicts.get("種類", {})
    if kind.get("verdict") == "満たさない":
        unmet.append(f"「{s['listing']['type']}」ではない（{str(kind.get('why', ''))[:40]}）")
    for c in s["listing"]["criteria"]:
        v = verdicts.get(c["predicate"], {})
        verdict = v.get("verdict", "分からない") if c["predicate"] in have else "分からない"
        if verdict != "満たす":
            unmet.append(f"{c['predicate']}（{c['condition']}）" + ("を満たさない" if verdict == "満たさない" else "を確かめられなかった"))
    if not unmet:
        return
    why = "・".join(unmet)
    tree, plan = copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
    qids = qtree.disable(tree, tid, why)
    dropped = ap.drop_task(plan, tid, why)
    s.update(qtree=tree, plan=plan, excluded={**s.get("excluded", {}), tid: why}, task_order=[t for t in s["task_order"] if t != tid])
    with telemetry.task(tid):
        ev = telemetry.emitter()
        ev("question.op", op="delete", qids=qids, into=[], why=why)
        for st in dropped:
            ev("plan.update", step_id=st["id"], status=ap.SKIPPED, result=st["result"])
        if tid not in plan["ended"]:
            plan["ended"].append(tid)
            ev("task.end", task_id=tid, status="条件に合わない", why=why, seconds=plan["used"].get(tid, 0.0),
               claims=len(ts.get("verified", [])), sources=len({f["source"] for f in ts.get("verified", [])}))
    if s.get("spares") and not time_over(s):
        item, *s["spares"] = s["spares"]
        _spawn(flow, s, list_tid, item)


def _advance_chain(flow, s: dict) -> None:
    """次の段の主語が決まったら、その段の作業を始める。"""
    st = next((x for x in s["stages"] if x["tid"] not in s["tasks"]), None)
    if st is None or s.get("chain_stop"):
        return
    for var, tid in zip(st["uses"], st["depends_on"]):
        if var in s["bindings"]:
            continue
        source = next(x for x in s["stages"] if x["tid"] == tid)
        leaf = qtree.leaf(s["qtree"], tid, source["predicate"])
        if leaf is None or (leaf["status"] != qtree.ANSWERED and (_planned(s, tid) or tid not in s["expanded"])):
            return
        value = _bind_value(flow, s, leaf)
        if not value:
            s["chain_stop"] = f"「{leaf['text']}」の答えが決まらなかったため、その先の段は調べられなかった"
            return
        if leaf["status"] != qtree.ANSWERED:
            s["assumptions"] = [*s["assumptions"], f"「{leaf['text']}」は出典が十分でないが、「{value}」として先へ進めた"]
        s["bindings"] = {**s["bindings"], var: value}
        tree = copy.deepcopy(s["qtree"])
        tree[leaf["id"]]["bindings"] = {var: value}
        s["qtree"] = tree
        with flow._ctx(s, tid):
            telemetry.emitter()("question.update", **qtree.update_event(tree[leaf["id"]]), task_id=tid)
    mine = {v: s["bindings"][v] for v in st["uses"]}
    subject = st["subject"]
    for var, value in mine.items():
        subject = subject.replace(var, value)
    tree = copy.deepcopy(s["qtree"])
    changed = qtree.bind(tree, st["tid"], mine)
    s["qtree"] = tree
    before = next(x for x in s["stages"] if x["tid"] == st["depends_on"][-1])
    flow._new_task(s, subject, f"{subject}の{st['predicate']}について", tid=st["tid"],
                   context=f"{s['labels'][before['tid']]}の{before['predicate']}")
    for qid in changed:
        with flow._ctx(s, st["tid"]):
            telemetry.emitter()("question.update", **qtree.update_event(tree[qid]), task_id=st["tid"])


def _bind_value(flow, s: dict, leaf: dict) -> str:
    """葉の答え（事実の文）から、次の段の対象の名前を取り出す。使った事実か引用にない名前は認めない。"""
    answers = qtree.ranked_answers(leaf)[:8]
    if not answers:
        return ""
    try:
        out = flow.nodes._llm("decide", s["tasks"][leaf["task"]]).chat_json(v2p.BIND_SYSTEM, v2p.bind_user(leaf["text"], answers), v2p.BIND_SCHEMA)
    except Exception:  # noqa: BLE001 - 取り出せなければ、その先の段は調べない（申告する）
        return ""
    value = str(out.get("value", "")).strip().strip("「」")
    body = normalize(" ".join(t for a in answers for t in (a["value"], *(e["quote"] for e in a["evidence"]))))
    return value if 0 < len(value) <= 60 and normalize(value) in body else ""


def _list_alternative(flow, s: dict, tree: dict, plan: dict, tid: str, ts: dict) -> bool:
    """一覧の問いで、見つけた候補が依頼の数に足りないまま手順を使い切った: 別の言葉で探す道筋を 1 回だけ足す
    （2026-12-19「日本の世界自然遺産」は、検索 3 回・7 ページで 0 件のまま 34 秒で諦めていた）。"""
    q = qtree.leaf(tree, tid, qtree.LIST_PREDICATE)
    if q is None or q.get("alt") or len(ts.get("items", [])) >= s["listing"]["want"]:
        return False
    q["alt"] = True
    try:
        out = flow.nodes._llm("decide", ts).chat_json(v2p.ALT_SYSTEM, v2p.alt_user(
            s["listing"]["type"], "条件に合う対象を探す", [q], ts.get("searched", []), [t for t in ts.get("pages", {}).values() if t]),
            v2p.ALT_SCHEMA)
    except Exception:  # noqa: BLE001 - 考えられなければ、見つかった分で報告する
        return False
    queries = [" ".join(str(p.get("query", "")).split()) for p in out.get("paths", [])]
    query = next((x for x in queries if x and x not in ts.get("searched", [])), "")
    if not query:
        return False
    why = f"別の道筋: {str(next((p.get('why', '') for p in out.get('paths', [])), ''))[:60]}"
    new = ap.add_list_alternative(plan, q, query, why)
    s["tasks"] = {**s["tasks"], tid: {**ts, "list_stale": 0}}
    if tid in plan["ended"]:
        plan["ended"].remove(tid)
    with flow._ctx(s, tid):
        telemetry.emitter()("plan.update", revision={"added": [new], "skipped": [], "why": "対象が足りないので、別の言葉で探す"})
    return True


def _alternatives(flow, s: dict) -> bool:
    """答えられない必須の問いに、別の道筋の検索を 1 回だけ足す（仕様書 3.6）。"""
    if flow._time_left(s) < ALT_MIN_SECONDS or time_over(s):
        return False
    added = False
    tree, plan = copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
    for tid in s["task_order"]:
        ts = s["tasks"][tid]
        todo = [q for q in qtree.open_leaves(tree, tid) if q["weight"] == qtree.MUST and not q.get("alt") and q["kind"] != "list"]
        if not todo or s["specs"].get(tid, {}).get("kind") != "research" or ts.get("web_failures_in_row", 0) >= 2:
            continue
        for q in todo:
            q["alt"] = True
        target = ts.get("target") or {}
        try:
            out = flow.nodes._llm("decide", ts).chat_json(v2p.ALT_SYSTEM, v2p.alt_user(
                target.get("label") or s["labels"].get(tid) or ts["request"], target.get("description", ""), todo, ts.get("searched", []),
                [t for t in ts.get("pages", {}).values() if t]), v2p.ALT_SCHEMA)
        except Exception:  # noqa: BLE001 - 考えられなければ、答えられないとして報告する
            continue
        by_id = {q["id"]: q for q in todo}
        new = []
        for p in out.get("paths", []):
            q, query = by_id.pop(str(p.get("qid", "")), None), " ".join(str(p.get("query", "")).split())
            if q and query and query not in ts.get("searched", []):
                new.append(ap.add_alternative(plan, q, query, f"別の道筋: {str(p.get('why', ''))[:60]}"))
        if new:
            added = True
            s["tasks"] = {**s["tasks"], tid: {**ts, "stale_reads": 0}}      # 収束の数え直し（新しい道筋のページは読む）
            if tid in plan["ended"]:
                plan["ended"].remove(tid)
            with flow._ctx(s, tid):
                telemetry.emitter()("plan.update", revision={"added": new, "skipped": [], "why": "答えられない問いに、別の道筋を足した"})
    s.update(qtree=tree, plan=plan)
    if added:
        plan = copy.deepcopy(plan)
        flow._allot(s, plan)
        s["plan"] = plan
    return added
