// V2.0 の流れの図 2 つ（仕様書 8.2.2・8.2.5）。
// - TaskOverviewFlow: 作業に分かれた依頼の全体。依頼 → 判定 → 行動計画 → 作業（待っている作業は右の列）→ まとめ → 終わり
// - ResearchFlowV2: 1 つの作業の中（作業に分かれない依頼では、依頼の全体）。V1.0 の流れの図に「行動計画」のノードを足す。
//   V1.0 の部品のファイルは変えず、継いで足すだけにする
import { $, esc } from "../../core/util.ts";
import type { Curve } from "../../core/util.ts";
import { ctx } from "../../core/ctx.ts";
import { TaskGraphFlow, taskNode } from "../../views/flow.ts";
import type { FlowEdge, NodeDef } from "../../views/flow.ts";
import type { Details } from "../../panels/details.ts";
import type { UIEvent } from "../../types/api.ts";
import { ResearchFlow } from "../research-v1/flow.ts";
import { answerHtml, doneCount, planDetails, squares, stepRows } from "./plan.ts";
import { SINGLE, V, leaves, progress, stateOf, steps } from "./store.ts";
import type { Task } from "./store.ts";

const VERDICT: Record<string, string> = { yes: "調べられる", partial: "一部は調べられない", no: "調べられない", unsure: "調べてみる" };
const SHAPE: Record<string, string> = { list: "対象ごとに調べる", compare: "対象を比べる", chain: "段をたどる", enumerate: "条件に合う対象を探す" };
const minutes = (s: number): string => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const PLAN_EVENTS = ["action_plan", "plan.update", "question.created", "question.update", "question.op"];

export class TaskOverviewFlow extends TaskGraphFlow {
  before(): string[] { return ["start", "feas", "plan"]; }
  after(): string[] { return ["respond", "end"]; }
  def(id: string): NodeDef {
    if (id === "feas") return { w: 190, label: "判定と依頼の型" };
    if (id === "plan") return { w: 220, label: "行動計画" };
    if (id === "respond") return { w: 190, label: "まとめ" };
    return super.def(id);
  }
  body(id: string, d?: NodeDef): string { return id.startsWith("task:") ? `<div class="qrow"></div><div class="tbar"><i></i></div>` : super.body(id, d); }
  details(id: string): Details {
    if (id === "plan") return planDetails();
    if (id === "feas") return { title: "判定と依頼の型", kv: [["判定", esc(VERDICT[V.feasibility] || "")], ["理由", esc(V.reason)], ["依頼の型", esc(SHAPE[V.shape] || "1 つの対象")]] };
    const t = V.tasks[id.replace(/^task:/, "")];
    if (!t) return super.details(id);
    const list = leaves(t.id), own = steps(t.id);
    return { title: t.title, kv: [["状態", esc(t.end || t.line)], ["理由", esc(t.why)], ["時間", t.seconds ? `${minutes(t.seconds)}${V.budgets[t.id] ? ` / ${minutes(V.budgets[t.id])}` : ""}` : ""],
        ["確かめた事実", t.claims ? `${t.claims} 件（出典 ${t.sources}）` : ""], ["手順", `${doneCount(own)} / ${own.length} 件`]],
      note: `<button type="button" class="linkbtn" data-scope="${esc(t.id)}">この作業の中を見る</button>`
        + list.map((q) => `<div class="qans"><div class="k">${esc(q.predicate)} · ${esc(stateOf(q))}${q.coverage ? `（${esc(q.coverage)}）` : ""}</div>${q.answers.map(answerHtml).join("")}</div>`).join("") };
  }
  private paint(t: Task): void {
    const id = taskNode(t.id), n = this.n[id]; if (!n) return;
    const p = progress(t.id);
    this.setState(id, t.state); this.setText(id, t.title, t.state === "done" && t.end ? t.end : t.line);
    n.el.classList.toggle("out", !!t.why);
    n.el.querySelector(".qrow")!.innerHTML = p.all ? `${squares(p.list)}<span class="mono">${p.done}/${p.all}</span>` : "";
    // 配った時間に対する、使った時間
    const used = t.state === "running" ? V.t - (V.started[t.id] ?? V.t) : t.seconds, limit = V.budgets[t.id] || 0;
    n.el.querySelector<HTMLElement>(".tbar i")!.style.width = limit ? `${Math.min(100, (used / limit) * 100).toFixed(0)}%` : "0";
  }
  on(e: UIEvent): void {
    switch (e.type) {
      case "feasibility": this.edge("start", "feas"); this.setState("feas", "done"); this.setText("feas", VERDICT[e.verdict] || e.verdict, e.reason); this.layout(); break;
      case "plan": if (this.n.feas) this.setText("feas", SHAPE[e.shape] || "", VERDICT[V.feasibility] || ""); break;
      case "task.created": if (!this.n.plan && this.n.feas) { this.edge("feas", "plan"); this.setText("plan", "問いを分けている", ""); } break;
      case "step.start":
        if (e.node === "respond") {
          const used = new Set(Object.values(this.tasks).flatMap((t) => t.after));
          this.node("respond"); this.setState("respond", "running"); this.setText("respond", "報告を書いている", "");
          Object.values(this.tasks).filter((t) => !used.has(t.id) && !V.tasks[t.id]?.why).forEach((t) => this.flow(taskNode(t.id), "respond", V.tasks[t.id]?.claims || 0));
          this.layout();
          return;
        }
        break;
      case "report": this.setState("respond", "done"); this.setText("respond", `出典 ${(e.sources || []).length} 件`, ""); break;
      case "question.op": if (e.op === "reset") { this.reset(); this.on({ type: "run.start", request: V.request }); this.on({ type: "feasibility", verdict: V.feasibility, reason: V.reason }); return; } break;
    }
    super.on(e);
    if (e.type.startsWith("run.") && e.type !== "run.start" && this.n.end) {          // 終わりへの線は、まとめから引く
      Object.keys(this.e).filter((k) => k.endsWith(">end") && k !== "respond>end").forEach((k) => this.removeEdge(k));
      if (this.n.respond) this.edge("respond", "end");
      this.layout();
    }
    if (this.n.plan && PLAN_EVENTS.includes(e.type)) {
      const list = steps();
      this.setText("plan", list.length ? `手順 ${doneCount(list)} / ${list.length}` : "問いを分けている", `問い ${leaves().length}${V.revisions ? ` · 見直し ${V.revisions} 回` : ""}`);
      this.setState("plan", list.length && doneCount(list) === list.length ? "done" : "running");
    }
    Object.values(V.tasks).forEach((t) => this.paint(t));
  }
}

