"""V2.0 の外側のグラフ（仕様書 5 章。実装の段階 S1: 単一の対象の依頼）。

    START → check_feasibility ─┬─ report_infeasible → END                    （V1.0 と同じ。例 D）
                               └─ identify ─┬─ ask_user → identify            （対象を決める: 同名の候補を聞き返す）
                                            └─ decompose → plan_actions → decide ─┬─ act → review → decide
                                                                                  └─ respond → END

- identify: 依頼の言葉で検索し、対象（Wikidata の候補）を決める。候補が割れたら V1.0 と同じく聞き返す
- decompose: 対象の種類と観点を決め（V1.0 の CLASSIFY_SYSTEM）、問いの木（根 + 観点の葉）と知識グラフの主語を作る
- plan_actions: 行動計画（手順・見積もり）を立てる。画面へ action_plan
- decide: 行動計画から次の手順を選ぶ（重み ÷ 見積もりの最良優先）。V1.0 の判断の LLM と調べる順の決まりの代わり
- act: 手順の Action を実行する（V1.0 の Action を包んだ層）。読んだ事実は、文の数が引用にあるかを確かめる（値の照合）
- review: 事実を知識グラフに入れ、葉の問いの答えを判定し、読むページが残っていれば読む手順を足す
- respond: V1.0 の報告の書き方で報告を書く（単一の対象の報告の形は V1.0 と同じ。仕様書 G-4）

画面の作業記録を V1.0 の部品のまま描けるよう、イベントの作業の名前は V1.0 と同じにする: 選ぶ = decide、Action = search・
read_pages・check_conflicts・find_images（仕様書 7.1）。decompose・plan_actions・review は作業として出さない。
"""

from __future__ import annotations

import copy
import time
from collections.abc import Callable

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph

from research_agent.agent import coverage as cov
from research_agent.agent import prompts
from research_agent.agent.graph import LLM_OUTAGE
from research_agent.agent.guard import build_question, is_ambiguous, pages_to_read, time_over
from research_agent.agent.nodes import Nodes
from research_agent.agent.query_plan import request_query
from research_agent.agent.state import MAX_QUESTIONS, setting
from research_agent.config import Settings, load_settings
from research_agent.llm import LLM, WAIT_METER, WaitMeter
from research_agent.tiers import page_tier
from research_agent.v2 import action_plan as ap
from research_agent.v2 import kg as kgm
from research_agent.v2 import qtree, telemetry
from research_agent.v2.actions import Actions, ActionResult, merge
from research_agent.v2.state import RunState
from research_agent.v2.values import missing_values

MAX_ROUNDS = 16          # 選ぶ回数の上限（V1.0 の MAX_STEPS と同じ）
MAX_IDENTIFY = 2         # 対象を決めるための検索の回数の上限
RECURSION_LIMIT = 4 * MAX_ROUNDS + 20   # 1 回の選びで decide → act → review の 3 手（仕様書 10 章）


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


def _label(s: dict) -> str:
    return (s.get("target") or {}).get("label") or request_query(s["request"]) or s["request"]


