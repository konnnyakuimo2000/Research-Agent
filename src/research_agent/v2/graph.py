"""V2.0 の外側のグラフ（仕様書 5 章。実装の段階 S5 まで）。

    START → check_feasibility ─┬─ report_infeasible → END                     （V1.0 と同じ。例 D）
                               └─ identify ─┬─ ask_user → identify             （対象を決める: 同名の候補を聞き返す）
                                            └─ decompose → plan_actions ─(confirm_plan)─▶ decide ─┬─ act → review → decide
                                  ▲                                                               └─ respond → END
                                  └── 新しい作業（次の段・見つかった対象）── review・decide から戻る

- check_feasibility: 調べられるかの判定に、依頼の型・対象の一覧・比べる観点・段・探し方・ファイルの使い方を足して 1 回で決める
  （仕様書 13 章 D-1）。対象ごとに作業（t1, t2, …）を作り、作業ごとに V1.0 の状態を持つ。単一の対象の依頼は作業 t1 の 1 つ
- identify: 作業ごとに依頼の言葉で検索し、対象（Wikidata の候補）を決める。候補が割れたら V1.0 と同じく聞き返す（依頼全体で 2 往復まで）。
  途中で見つけた対象（次の段・列挙の候補）と表の行は、聞き返さずに、名前とどこで見つけたかだけで対象にする
- decompose: 新しい作業の観点を決め、問いの木に足す（単一は V1.0 の CLASSIFY_SYSTEM、複数はまとめて 1 回）。
  比べる依頼では、比べる観点を全作業で同じ名前の必須の観点にする。段をたどる依頼では、すべての段を先に木に置き、後の段は「待ち」
- plan_actions: 新しい作業の手順を並べ、残りの時間を見積もりの比で作業に配る（仕様書 5.3）。設定 confirm_plan なら計画を見せて確かめる
- decide: 全作業の手順から次を選ぶ（action_plan.select）。作業に配った時間を使い切ったら、その作業は飛ばす
- act: 手順の Action を、その作業の V1.0 の状態の上で実行する（作業の文脈を入れるので、イベントに task_id が付く）
- review: 確かめた事実を問いの木の葉の答えに入れ、葉を判定し、読む手順・横の流用の手順を足す。作業が終わったら時間を配り直し、
  先へ進める（v2/stages.py: 次の段・見つかった対象の作業を作る、条件の確かめ、別の道筋）
- respond: 単一の対象は V1.0 の書き方の報告。複数の対象は比較表・対象ごとの節・結論の報告（v2/report.py）

画面の作業記録を V1.0 の部品のまま描けるよう、イベントの作業の名前は V1.0 と同じにする（選ぶ = decide、Action = search・
read_pages・check_conflicts・find_images。仕様書 7.1）。decompose・plan_actions・review は作業として出さない。
"""

from __future__ import annotations

import base64
import copy
import datetime
import re
import time
from collections.abc import Callable
from contextlib import nullcontext

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from research_agent.agent import coverage as cov
from research_agent.agent import imaging, prompts
from research_agent.agent.graph import LLM_OUTAGE
from research_agent.agent.guard import (build_confirm_question, build_question, elapsed, is_ambiguous, pages_to_read,
                                        time_over)
from research_agent.agent.nodes import Nodes
from research_agent.agent.page_choice import keep_for_target
from research_agent.agent.query_plan import request_query
from research_agent.agent.state import MAX_QUESTIONS, setting
from research_agent.config import Settings, load_settings
from research_agent.llm import LLM, WAIT_METER, WaitMeter
from research_agent.tiers import by_tier, canonical, page_tier
from research_agent.tools import searxng, wikimedia
from agenthub_sdk.files import FileDoc, FileStore, FileUnit
from research_agent.v2 import action_plan as ap
from research_agent.v2 import websearch
from research_agent.v2 import files as v2files
from research_agent.v2 import plan_review, qtree, replan, stages, telemetry
from research_agent.v2 import prompts as v2p
from research_agent.v2 import report as v2report
from research_agent.v2 import settings as v2s
from research_agent.v2.nodes import V2Nodes
from research_agent.v2.actions import Actions, ActionResult, initial_state, merge
from research_agent.v2.state import RunState
from research_agent.v2.values import missing_values

MAX_ROUNDS = 16          # 選ぶ回数の上限（作業が 1 つのとき。V1.0 の MAX_STEPS と同じ）
ROUNDS_PER_TASK = 6      # 作業が増えるごとに足す回数（仕様書 10 章）
MAX_IDENTIFY = 2         # 作業ごとの、対象を決めるための検索の回数の上限
SYNTH_RESERVE = 240      # 複数の対象のまとめに残す秒数（仕様書 5.3）
STAGE_SECONDS = 130      # まだ始まっていない作業 1 つの見積もり（時間の配り方で残しておく分）
# 1 回の選びで decide → act → review の 3 手。作業は最大で、対象 10 ＋ 一覧 1 ＋ 入れ替えの候補。資料を読む回数（100 単位）も足す
ROLE = re.compile(r"(所長|社長|会長|総長|学長|理事長|院長|館長|校長|園長|市長|区長|町長|村長|知事|首相|総理|大臣|監督|代表|局長|議長|委員長|頭取|会頭|塾長|"
                  r"センター長|研究科長|学部長|部長|CEO|ＣＥＯ)")
_TITLE_NOTE = re.compile(r"\s*[（(][^）)]*[）)]\s*$")                       # 記事の題の後ろの説明「 (探査機)」
DISAMBIGUATION = re.compile(r"曖昧さ回避|一覧|disambiguation", re.I)   # 同名の別の対象ではなく、名前の案内のページ
RECURSION_LIMIT = 4 * (MAX_ROUNDS + ROUNDS_PER_TASK * (11 + stages.MAX_REPLACEMENTS) + 30) + 100


def _diff(before: dict, after: dict) -> dict:
    """ノードの前後の状態の差分。trace は足した分だけ（LangGraph が足し合わせる）。"""
    out: dict = {}
    for k, v in after.items():
        if k == "trace":
            new = v[len(before.get("trace", [])):]
            if new:
                out["trace"] = new
        elif k not in before or before[k] is not v:
            out[k] = v
    return out


def _next(s: dict) -> int:
    s["v2_step"] = s.get("v2_step", 0) + 1
    return s["v2_step"]


def _multi(s: dict) -> bool:
    """作業に分けて調べる依頼か（段・列挙では、始めは作業が 1 つでも後で増える）。"""
    return s.get("shape", "single") != "single"


def _spec(s: dict, tid: str) -> dict:
    """作業の覚え書き: kind（research / list / file）、context（どこで見つけた対象か）、spawned_from、row（表の行）。"""
    return (s.get("specs") or {}).get(tid, {})


def _label(s: dict, tid: str = "t1") -> str:
    ts = (s.get("tasks") or {}).get(tid) or s
    return (ts.get("target") or {}).get("label") or (s.get("labels") or {}).get(tid) or request_query(s["request"]) or s["request"]


def _max_rounds(s: dict) -> int:
    file_steps = sum(st["kind"] == "file" for st in (s.get("plan") or {}).get("steps", []))
    return MAX_ROUNDS + ROUNDS_PER_TASK * (len(s.get("tasks") or {}) - 1) + file_steps


def _tasks(s: dict) -> dict:
    """作業の状態を書き換える前の写し（チェックポイントにある前の状態を書き換えないように）。"""
    s["tasks"] = {k: dict(v) for k, v in s["tasks"].items()}
    return s["tasks"]