const PLAN_W = 400;
export class ResearchFlowV2 extends ResearchFlow {
  private task(): string { return ctx.scope === "all" ? SINGLE : ctx.scope; }
  def(id: string): NodeDef { return id === "plan" ? { w: PLAN_W, label: "行動計画", cls: "data", col: "plan" } : super.def(id); }
  body(id: string, d?: NodeDef): string { return id === "plan" ? `<div class="qrow"></div><ol class="steps2"></ol>` : super.body(id, d); }
  // 行動計画は、判定と判断の下に置く
  layout(): void {
    super.layout();
    if ($("graph").hidden) return;
    // 作業の中の図には「報告」がない（報告は全体で 1 つ）ので、終わりは作業の列のいちばん下に置く
    if (this.n.end && !this.n.respond && !this.n.infeasible) {
      const stages = this.stageOrder.filter((s) => this.n[s]).map((s) => this.n[s].tgt.y + this.n[s].el.offsetHeight);
      this.n.end.tgt = { x: 740, y: Math.max(0, ...stages) + 30 };
      if (ctx.instant) this.n.end.cur = { ...this.n.end.tgt };
    }
    const p = this.n.plan; if (!p) return;
    const under = ["feas", "hub"].filter((x) => this.n[x]).map((x) => this.n[x].tgt.y + this.n[x].el.offsetHeight);
    p.tgt = { x: 210, y: Math.max(60, ...under) + 46 };
    if (ctx.instant) p.cur = { ...p.tgt };
  }
  geometry(e: FlowEdge): Curve {
    if (e.a !== "plan" && e.b !== "plan") return super.geometry(e);
    // 判定 → 計画 → 判断: 上下につなぐ
    const a = this.boxOf(e.a), b = this.boxOf(e.b), down = e.b === "plan";
    const x = (down ? a : b).x + (down ? a : b).w / 2;
    const p0 = { x, y: down ? a.y + a.h : a.y }, p3 = { x, y: down ? b.y : b.y + b.h }, my = (p0.y + p3.y) / 2;
    return [p0, { x, y: my }, { x, y: my }, p3];
  }
  details(id: string): Details { return id === "plan" ? planDetails(this.task()) : super.details(id); }
  private paint(): void {
    const list = steps(this.task()); if (!list.length) return;
    if (!this.n.plan) {
      this.node("plan");
      if (this.n.feas) this.edge("feas", "plan", "data");
    }
    if (this.n.hub && !this.e["plan>hub"]) this.edge("plan", "hub", "data");
    const el = this.n.plan.el, p = progress(this.task());
    this.setText("plan", `手順 ${doneCount(list)} / ${list.length}`, "");
    el.querySelector(".qrow")!.innerHTML = `${squares(p.list)}<span class="mono">答えた問い ${p.done}/${p.all}</span>`;
    el.querySelector(".steps2")!.innerHTML = stepRows(list);
    this.layout();
  }
  reset(): void { super.reset(); if (ctx.scope !== "all") queueMicrotask(() => this.paint()); }   // 作業の中を開いたとき: 計画はもう届いている
  on(e: UIEvent): void {
    super.on(e);
    if (e.type === "question.op" && e.op === "reset" && this.n.plan) { this.n.plan.el.querySelector(".steps2")!.innerHTML = ""; return; }
    if (PLAN_EVENTS.includes(e.type) || (e.type === "step.start" && e.node === "decide" && !this.e["plan>hub"])) this.paint();
    if (e.type === "plan.update" && e.status === "実行中") this.flow("plan", "hub", 1);
  }
}