class Flow:
    def __init__(self, nodes: Nodes) -> None:
        self.nodes = nodes
        self.actions = Actions(nodes)

    # ---- 包み: 時間を測り、差分を返す（events なら作業の始まり・終わりのイベントも出す） ----
    def node(self, name: str, fn: Callable[[dict], None], events: bool = True) -> Callable[[RunState], dict]:
        def run(state: RunState) -> dict:
            started = time.perf_counter()
            meter = WaitMeter()
            token = WAIT_METER.set(meter)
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

    # ---- ノード ----
    def check_feasibility(self, s: dict) -> None:
        merge(s, self.nodes.check_feasibility(s))

    def report_infeasible(self, s: dict) -> None:
        merge(s, self.nodes.report_infeasible(s))

    def identify(self, s: dict) -> None:
        tries = s.get("identify_tries", 0)
        if s.get("target") or tries >= MAX_IDENTIFY:
            return
        clar = s.get("clarifications", [])
        base = request_query(s["request"])
        query = base if tries == 0 or not clar else f"{clar[-1].split('（')[0]} {base}".strip()
        self._decision(s, "search", query, "対象を特定するため、依頼の言葉で検索する" if tries == 0 else "答えを手がかりに、対象を探し直す")
        self._action(s, "search", lambda: self.actions.search(s, query))
        s["identify_tries"] = tries + 1

    def ask_user(self, s: dict) -> None:
        question = build_question(s)
        merge(s, self.nodes.ask_user({**s, "decision": {"action": "ask_user", "question": question}}))

    def decompose(self, s: dict) -> None:
        ev = telemetry.emitter()
        if not s.get("aspects"):
            out = self.nodes._llm("decide", s).chat_json(prompts.CLASSIFY_SYSTEM, prompts.classify_user(s, cov.type_guides()),
                                                       prompts.classify_schema(cov.type_names()))
            subject_type = out.get("subject_type")
            if subject_type not in cov.type_names():
                subject_type = cov.OTHER_TYPE
            aspects, origin = cov.make_aspects(out.get("aspects"), subject_type)
            s.update(subject_type=subject_type, aspects=aspects, aspects_origin=origin)
            ev("aspects", subject_type=subject_type, origin=origin, aspects=[a["name"] for a in aspects])
        s["coverage"] = cov.build_coverage(s["aspects"], s.get("verified", []), s)
        target, label = s.get("target") or {}, _label(s)
        tree = qtree.build(s["request"], label, s["aspects"], s.get("subject_type", cov.OTHER_TYPE))
        kg = kgm.empty()
        kgm.set_focus(kg, label, target.get("id", ""), target.get("description", ""), s.get("subject_type", ""))
        s.update(qtree=tree, kg=kg)
        for q in tree.values():
            ev("question.created", **qtree.created_event(q))

    def plan_actions(self, s: dict) -> None:
        plan = ap.build(s["qtree"], _label(s), has_target=bool(s.get("target")), wants_images=bool(s.get("wants_images")))
        s["plan"] = plan
        telemetry.emitter()("action_plan", **ap.event(plan, setting(s, "max_seconds")))

    def decide(self, s: dict) -> None:
        ev = telemetry.emitter()
        plan = copy.deepcopy(s["plan"])
        s["plan"], s["next_step"] = plan, ""
        stop = ("時間の上限に近づいた" if time_over(s) else "選ぶ回数の上限に達した" if s.get("rounds", 0) >= MAX_ROUNDS else "")
        if stop:
            for st in plan["steps"]:
                if st["status"] == ap.PLANNED:
                    st["status"], st["result"] = ap.SKIPPED, {"why": stop}
                    ev("plan.update", step_id=st["id"], status=ap.SKIPPED, result=st["result"])
            self._decision(s, "respond", "", f"{stop}ため、わかった範囲で報告する")
            return
        step, skipped = ap.select(plan, s["qtree"], s)
        for st, why in skipped:
            ev("plan.update", step_id=st["id"], status=ap.SKIPPED, result={"why": why})
        if step is None:
            why = "必須・標準の観点がすべて目標に届いた" if qtree.goals_met(s["qtree"]) else "行動計画の手順を終えた"
            self._decision(s, "respond", "", f"{why}ので報告する")
            return
        step["status"] = ap.RUNNING
        s["next_step"], s["rounds"] = step["id"], s.get("rounds", 0) + 1
        ev("plan.update", step_id=step["id"], status=ap.RUNNING)
        self._decision(s, ap.V1_NODE[step["kind"]], step["args"].get("query", ""), step["why"], plan_step=step["id"],
                       aspect=step["args"].get("aspect", ""))

    def act(self, s: dict) -> None:
        plan = copy.deepcopy(s["plan"])
        s["plan"] = plan
        step = next(st for st in plan["steps"] if st["id"] == s["next_step"])
        kind, args = step["kind"], step["args"]
        before = len(s.get("verified", []))
        target = s.get("target") or {}
        if kind == "search":
            res = self._action(s, kind, lambda: self.actions.search(s, args["query"], [target["label"]] if target.get("label") else None,
                                                                    aspect=args.get("aspect", "")))
        elif kind == "read":
            res = self._action(s, kind, lambda: self.actions.read_v1(s))
        elif kind == "lookup":
            res = self._action(s, kind, lambda: self.actions.lookup(s))
        elif kind == "conflicts":
            res = self._action(s, kind, lambda: self.actions.conflicts(s))
        else:
            res = self._action(s, kind, lambda: self.actions.images(s))
        rejected = self._check_values(s, before) if kind == "read" else []
        gained = s.get("verified", [])[before:]
        by_q = {}
        for q in qtree.leaves(s["qtree"]):
            n = sum(1 for f in gained if f.get("aspect") == q["predicate"])
            if n:
                by_q[q["id"]] = n
        if kind == "search":
            done = bool(res.pages or res.reading)
        elif kind == "read":
            done = bool(gained)
        elif kind == "lookup":
            done = bool(res.value)
        else:
            done = res.ok
        step["status"] = ap.DONE if done else ap.EMPTY
        step["result"] = {"claims": len(gained), "rejected": len(rejected), "by_question": by_q, "seconds": res.seconds,
                          "failures": res.failures}
        telemetry.emitter()("plan.update", step_id=step["id"], status=step["status"], result=step["result"])

    def _check_values(self, s: dict, before: int) -> list[dict]:
        """読んだ事実のうち、文の数が引用にないものを捨てる（仕様書 3.4.3）。捨てたら網羅表を作り直して知らせる。"""
        verified = s.get("verified", [])
        ignore = [_label(s), s["request"]]
        kept, rejected = list(verified[:before]), []
        for f in verified[before:]:
            missing = missing_values(f.get("text", ""), f.get("quote", ""), ignore)
            (rejected if missing else kept).append({**f, "missing": missing} if missing else f)
        if not rejected:
            return []
        s["verified"] = kept
        s["rejected"] = s.get("rejected", []) + rejected
        s["coverage"] = cov.build_coverage(s["aspects"], kept, s)
        ev = telemetry.emitter()
        ev("value.rejected", facts=[{k: f.get(k) for k in ("text", "quote", "source", "aspect", "missing")} for f in rejected])
        ev("coverage", rows=[{k: r[k] for k in ("aspect", "facts", "status", "best_tier", "independent")} for r in s["coverage"]])
        return rejected

    def review(self, s: dict) -> None:
        ev = telemetry.emitter()
        kg, tree, plan = copy.deepcopy(s["kg"]), copy.deepcopy(s["qtree"]), copy.deepcopy(s["plan"])
        verified = s.get("verified", [])
        for f in verified[s.get("kg_seen", 0):]:
            kgm.add_source(kg, f["source"], s.get("pages", {}).get(f["source"], ""), page_tier(f["source"], s))
            kgm.add_claim(kg, kgm.FOCUS, f.get("aspect") or cov.OTHER_ASPECT, f["text"], f.get("quote", ""), f["source"])
        s["kg_seen"] = len(verified)
        for t in reversed(s.get("trace", [])):
            if t.get("node") == "read_pages":
                for other in t.get("other_entities", []):
                    kgm.add_stub(kg, other, "ページに出てきた同名の別の対象")
                break
        kgm.find_conflicts(kg)
        for qid in qtree.judge(tree, s.get("coverage", [])):
            q = tree[qid]
            ev("question.update", qid=qid, status=q["status"], coverage=q.get("coverage", ""), task_id="")
        if not qtree.goals_met(tree) and pages_to_read(s) and s.get("stale_reads", 0) < 2:
            added = ap.add_read(plan, tree, "答えていない観点があり、読むページが残っている")
            if added:
                ev("plan.update", revision={"added": [added], "skipped": [], "why": added["why"]})
        ev("kg.update", **kgm.update_event(kg, s.get("coverage", [])))
        s.update(kg=kg, qtree=tree, plan=plan)

    def respond(self, s: dict) -> None:
        ev = telemetry.emitter()
        if s.get("qtree"):
            tree = copy.deepcopy(s["qtree"])
            for qid in qtree.judge(tree, s.get("coverage", []), final=True):
                ev("question.update", qid=qid, status=tree[qid]["status"], coverage=tree[qid].get("coverage", ""), task_id="")
            s["qtree"] = tree
        merge(s, self.nodes.respond(s))