class Flow:
    def __init__(self, nodes: Nodes, files: FileStore | None = None) -> None:
        self.nodes = nodes
        self.actions = Actions(nodes)
        self.files = files

    def _docs(self, s: dict) -> list[FileDoc]:
        if not self.files:
            return []
        return [d for f in s.get("files") or [] if (d := self.files.get(f.get("file_id", "")))]

    def _ctx(self, s: dict, tid: str):
        """作業の文脈（イベントに task_id を付ける）。単一の対象では付けない（V1.0 と同じイベントの並び。仕様書 7.1）。"""
        return telemetry.task(tid) if _multi(s) and tid else nullcontext()

    # ---- 包み: 時間を測り、差分を返す（events なら作業の始まり・終わりのイベントも出す） ----
    def node(self, name: str, fn: Callable[[dict], None], events: bool = True) -> Callable[[RunState], dict]:
        def run(state: RunState) -> dict:
            started = time.perf_counter()
            meter = WaitMeter()
            token = WAIT_METER.set(meter)
            guard = searxng.RESULT_GUARD.set(websearch.guard)   # 検索語と関係のない結果を捨て、検索エンジンの不調を補う
            s = dict(state)
            ev = telemetry.emitter()
            step = _next(s) if events else 0
            if events:
                ev("step.start", node=name, step=step, decision=(s.get("decision") or {}).get("action", ""))
            try:
                fn(s)
            except Exception as e:
                if events and not isinstance(e, GraphBubbleUp):     # 聞き返し（interrupt）は失敗ではない
                    ev("step.end", node=name, step=step, error=f"{type(e).__name__}: {e}")
                raise
            finally:
                WAIT_METER.reset(token)
                searxng.RESULT_GUARD.reset(guard)
            seconds = round(time.perf_counter() - started, 1)
            wait = round(min(seconds, meter.seconds()), 1)
            if events:
                ev("step.end", node=name, step=step, seconds=seconds, llm_wait=max(wait, 0))
            out = _diff(state, s)
            out["trace"] = out.get("trace", []) + [{"node": name, "seconds": seconds} | ({"llm_wait": wait} if wait > 0 else {})]
            if wait > 0:
                out["failures"] = list(dict.fromkeys(s.get("failures", []) + [LLM_OUTAGE]))
            return out
        return run

    def _decision(self, s: dict, action: str, query: str, reason: str, plan_step: str = "", aspect: str = "") -> None:
        """選んだことを、V1.0 と同じ形の判断（decide の作業と decision のイベント）として出す。"""
        ev = telemetry.emitter()
        step = _next(s)
        ev("step.start", node="decide", step=step, decision="")
        ev("decision", llm={"action": action, "reason": reason, "query": query}, action=action, query=query, guard="",
           aspect=aspect, site="", plan=None, plan_step=plan_step)
        ev("step.end", node="decide", step=step, seconds=0)
        s["decision"] = {"action": action, "query": query, "reason": reason}

    def _action(self, s: dict, kind: str, fn: Callable[[], ActionResult]) -> ActionResult:
        """Action を 1 つ実行し、V1.0 と同じ作業の名前で始まり・終わりのイベントを出す。"""
        ev = telemetry.emitter()
        name = ap.V1_NODE[kind]
        step = _next(s)
        ev("step.start", node=name, step=step, decision=name)
        started = time.perf_counter()
        res = fn()
        end = {"error": "; ".join(res.failures)} if not res.ok and res.failures and not res.delta else {}
        ev("step.end", node=name, step=step, seconds=round(time.perf_counter() - started, 1), **end)
        return res

    # ---- 判定と依頼の型 ----
    def check_feasibility(self, s: dict) -> None:
        ev = telemetry.emitter()
        docs = [self._read_image(s, d) for d in self._docs(s)]
        if docs:
            for d in docs:
                ev("file.read", **{**d.info(), "summary": ""}, name=d.name)
            out = self.nodes._llm("decide", s).chat_json(
                v2p.ANALYZE_FILES_SYSTEM,
                v2p.analyze_files_user(s["request"], [{"name": d.name, "kind": d.kind, "summary": d.summary} for d in docs]),
                v2p.ANALYZE_FILES_SCHEMA)
        else:
            out = self.nodes._llm("decide", s).chat_json(v2p.ANALYZE_SYSTEM, s["request"], v2p.ANALYZE_SCHEMA)
        feasibility = {"verdict": out.get("verdict", "unsure"), "reason": out.get("reason", ""),
                       "infeasible_parts": out.get("infeasible_parts", []), "suggestions": out.get("suggestions", [])}
        ev("feasibility", **feasibility)
        plan = stages.analyze(out, docs, v2s.value(s, "max_tasks"), s["request"])
        settings = dict(s.get("settings") or {})
        if plan["shape"] != "single":
            settings.setdefault("max_seconds", min(3600, 300 + 420 * plan["expected"]))     # 9 章: 作業の数で自動に広げる
        s.update(feasibility=feasibility, shape=plan["shape"], title=(out.get("title") or s["request"])[:60], compare=plan["compare"],
                 wants_images=bool(setting(s, "images") and imaging.wants_images(s["request"]) and plan["file_use"] != "only"),
                 settings=settings, file_use=plan["file_use"], stages=plan["stages"], listing=plan["listing"],
                 assumptions=[*s.get("assumptions", []), *plan["assumptions"]], tasks={}, task_order=[], labels={}, specs={},
                 extra_aspects=plan["focus"], aliases=plan["aliases"], bindings={}, expanded=[], new_tasks=[], fresh=[], excluded={}, checked={})
        for target in plan["targets"]:
            self._new_task(s, **target, expected=plan["expected"])
        ev("plan", shape=s["shape"], title=s["title"], targets=[x["label"] for x in plan["targets"] if x["label"]],
           compare=s["compare"], stages=s["stages"], listing=s["listing"], file_use=s["file_use"], reason=out.get("shape_reason", ""))
        s["trace"] = s.get("trace", []) + [{"node": "check_feasibility", "llm": out}]

    def _read_image(self, s: dict, doc: FileDoc) -> FileDoc:
        """渡された画像の中身を文字にする（1 回だけ。結果は取り出しの結果と一緒に残す）。"""
        if doc.kind != "image" or doc.units:
            return doc
        try:
            data = base64.b64encode(self.files.bytes(doc.file_id)).decode()
            out = self.nodes._llm("vision", s).chat_json(
                v2p.FILE_IMAGE_SYSTEM, f"画像の名前: {doc.name}", v2p.FILE_IMAGE_SCHEMA,
                image_data_url=f"data:{self.files.media_type(doc.file_id)};base64,{data}")
        except Exception as e:  # noqa: BLE001 - 読めなくても依頼は続け、読めなかったことを申告する
            doc.warnings.append(f"画像を読み取れませんでした（{type(e).__name__}）")
            s["assumptions"] = [*s.get("assumptions", []), f"渡された画像「{doc.name}」は読み取れなかったため、使わずに調べた"]
            return doc
        text = "\n".join(x for x in (out.get("description", "").strip(), out.get("text", "").strip()) if x)
        if text:
            doc.units, doc.summary = [FileUnit("img", doc.name, text[:7500])], text[:2000]
            self.files.save(doc)
        return doc

    def _new_task(self, s: dict, label: str, request: str, kind: str = "research", tid: str = "", state: dict | None = None,
                  expected: int = 0, **spec) -> str:
        """作業を 1 つ足す（V1.0 の状態の切れ端と、V2.0 の覚え書き specs）。作業の id を返す。"""
        tid = tid or f"t{len(s['tasks']) + 1}"
        settings = dict(s["settings"])
        if _multi(s):
            n = max(1, expected or stages.expected_tasks(s))
            whole = settings.get("max_pages")
            settings["max_pages"] = max(2, min(30, round(whole / n))) if whole else max(4, min(12, round(24 / n)))
        ts = initial_state(request, settings=settings, models=s.get("models"), budget=s.get("budget", ""))
        ts.update(feasibility=s.get("feasibility"), wants_images=bool(s.get("wants_images")) and kind == "research", **(state or {}))
        if kind != "research":                             # 資料そのもの・探す対象の種類。Wikidata で決める対象ではない
            ts["target"] = {"id": "", "label": label, "sitelinks": 0,
                            "description": "利用者が渡した資料" if kind == "file" else "条件に合う対象を探す"}
        s["tasks"] = {**s["tasks"], tid: ts}
        s["labels"] = {**s["labels"], tid: label}
        s["specs"] = {**s["specs"], tid: {"kind": kind, **spec}}
        s["task_order"] = [*s["task_order"], tid]
        return tid

    def report_infeasible(self, s: dict) -> None:
        merge(s, self.nodes.report_infeasible(s))

    # ---- 対象を決める ----
    def identify(self, s: dict) -> None:
        tasks = _tasks(s)
        s["asking"] = ""
        for tid in s["task_order"]:
            ts = tasks[tid]
            tries = ts.get("identify_tries", 0)
            if ts.get("target") or tries >= MAX_IDENTIFY:
                continue
            clar, label, context = ts.get("clarifications", []), s["labels"].get(tid, ""), _spec(s, tid).get("context", "")
            base = request_query(ts["request"])
            query = base if not clar else f"{clar[-1].split('（')[0]} {base}".strip()
            names = qtree.name_variants(label) if label and not clar else None
            if not label and not clar and s.get("aliases"):
                # 別の呼び方でも同名の候補を探す（「マーキュリー」を日本語だけで引くと、惑星の「水星」が候補に出なかった）
                names = list(dict.fromkeys([base, *s["aliases"]]))
            with self._ctx(s, tid):
                self._decision(s, "search", query, "対象を特定するため、依頼の言葉で検索する" if tries == 0 else "答えを手がかりに、対象を探し直す")
                self._action(s, "search", lambda: self.actions.search(ts, query, names))
            ts["identify_tries"] = tries + 1
            with self._ctx(s, tid):
                self._role_check(s, ts, base)
            self._tidy_identified(s, ts, label)
            self._encyclopedia(ts)
            if context and not self._fits(ts.get("target") or {}, label, context):
                # 途中で見つけた対象・表の行: 同名の候補があっても聞き返さず、名前とどこで見つけたかだけで対象にする
                ts["target"] = {"id": "", "label": label, "description": context, "sitelinks": 0}
                ts.update(candidates=[ts["target"]], assumptions=[])
                ts["reading_list"] = keep_for_target(ts.get("reading_list", []), ts.get("pages", {}), [label])
            if not ts.get("target") and is_ambiguous(ts) and s.get("questions_asked", 0) < MAX_QUESTIONS:
                s["asking"] = tid
                return

    def _role_check(self, s: dict, ts: dict, base: str) -> None:
        """役職で人を指す依頼（「〜研究所の所長」）で人に決まったら、「就任 今年」でもう 1 回探し、今その役職にある人か確かめる。
        2026-12-22: 最初の検索に新しい所長が 1 件も出ず、任期を終えた前の所長を対象にして、報告にその前の所長の経歴まで混ぜていた。
        新しい検索でも人が決まらなければ、前の決まり方に戻す。"""
        target = ts.get("target") or {}
        if target.get("id") or not target.get("label") or ts.get("role_checked") or not ROLE.search(target.get("description", "")):
            return
        ts["role_checked"] = True
        saved = {k: copy.deepcopy(ts.get(k)) for k in ("target", "candidates", "known", "assumptions")}
        ts.update(target=None, candidates=[], known=[])
        query = f"{base} 就任 {datetime.date.today().year}"
        self._decision(s, "search", query, f"役職で決めた対象（{target['label']}）が今もその役職にあるか、交代を確かめる")
        self._action(s, "search", lambda: self.actions.search(ts, query, None))
        new = ts.get("target") or {}
        if not new.get("label"):
            ts.update(saved)
        elif qtree.key(new["label"]) != qtree.key(target["label"]):
            ts["assumptions"] = [*(saved["assumptions"] or []),
                                 f"「{target['label']}」も{new.get('description') or '同じ役職'}として出てきたが、就任の時期を確かめ、今の人として「{new['label']}」を調べた"]

    @staticmethod
    def _role_focus(s: dict, ts: dict, focus: list[dict]) -> list[dict]:
        """役職で人に決まった対象（「研究所の所長」→ 江藤浩之）では、依頼の項目「所長」を「所長への就任時期」に替える。
        人に「所長は？」と聞く問いになり、就任の時期が報告に書かれなかった（2026-12-22）。必須の観点の名前も替える。"""
        target = ts.get("target") or {}
        m = ROLE.search(target.get("description", "")) if target.get("label") and not target.get("id") else None
        if not m:
            return focus
        role, out = m.group(1), []
        for f in focus:
            if f["name"] == role:
                name = f"{role}への就任時期"
                s["extra_aspects"] = [name if x == role else x for x in s.get("extra_aspects", [])]
                f = {"name": name, "words": f"{role} 就任"}
            out.append(f)
        return out

    @staticmethod
    def _tidy_identified(s: dict, ts: dict, label: str) -> None:
        """対象を決めた検索の後始末。
        - 聞き返しの候補から、説明のない候補を外す（「マーキュリー」とだけ並び、どれか分からなかった。2 つ以上残るときだけ）
        - 複数の対象の依頼で、依頼に書かれた名前どおりの項目に決まったときは、「一般に〜を指すため」の前提を書かない
          （「奥穂高岳（mountain in Japan）のことと判断」「トヨタ自動車…トヨタヴェルブリッツであれば教えてください」が、
          名前をはっきり書いた依頼や渡された表の行にも付き、報告に 2 回出ていた）"""
        cands = ts.get("candidates", [])
        described = [c for c in cands if str(c.get("description", "")).strip()]
        if 2 <= len(described) < len(cands):
            ts["candidates"] = described
        target = ts.get("target") or {}
        if not _multi(s) or not label or not target.get("label"):
            return
        if qtree.key(target["label"]) in {qtree.key(v) for v in qtree.name_variants(label)}:
            noise = (f"「{target['label']}」は一般に", f"依頼の内容から「{target['label']}", f"「{label}」は百科事典に")
            ts["assumptions"] = [a for a in ts.get("assumptions", []) if not a.startswith(noise)]

    @staticmethod
    def _encyclopedia(ts: dict) -> None:
        """百科事典の項目（Wikidata）で決まらなかった対象でも、同じ名前の Wikipedia の記事があれば読む候補の先頭に入れる。
        2026-12-19「金星探査機あかつき」は、対象が説明だけで決まり（id なし）、Wikipedia の「あかつき (探査機)」を読まずに
        個人のブログから打ち上げの日時を取っていた。記事の題（括弧の説明を除く）が対象の名前と同じものだけを使う。"""
        target = ts.get("target") or {}
        if not target.get("label") or target.get("id") or ts.get("summary_url") or ts.get("encyclopedia_checked"):
            return
        ts["encyclopedia_checked"] = True
        names = {qtree.key(v) for v in qtree.name_variants(target["label"])}
        try:
            pages = wikimedia.search_pages(qtree.query_name(target["label"]), limit=5)
        except Exception:  # noqa: BLE001 - 引けなければ、ほかのページで調べる
            return
        about = f"{target['label']} {target.get('description', '')}"

        def note(title: str) -> str:
            m = _TITLE_NOTE.search(title)
            return m.group(0).strip(" （()）") if m else ""

        def overlaps(word: str) -> bool:
            return word in about or any(word[i:i + 2] in about for i in range(len(word) - 1))

        same = [p for p in pages if qtree.key(_TITLE_NOTE.sub("", p.title)) in names]
        # 題に説明の括弧がある記事（「あかつき (探査機)」「あかつき (列車)」）は、説明が対象の説明と重なるものだけ。
        # 括弧のない同じ題の記事は、括弧付きの記事がほかにないときだけ（あれば、括弧のない「あかつき」は曖昧さ回避のページ）
        noted = [p for p in same if note(p.title)]
        hit = next((p for p in noted if overlaps(note(p.title))), None) or (
            next((p for p in same if not note(p.title)), None) if not noted else None)
        if hit:
            ts["pages"] = {**ts.get("pages", {}), hit.url: f"Wikipedia: {hit.title}"}
            ts["reading_list"] = by_tier([hit.url, *[u for u in ts.get("reading_list", []) if canonical(u) != canonical(hit.url)]])

    @staticmethod
    def _fits(target: dict, label: str, context: str) -> bool:
        """途中で見つけた対象に、Wikidata で決まった項目が合っているか。名前が同じで、説明が見つけた所（種類）と言葉を共有するものだけ。
        「ジオスペース探査衛星「あらせ」」に、同じ呼び名の別の項目「あらせ」が付いた（2026-12-19）。"""
        if not target.get("id"):
            return False
        names = {qtree.key(v) for v in qtree.name_variants(label)}
        words = {w for w in re.split(r"[のと・、\s]+", re.sub(r"[A-Za-z0-9]+", " ", context)) if len(w) >= 2}
        desc = target.get("description", "")
        return qtree.key(target.get("label", "")) in names and any(w in desc or w[-2:] in desc for w in words)

    def ask_user(self, s: dict) -> None:
        tasks = _tasks(s)
        tid = s["asking"]
        ts = tasks[tid]
        ts["questions_asked"] = s.get("questions_asked", 0)
        confirm = bool(ts.get("target"))     # 対象を決めた後なら、途中で見つけた同名の別の対象の確かめ（V1.0 の R-5）
        question = build_confirm_question(ts) if confirm else build_question(ts)
        with self._ctx(s, tid):
            merge(ts, self.nodes.ask_user({**ts, "decision": {"action": "ask_user", "question": question, "confirm_target": confirm}}))
        if confirm and not ts.get("target"):
            self._start_over(s, tid, ts)
        s["questions_asked"], s["asking"] = ts["questions_asked"], ""
        s["clarifications"] = s.get("clarifications", []) + ts.get("clarifications", [])[-1:]

    def _start_over(self, s: dict, tid: str, ts: dict) -> None:
        """違う対象を調べていた: その作業の葉と残りの手順を無効にし、対象を決めるところからやり直す（仕様書 3.3.3 の削除）。"""
        why, ev = "対象を決め直した", telemetry.emitter()
        ts.update(identify_tries=0, candidates=[], subject_type="", rejected=[])
        tree, plan = copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
        # 段の問いは、主語と述語が変わらないのでそのまま使う（答えは、集め直した事実から組み立て直される）
        qids = [] if s["stages"] else qtree.disable(tree, tid, why)
        dropped = ap.drop_task(plan, tid, why)
        s.update(qtree=tree, plan=plan, expanded=[x for x in s["expanded"] if x != tid])
        with self._ctx(s, tid):
            ev("question.op", op="delete", qids=qids, into=[], why=why)
            for st in dropped:
                ev("plan.update", step_id=st["id"], status=ap.SKIPPED, result=st["result"])

    # ---- 問いを分ける ----
    def decompose(self, s: dict) -> None:
        ev = telemetry.emitter()
        tasks, multi = _tasks(s), _multi(s)
        tree = copy.deepcopy(s.get("qtree") or {})
        known = set(tree)
        if not tree:
            tree = qtree.root(s["request"], {"compare": "compare", "enumerate": "list"}.get(s["shape"], "value"))
            for i, st in enumerate(s["stages"]):
                last = i == len(s["stages"]) - 1
                qtree.add_stage(tree, st["tid"], st["subject"], st["predicate"], st["var"],
                                "依頼の答えになる段" if last else "次の段を調べるために決める", waiting=i > 0)
                ev("task.created", task_id=st["tid"], parent="", title=f"{st['subject']} の {st['predicate']}",
                   kind="file" if st["file"] else "research", depends_on=st["depends_on"], spawned_from="")
        fresh = stages.merge_same(s, [x for x in s["task_order"] if x not in s["expanded"]], ev)
        if multi and not s["stages"]:              # 観点より先に知らせる（画面が、観点に対象の名前を付けて描くため）
            for tid in fresh:
                label, spec = _label(s, tid), _spec(s, tid)
                ev("task.created", task_id=tid, parent="", title=f"{label}を探す" if spec["kind"] == "list" else f"{label}を調べる",
                   kind=spec["kind"], depends_on=[], spawned_from=spec.get("spawned_from", ""))
        self._make_aspects(s, tasks, fresh)
        self._trim(s, tree, tasks, fresh)
        must = {*s["compare"], *s.get("extra_aspects", []), *stages.criteria(s)}
        for tid in fresh:
            ts, label, spec = tasks[tid], _label(s, tid), _spec(s, tid)
            ts["coverage"] = self._coverage(s, tid, ts)
            if s["stages"]:
                continue                                   # 段の問いは初めに置いてある
            listing = spec["kind"] == "list"
            title = f"{label}を探す" if listing else ""
            qtree.add_task(tree, tid, label, ts["aspects"], ts.get("subject_type", cov.OTHER_TYPE),
                           s["request"] if not multi else ts["request"], multi, must={qtree.LIST_PREDICATE} if listing else must,
                           kind="list" if listing else "value", title=title, why=spec.get("context") or "依頼にある対象")
        s.update(qtree=tree, new_tasks=fresh)
        for q in tree.values():
            if q["id"] not in known:
                ev("question.created", **qtree.created_event(q))

    def _make_aspects(self, s: dict, tasks: dict, fresh: list[str]) -> None:
        """新しい作業の観点を決める（計画の確かめで直した後など、もう決まっている作業はそのまま）。"""
        todo = [x for x in fresh if not tasks[x].get("aspects")]
        for tid in [x for x in todo if _spec(s, x)["kind"] == "list"]:
            tasks[tid].update(aspects=[{"name": qtree.LIST_PREDICATE, "words": "一覧"}], aspects_origin="依頼", subject_type=cov.OTHER_TYPE)
            with self._ctx(s, tid):
                telemetry.emitter()("aspects", subject_type="一覧", origin="依頼", aspects=[qtree.LIST_PREDICATE])
            todo.remove(tid)
        if s["stages"]:
            for tid in todo:
                self._classify_many(s, tasks, [tid], [next(x for x in s["stages"] if x["tid"] == tid)["predicate"]])
        elif _multi(s):
            if todo:
                self._classify_many(s, tasks, todo, list(dict.fromkeys([*stages.criteria(s), *s["compare"]])))
        elif todo:
            ts = tasks["t1"]
            out = self.nodes._llm("decide", ts).chat_json(prompts.CLASSIFY_SYSTEM, prompts.classify_user(ts, cov.type_guides()),
                                                        prompts.classify_schema(cov.type_names()))
            subject_type = out.get("subject_type") if out.get("subject_type") in cov.type_names() else cov.OTHER_TYPE
            aspects, origin = cov.make_aspects(out.get("aspects"), subject_type)
            focus = self._role_focus(s, ts, [{"name": n, "words": n} for n in s.get("extra_aspects", [])])
            # 依頼で聞かれている項目と重なるお手本の観点（「高さ」に対する「高さ・規模」、「開業した年」に対する「開業年」）は外す
            # （事実がどちらに入るか割れないように）。LLM の作った観点どうしの重なりも 1 つにする
            kept: list[dict] = []
            for a in [*focus, *aspects]:
                if not any(qtree.similar_aspect(a["name"], k["name"]) for k in kept):
                    kept.append(a)
            aspects = kept
            aspects = aspects[:cov.MAX_ASPECTS]
            ts.update(subject_type=subject_type, aspects=aspects, aspects_origin=origin)
            telemetry.emitter()("aspects", subject_type=subject_type, origin=origin, aspects=[a["name"] for a in aspects])
        for tid in todo:                                   # 表の行の、調べる観点と同じ名前の列の値は、資料の事実として先に入れる
            row = _spec(s, tid).get("row")
            if row and (doc := self.files.get(row[0])):
                ts, (url, title) = tasks[tid], v2files.row_source(doc, row[1])
                ts.update(verified=[*ts.get("verified", []), *v2files.row_facts(doc, row[1], [a["name"] for a in ts["aspects"]])],
                          pages={**ts.get("pages", {}), url: title},
                          page_tiers={**ts.get("page_tiers", {}), canonical(url): v2files.USER_TIER})

    def _classify_many(self, s: dict, tasks: dict, tids: list[str], columns: list[str]) -> None:
        """複数の対象の種類と観点を 1 回で決める（仕様書 5.4）。決まった観点（columns）があれば、その名前のまま全作業の観点にする。"""
        targets = [{"label": _label(s, x), "description": (tasks[x].get("target") or {}).get("description", "")} for x in tids]
        names = cov.type_names()
        try:
            out = self.nodes._llm("decide", s).chat_json(v2p.CLASSIFY_MANY_SYSTEM,
                                                       v2p.classify_many_user(s["request"], targets, columns, cov.type_guides()),
                                                       v2p.classify_many_schema(names))
            items = out.get("targets", [])
        except Exception:  # noqa: BLE001 - 分類できなくても、決まった観点とお手本の観点で続ける
            items = []
        by_name = {str(i.get("target", "")).strip(): i for i in items if isinstance(i, dict)}
        for n, tid in enumerate(tids):
            ts = tasks[tid]
            item = by_name.get(_label(s, tid)) or (items[n] if n < len(items) and isinstance(items[n], dict) else {})
            subject_type = item.get("subject_type") if item.get("subject_type") in names else cov.OTHER_TYPE
            if columns:
                words = {a.get("name"): a.get("words", "") for a in item.get("aspects", []) if isinstance(a, dict)}
                aspects, origin = [{"name": c, "words": words.get(c) or c} for c in columns], "比べる観点"
            else:
                aspects, origin = cov.make_aspects(item.get("aspects"), subject_type)
            ts.update(subject_type=subject_type, aspects=aspects, aspects_origin=origin)
            with self._ctx(s, tid):
                telemetry.emitter()("aspects", subject_type=subject_type, origin=origin, aspects=[a["name"] for a in aspects])

    def _trim(self, s: dict, tree: dict, tasks: dict, fresh: list[str]) -> None:
        """葉の数の上限（max_leaves）を超えるとき、任意 → 標準の観点から外す（必須は残す）。"""
        over = len(qtree.leaves(tree)) + sum(len(tasks[x]["aspects"]) for x in fresh) - v2s.value(s, "max_leaves")
        if over <= 0 or s["stages"]:
            return
        dropped = []
        must = {*s["compare"], *s.get("extra_aspects", []), *stages.criteria(s), qtree.LIST_PREDICATE}
        for level in (qtree.OPTIONAL, qtree.STANDARD):
            for tid in reversed(fresh):
                ts = tasks[tid]
                checklist = {a["name"] for a in cov.aspects_for(ts.get("subject_type", ""))}
                for a in reversed(list(ts["aspects"])):
                    if over > 0 and a["name"] not in must and qtree.weight_of(a, s["request"], checklist) == level:
                        ts["aspects"] = [x for x in ts["aspects"] if x is not a]
                        dropped.append(a["name"])
                        over -= 1
        if dropped:
            s["assumptions"] = [*s["assumptions"], f"問いの数が多いため、次の観点は一部の対象で調べていない: {'・'.join(dict.fromkeys(dropped))}"]

    # ---- 行動計画 ----
    def plan_actions(self, s: dict) -> None:
        ev = telemetry.emitter()
        plan = copy.deepcopy(s.get("plan") or {}) or {**ap.finish([]), "ended": [], "started": []}
        before, tasks = len(plan["steps"]), _tasks(s)
        for tid in s["new_tasks"]:
            ts, kind = tasks[tid], _spec(s, tid)["kind"]
            if kind == "list":
                ap.add_list_steps(plan["steps"], s["qtree"], tid, stages.list_queries(s["listing"]))
            else:
                ap.add_task_steps(plan["steps"], s["qtree"], tid, _label(s, tid), has_target=bool(ts.get("target")),
                                  wants_images=bool(ts.get("wants_images")), file_reads=self._file_reads(s, tid, ts), web=kind != "file")
        plan["ended"] = [x for x in plan["ended"] if x not in s["new_tasks"]]
        s.update(expanded=[*s["expanded"], *s["new_tasks"]], new_tasks=[])
        plan["est_seconds"] = round(sum(st["est_seconds"] for st in plan["steps"]), 1)
        self._allot(s, plan)
        s["plan"] = plan
        event = ap.event(plan, setting(s, "max_seconds"))
        if not before:
            ev("action_plan", **event)
        elif len(plan["steps"]) > before:
            ev("plan.update", revision={"added": event["steps"][before:], "skipped": [], "why": "新しく始める作業の手順"}, budgets=plan["budgets"])

    def _file_reads(self, s: dict, tid: str, ts: dict) -> list[list[str]]:
        """この作業で読む資料の単位（1 回に読む分ごと）。"""
        alone = _spec(s, tid)["kind"] == "file"
        if not (alone or s["file_use"] == "source") or not (docs := self._docs(s)):
            return []
        limit = v2s.value(s, "file_units")
        limit = limit if alone else max(4, limit // stages.expected_tasks(s))
        words = [_label(s, tid), *(w for a in ts["aspects"] for w in (a["name"], *a.get("words", "").split()))]
        urls, left = v2files.pick_units(docs, words, limit)
        if left and not any(a.startswith("渡された資料が長い") for a in s["assumptions"]):
            s["assumptions"] = [*s["assumptions"], f"渡された資料が長いため、関係の深い {len(urls)} か所だけを読んだ（読んでいないのは {left} か所）"]
        v2files.attach(ts, docs, urls)
        return [urls[i:i + ap.FILE_UNITS_PER_READ] for i in range(0, len(urls), ap.FILE_UNITS_PER_READ)]

    def _allot(self, s: dict, plan: dict) -> None:
        """残りの時間を作業に配る。まだ始まっていない作業（待っている段・これから見つかる対象）の分は残しておく。"""
        started = len(s["task_order"]) if s["stages"] or not s.get("spawned") else stages.expected_tasks(s)
        ap.allot(plan, self._time_left(s), max(0, stages.expected_tasks(s) - started) * STAGE_SECONDS)

    # ---- 計画を確かめる（設定 confirm_plan。仕様書 3.5 の 6） ----
    def confirm_plan(self, s: dict) -> None:
        ev = telemetry.emitter()
        mode = s.get("confirm_mode", "")
        question = plan_review.question(s, mode)
        ev("question", question=question, choices=not mode)
        answer = str(interrupt({"question": question})).strip()
        ev("answer", question=question, answer=answer)
        result = plan_review.apply(s, mode, answer)
        s["confirm_mode"], s["plan_state"] = result.mode, result.state
        if result.state == "stop":
            s["answer"] = "計画を確かめたところで、調査をやめました。調べたい形が決まったら、もう一度依頼してください。"
        elif result.state == "changed":
            tasks = _tasks(s)
            for tid, aspects in result.aspects.items():
                tasks[tid]["aspects"] = aspects
            s.update(task_order=result.task_order, tasks={x: tasks[x] for x in result.task_order}, qtree={}, plan={}, expanded=[],
                     extra_aspects=result.extra)
            ev("question.op", op="reset", qids=[], into=[], why="利用者が計画を直した")

    def _time_left(self, s: dict) -> float:
        return setting(s, "max_seconds") - (SYNTH_RESERVE if _multi(s) else 0) - elapsed(s)

    # ---- 選ぶ ----
    def decide(self, s: dict) -> None:
        ev = telemetry.emitter()
        plan = copy.deepcopy(s["plan"])
        s["plan"], s["next_step"] = plan, ""
        stop = ("時間の上限に近づいた" if time_over(s) else "選ぶ回数の上限に達した" if s.get("rounds", 0) >= _max_rounds(s) else "")
        if stop:
            for st in plan["steps"]:
                if st["status"] == ap.PLANNED:
                    st["status"], st["result"] = ap.SKIPPED, {"why": stop}
                    with self._ctx(s, st["task"]):
                        ev("plan.update", step_id=st["id"], status=ap.SKIPPED, result=st["result"])
            self._decision(s, "respond", "", f"{stop}ため、わかった範囲で報告する")
            return
        while True:
            step, skipped = ap.select(plan, s["qtree"], lambda tid: s["tasks"][tid])
            for st, why in skipped:
                with self._ctx(s, st["task"]):
                    ev("plan.update", step_id=st["id"], status=ap.SKIPPED, result={"why": why})
            if step is not None or not self._advance(s, idle=True):
                break
            plan = s["plan"]
            if s["fresh"]:
                return                                     # 新しい作業がある: 対象を決めるところから（identify へ）
        if step is None:
            why = "必須・標準の観点がすべて目標に届いた" if qtree.goals_met(s["qtree"]) else "行動計画の手順を終えた"
            self._decision(s, "respond", "", f"{why}ので報告する")
            return
        step["status"] = ap.RUNNING
        s["next_step"], s["rounds"] = step["id"], s.get("rounds", 0) + 1
        with self._ctx(s, step["task"]):
            ev("plan.update", step_id=step["id"], status=ap.RUNNING)
            self._decision(s, ap.V1_NODE[step["kind"]], step["args"].get("query", ""), step["why"], plan_step=step["id"],
                           aspect=step["args"].get("aspect", ""))

    # ---- 実行する ----
    def act(self, s: dict) -> None:
        plan = copy.deepcopy(s["plan"])
        s["plan"] = plan
        tasks = _tasks(s)
        step = next(st for st in plan["steps"] if st["id"] == s["next_step"])
        tid, kind, args = step["task"], step["kind"], step["args"]
        ts = tasks[tid]
        before = len(ts.get("verified", []))
        target = ts.get("target") or {}
        meter = WAIT_METER.get()
        waited_before = meter.seconds() if meter else 0.0
        with self._ctx(s, tid):
            if tid not in plan["started"] and _multi(s):
                plan["started"].append(tid)
                telemetry.emitter()("task.start", task_id=tid, title=f"{_label(s, tid)}を調べる")
            if kind == "search":
                res = self._action(s, kind, lambda: self.actions.search(ts, args["query"], qtree.name_variants(target["label"]) if target.get("label") else None,
                                                                        aspect=args.get("aspect", ""), site=args.get("site", "")))
            elif kind == "read" and args.get("urls"):          # 足した問いの観点で読み直す（v2/replan.py）
                res = self._action(s, kind, lambda: self.actions.reread(ts, args["urls"], args.get("aspects", [])))
                ts["coverage"] = self._coverage(s, tid, ts)
                self._coverage_event(ts)
            elif kind == "read":
                res = self._action(s, kind, lambda: self.actions.read_v1(ts))
            elif kind == "file":
                res = self._action(s, kind, lambda: self.actions.files(ts, args["urls"]))
            elif kind == "list_search":
                res = self._action(s, kind, lambda: self.actions.list_search(ts, args["query"]))
            elif kind == "list":
                res = self._action(s, kind, lambda: self.actions.read_list(ts, s["request"], s["listing"]))
                ts["verified"] = stages.item_facts(ts)
            elif kind == "lookup":
                res = self._action(s, kind, lambda: self.actions.lookup(ts))
            elif kind == "conflicts":
                res = self._action(s, kind, lambda: self.actions.conflicts(ts))
            else:
                res = self._action(s, kind, lambda: self.actions.images(ts))
            rejected = self._check_values(s, ts, tid, before) if kind in ("read", "file") else []
            if not rejected and (kind == "list" or any(v2files.is_upload(f["source"]) for f in ts.get("verified", []))):
                # V1.0 の読み取りは資料も Web の出典として数えるので、数え直して知らせる
                ts["coverage"] = self._coverage(s, tid, ts)
                self._coverage_event(ts)
        gained = ts.get("verified", [])[before:]
        by_q = {}
        for q in qtree.leaves(s["qtree"]):
            if q.get("task") == tid:
                n = sum(1 for f in gained if f.get("aspect") == q["predicate"])
                if n:
                    by_q[q["id"]] = n
        if kind in ("search", "list_search"):
            done = bool(res.pages or res.reading)
        elif kind in ("read", "file", "list"):
            done = bool(gained)
        elif kind == "lookup":
            done = bool(res.value)
        else:
            done = res.ok
        step["status"] = ap.DONE if done else ap.EMPTY
        step["result"] = {"claims": len(gained), "rejected": len(rejected), "by_question": by_q, "seconds": res.seconds,
                          "failures": res.failures}
        # LLM につながらずに待った時間は、作業の持ち時間に数えない（依頼全体の時間 guard.elapsed と同じ。前は数えていたので、
        # 接続が切れた間に持ち時間を使い切り、残りの検索をすべて飛ばしていた。2026-12-16）
        waited = max(0.0, (meter.seconds() if meter else 0.0) - waited_before)
        plan["used"][tid] = round(plan["used"].get(tid, 0.0) + max(0.0, res.seconds - waited), 2)
        with self._ctx(s, tid):
            telemetry.emitter()("plan.update", step_id=step["id"], status=step["status"], result=step["result"])

    def _check_values(self, s: dict, ts: dict, tid: str, before: int) -> list[dict]:
        """読んだ事実のうち、文の数が引用にないものを捨てる（仕様書 3.4.3）。捨てたら網羅表を作り直して知らせる。"""
        verified = ts.get("verified", [])
        ignore = [_label(s, tid), s["request"], ts["request"]]
        kept, rejected = list(verified[:before]), []
        for f in verified[before:]:
            missing = missing_values(f.get("text", ""), f.get("quote", ""), ignore)
            (rejected if missing else kept).append({**f, "missing": missing} if missing else f)
        if not rejected:
            return []
        ts["verified"] = kept
        ts["rejected"] = ts.get("rejected", []) + rejected
        s["rejected"] = s.get("rejected", []) + [{**f, "task": tid} for f in rejected]
        ts["coverage"] = self._coverage(s, tid, ts)
        telemetry.emitter()("value.rejected", facts=[{k: f.get(k) for k in ("text", "quote", "source", "aspect", "missing")} for f in rejected])
        self._coverage_event(ts)
        return rejected

    def _coverage(self, s: dict, tid: str, ts: dict) -> list[dict]:
        if _spec(s, tid)["kind"] == "list":
            return stages.list_coverage(ts, s["listing"])
        rows = v2files.coverage(ts)
        if _spec(s, tid)["kind"] == "file":                # 資料だけで答える作業では、資料にあれば答えたとする（仕様書 3.3.4）
            rows = [{**r, "file_only_ok": True} for r in rows]
        return rows

    @staticmethod
    def _coverage_event(ts: dict) -> None:
        telemetry.emitter()("coverage", rows=[{k: r[k] for k in ("aspect", "facts", "status", "best_tier", "independent")} for r in ts["coverage"]])

    # ---- 見直し ----
    def _judge(self, s: dict, tree: dict, tasks: dict, final: bool = False) -> None:
        """確かめた事実を葉の答えに入れ、問いの状態を決め直す。変わった問いを画面へ送る。"""
        ev = telemetry.emitter()
        changed: list[str] = []
        for tid in s["task_order"]:
            ts = tasks[tid]
            changed += qtree.set_answers(tree, tid, ts.get("verified", []), lambda url, ts=ts: page_tier(url, ts))
        changed += qtree.judge(tree, {t: tasks[t].get("coverage", []) for t in s["task_order"]}, final=final)
        for qid in dict.fromkeys(changed):
            tid = tree[qid].get("task", "")
            with self._ctx(s, tid):
                ev("question.update", **qtree.update_event(tree[qid]), task_id=tid if _multi(s) else "")

    def review(self, s: dict) -> None:
        ev = telemetry.emitter()
        tree, plan = copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
        tasks = _tasks(s)
        step = next((st for st in plan["steps"] if st["id"] == s.get("next_step")), None)
        tid = step["task"] if step else s["task_order"][0]
        ts = tasks[tid]
        self._judge(s, tree, tasks)
        kind, added = _spec(s, tid)["kind"], None
        if kind == "list":
            leaf = qtree.leaf(tree, tid, qtree.LIST_PREDICATE)
            if leaf and leaf["status"] == qtree.OPEN and ts.get("list_urls") and ts.get("list_stale", 0) < stages.MAX_STALE_LISTS \
                    and (added := ap.add_list_read(plan, tid, leaf["id"])):
                with self._ctx(s, tid):
                    ev("plan.update", revision={"added": [added], "skipped": [], "why": added["why"]})
        elif kind == "research" and not qtree.goals_met(tree, tid) and pages_to_read(ts) and ts.get("stale_reads", 0) < 2:
            added = ap.add_read(plan, tree, "答えていない観点があり、読むページが残っている", task=tid)
            if added:
                with self._ctx(s, tid):
                    ev("plan.update", revision={"added": [added], "skipped": [], "why": added["why"]})
        if _multi(s):
            self._borrow_sites(s, tree, plan, ev)
        s.update(qtree=tree, plan=plan)
        replan.apply(self, s, tid, step)                   # 途中で出てきた新しい問いを足す（3.7 の 7）
        self._advance(s)
        if ts.get("new_ambiguity") and (self._is_sibling(s, tid, ts["new_ambiguity"]) or DISAMBIGUATION.search(ts["new_ambiguity"])
                                        or not self._same_name(s, tid, ts["new_ambiguity"])):
            # 同じ依頼で調べている別の対象のページだった（比べる相手など）、曖昧さ回避・一覧のページだった
            # （「富士」の曖昧さ回避ページを読んで「富士山で合っていますか」と聞いていた）、または名前の違う関係のあるもの
            # （「はやぶさ2」を調べていて「はやぶさ（初代）」と聞いていた。2026-12-22）: 聞かない
            ts["new_ambiguity"] = ""
        if (kind == "research" and ts.get("new_ambiguity") and not ts.get("ambiguity_asked") and not _spec(s, tid).get("context")
                and tid in s["task_order"] and not time_over(s) and s.get("questions_asked", 0) < MAX_QUESTIONS):
            s["asking"] = tid                              # 途中で同名の別の対象が見つかった（V1.0 の R-5）: 合っているか聞く

    @staticmethod
    def _same_name(s: dict, tid: str, other: str) -> bool:
        """途中で見つかった別の対象の名前に、調べている対象の名前（短い呼び名・別名を含む）が入っているか。同じ名前のものだけを聞く。"""
        label = _label(s, tid)
        names = [*qtree.name_variants(label), (s.get("labels") or {}).get(tid, "")]
        # 依頼の言葉の別名（「iPS細胞研究所」「CiRA」）は、対象が依頼の言葉そのものを指すときだけ使う。役職から人に決まったとき
        # （「研究所の所長」→ 江藤浩之）は対象の別名ではない（「山中伸弥（研究所の元所長）」を同名の別のものとして聞いていた）
        said = [request_query(s.get("request", "")), *(s.get("aliases") or [])]
        mine = qtree.key(label)
        if len(s["task_order"]) == 1 and any(mine in qtree.key(n) or qtree.key(n) in mine for n in said if len(qtree.key(n)) >= 2):
            names += s.get("aliases") or []
        text = qtree.key(other)
        return any(len(qtree.key(n)) >= 2 and qtree.key(n) in text for n in names if n)

    @staticmethod
    def _is_sibling(s: dict, tid: str, other: str) -> bool:
        """途中で見つかった「同名の別の対象」が、同じ依頼のほかの作業の対象か（「はやぶさ」を調べていて見つけた「はやぶさ2」）。"""
        mine, text = qtree.key(_label(s, tid)), qtree.key(other)
        names = {qtree.key(n) for t in s["task_order"] if t != tid for n in (_label(s, t), s["labels"].get(t, "")) if n}
        return any(n != mine and n in text for n in names)

    def _advance(self, s: dict, idle: bool = False) -> bool:
        """先へ進める: 次の段・見つかった対象の作業を作り、条件を確かめ、終わった作業を締める（v2/stages.py）。
        idle は、選べる手順がなくなったとき（このときだけ、答えられない問いの別の道筋を考える）。新しい作業か手順ができたら True。"""
        added = stages.advance(self, s, idle)
        s["fresh"] = [x for x in s["task_order"] if x not in s["expanded"]]
        if _multi(s):
            plan = copy.deepcopy(s["plan"])
            self._end_tasks(s, s["qtree"], plan, telemetry.emitter())
            s["plan"] = plan
        return added or bool(s["fresh"])

    def _borrow_sites(self, s: dict, tree: dict, plan: dict, ev) -> None:
        """横の流用（仕様書 3.7 の 4）: ほかの作業で同じ観点の事実が取れた信頼度の高いサイト（Tier 1〜2）で、まだ答えていない葉を探す。"""
        for q in qtree.open_leaves(tree):
            if q["weight"] not in (qtree.MUST, qtree.STANDARD):
                continue
            if any(st["origin"] == "横の流用" and st["questions"] == [q["id"]] for st in plan["steps"]):
                continue
            others = [o for t in s["task_order"] if t != q["task"] and (o := qtree.leaf(tree, t, q["predicate"]))]
            good = next(((o["task"], e["source"]) for o in others for a in o.get("answers", []) for e in a["evidence"] if 1 <= e["tier"] <= 2), None)
            if not good:
                continue
            from_task, url = good
            added = ap.add_site_search(plan, q, _label(s, q["task"]), qtree.site(url), from_task)
            if added:
                with self._ctx(s, q["task"]):
                    ev("plan.update", revision={"added": [added], "skipped": [], "from_task": from_task, "why": added["why"]})

    def _end_tasks(self, s: dict, tree: dict, plan: dict, ev, final: bool = False) -> None:
        """手順の残っていない作業を終わりにし、余った時間を残りの作業に配り直す（仕様書 5.3・3.7 の 5）。final なら残りもすべて締める。"""
        ended = False
        for tid in s["task_order"]:
            if tid not in s["expanded"] or tid in plan["ended"] or not final and any(
                    st["task"] == tid and st["status"] in (ap.PLANNED, ap.RUNNING) for st in plan["steps"]):
                continue
            plan["ended"].append(tid)
            ended = True
            node = qtree.task_node(tree, tid) or {}
            # 終わったときの様子: 必須がそろった / 目標に届かない問いがあるが答えは一部ある / 何も分からなかった
            status = node.get("status", "") if node.get("status") == qtree.ANSWERED else (
                "一部だけ答えた" if any(q.get("answers") for q in qtree.leaves(tree) if q.get("task") == tid) else qtree.UNANSWERED)
            with self._ctx(s, tid):
                ev("task.end", task_id=tid, status=status, seconds=plan["used"].get(tid, 0.0),
                   claims=len(s["tasks"][tid].get("verified", [])),
                   sources=len({f["source"] for f in s["tasks"][tid].get("verified", [])}))
        if ended:
            self._allot(s, plan)
            ev("plan.update", budgets=plan["budgets"])

    # ---- 報告 ----
    def respond(self, s: dict) -> None:
        tasks = _tasks(s)
        if s.get("qtree"):
            tree = copy.deepcopy(s["qtree"])
            self._judge(s, tree, tasks, final=True)
            s["qtree"] = tree
            if _multi(s):
                plan = copy.deepcopy(s["plan"])
                self._end_tasks(s, tree, plan, telemetry.emitter(), final=True)
                s["plan"] = plan
        if not _multi(s):
            ts = tasks["t1"]
            ts["conflicts"] = v2files.with_disagreements(ts.get("conflicts", []), qtree.leaves(s.get("qtree") or {}))
            coverage, note = ts.get("coverage", []), v2report.file_only_note(s, ts.get("coverage", []))
            if _spec(s, "t1").get("kind") == "file":
                # 資料だけで答える依頼: 見つからなかった観点は「信頼できる出典が見つからなかった」ではなく、資料に書かれていなかったと書く
                if missing := [r["aspect"] for r in coverage if r["status"] == cov.MISSING]:
                    note = "\n- ".join(x for x in (note, f"{'・'.join(missing)}: 渡された資料には書かれていませんでした") if x)
                coverage = [r for r in coverage if r["status"] != cov.MISSING]
            merge(ts, self.nodes.respond({**ts, "verified": v2files.marked(ts.get("verified", [])), "trace": s.get("trace", []),
                                          "coverage": coverage, "feasibility": s.get("feasibility"), "stop_note": note,
                                          "assumptions": s.get("assumptions", []) + ts.get("assumptions", [])}))
            for k, v in ts.items():              # 単一の対象: 作業の状態を、結果（V1.0 の result_of）が読む最上位に写す
                if k != "trace":
                    s[k] = v
            return
        answer, view, table, s["comparison"] = v2report.synthesize(s, self.nodes._llm("report", s))
        # 報告の出典番号の表をそのまま残す（結果の成果物の s{n} を本文の [n]・比較表と同じ表から作る。
        # 作り直すと、作業ごとの状態にだけある各対象の概要の URL が抜け、番号がずれていた。再レビュー P1-1）
        s["report_sources"] = list(table.sources)
        s.update(answer=answer, **{k: view[k] for k in ("verified", "coverage", "conflicts", "images", "image_log", *v2report.UNION_KEYS)})
        if view.get("images_checked"):
            s["images_checked"] = True


def _route_feasibility(state: RunState) -> str:
    return "report_infeasible" if (state.get("feasibility") or {}).get("verdict") == "no" else "identify"


def _route_identify(state: RunState) -> str:
    if state.get("asking"):
        return "ask_user"
    return "decompose" if any(x not in state["expanded"] for x in state["task_order"]) else "decide"


def _route_planned(state: RunState) -> str:
    return "confirm_plan" if v2s.value(state, "confirm_plan") and state.get("plan_state") != "go" else "decide"


def _route_confirmed(state: RunState) -> str:
    return {"stop": END, "changed": "decompose", "go": "decide"}.get(state.get("plan_state", ""), "confirm_plan")


def _route_decide(state: RunState) -> str:
    return "act" if state.get("next_step") else "identify" if state.get("fresh") else "respond"


def _route_review(state: RunState) -> str:
    return "ask_user" if state.get("asking") else "identify" if state.get("fresh") else "decide"


def build_graph(settings: Settings | None = None, llm: LLM | None = None, checkpointer=None, files: FileStore | None = None):
    settings = settings or load_settings()
    flow = Flow(V2Nodes(settings, llm or LLM(settings)), files)
    g = StateGraph(RunState)
    for name, events in (("check_feasibility", True), ("report_infeasible", True), ("identify", False), ("ask_user", True),
                         ("decompose", False), ("plan_actions", False), ("confirm_plan", False), ("decide", False), ("act", False),
                         ("review", False), ("respond", True)):
        g.add_node(name, flow.node(name, getattr(flow, name), events))
    g.add_edge(START, "check_feasibility")
    g.add_conditional_edges("check_feasibility", _route_feasibility, ["report_infeasible", "identify"])
    g.add_edge("report_infeasible", END)
    g.add_conditional_edges("identify", _route_identify, ["ask_user", "decompose", "decide"])
    g.add_edge("ask_user", "identify")
    g.add_edge("decompose", "plan_actions")
    g.add_conditional_edges("plan_actions", _route_planned, ["confirm_plan", "decide"])
    g.add_conditional_edges("confirm_plan", _route_confirmed, ["confirm_plan", "decompose", "decide", END])
    g.add_conditional_edges("decide", _route_decide, ["act", "identify", "respond"])
    g.add_edge("act", "review")
    g.add_conditional_edges("review", _route_review, ["ask_user", "identify", "decide"])
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