def _route_feasibility(state: RunState) -> str:
    return "report_infeasible" if (state.get("feasibility") or {}).get("verdict") == "no" else "identify"


def _route_identify(state: RunState) -> str:
    if not state.get("target") and is_ambiguous(state) and state.get("questions_asked", 0) < MAX_QUESTIONS:
        return "ask_user"
    return "decompose"


def _route_decide(state: RunState) -> str:
    return "act" if state.get("next_step") else "respond"


def build_graph(settings: Settings | None = None, llm: LLM | None = None, checkpointer=None):
    settings = settings or load_settings()
    flow = Flow(Nodes(settings, llm or LLM(settings)))
    g = StateGraph(RunState)
    for name, events in (("check_feasibility", True), ("report_infeasible", True), ("identify", False), ("ask_user", True),
                         ("decompose", False), ("plan_actions", False), ("decide", False), ("act", False),
                         ("review", False), ("respond", True)):
        g.add_node(name, flow.node(name, getattr(flow, name), events))
    g.add_edge(START, "check_feasibility")
    g.add_conditional_edges("check_feasibility", _route_feasibility, ["report_infeasible", "identify"])
    g.add_edge("report_infeasible", END)
    g.add_conditional_edges("identify", _route_identify, ["ask_user", "decompose"])
    g.add_edge("ask_user", "identify")
    g.add_edge("decompose", "plan_actions")
    g.add_edge("plan_actions", "decide")
    g.add_conditional_edges("decide", _route_decide, ["act", "respond"])
    g.add_edge("act", "review")
    g.add_edge("review", "decide")
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
