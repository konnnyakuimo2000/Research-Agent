// V2.0 の流れの図（仕様書 8.2.2・8.2.5）。V1.0 の流れの図（判断を中心に、検索・ページを読む・読んだページ・網羅表が並ぶ）を、
// 対象が 1 つでも複数でも、そのまま使う。複数の対象の依頼では、観点に対象の名前が付いて届く（present.ts）。足すのは次の 3 つだけ:
// - 「ページを読む」に、いま調べているサイトとデータベースを、アイコンと状態付きで出す
// - 「検索」に、見つかったサイトのアイコンを出す
// - 「行動計画」のノード（対象が複数なら、対象ごとの進み具合も。押すとその対象だけの図になる）
import { $, esc, host, icon } from "@ui/core/util.ts";
import type { Curve } from "@ui/core/util.ts";
import { ctx } from "@ui/core/ctx.ts";
import type { FlowEdge, NodeDef } from "@ui/views/flow.ts";
import type { Details } from "@ui/panels/details.ts";
import type { UIEvent } from "@ui/types/api.ts";
import { ResearchFlow } from "../research-v1/flow.ts";
import { doneCount, planDetails, squares, stepRows, taskRows } from "./plan.ts";
import { SINGLE, labelOfTask, progress, steps } from "./store.ts";

const PLAN_EVENTS = ["action_plan", "plan.update", "question.created", "question.update", "question.op", "task.created", "task.start", "task.end"];
const PLAN_W = 400;
interface Reading { host: string; db: string; state: string; llm: boolean }
interface Db { name: string; host: string; state: string; cls: string }
const DB_STATE: Record<string, [string, string]> = { ok: ["", "ok"], empty: ["該当なし", "none"], failed: ["失敗", "none"] };   // 引いたものだけ出す

export class ResearchFlowV2 extends ResearchFlow {
  declare reading: Map<string, Reading>;     // いま読んでいるページ（URL → サイトと状態）
  declare dbs: Db[];                         // 引いている・引いたデータベース（いちばん新しい作業の分）
  private task(): string | undefined { return ctx.scope !== "all" ? ctx.scope : ctx.tasks ? undefined : SINGLE; }
  private many(): boolean { return ctx.tasks && ctx.scope === "all"; }
  reset(): void {
    super.reset(); this.reading = new Map(); this.dbs = [];
    if (ctx.scope !== "all") queueMicrotask(() => this.paintPlan());      // 作業の中を開いたとき: 計画はもう届いている
  }
  def(id: string): NodeDef { return id === "plan" ? { w: PLAN_W, label: "行動計画", cls: "data", col: "plan" } : super.def(id); }
  body(id: string, d?: NodeDef): string {
    if (id === "plan") return `<ul class="taskrows"></ul><div class="qrow"></div><ol class="steps2"></ol>`;
    if (id === "read") return `<ul class="nowlist" aria-label="いま調べているところ"></ul><div class="dbrow"></div>${super.body(id, d)}`;
    if (id === "search") return `<div class="icons"></div>${super.body(id, d)}`;
    return super.body(id, d);
  }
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

  private paintPlan(): void {
    const list = steps(this.task()); if (!list.length) return;
    if (!this.n.plan) {
      this.node("plan");
      if (this.n.feas) this.edge("feas", "plan", "data");
    }
    if (this.n.hub && !this.e["plan>hub"]) this.edge("plan", "hub", "data");
    const el = this.n.plan.el, p = progress(this.task()), many = this.many();
    this.setText("plan", `手順 ${doneCount(list)} / ${list.length}`, "");
    const rows = el.querySelector<HTMLElement>(".taskrows")!;
    const focused = (document.activeElement as HTMLElement | null)?.closest?.<HTMLElement>(".taskrows [data-scope]")?.dataset.scope;
    rows.innerHTML = many ? taskRows() : "";
    if (focused) rows.querySelector<HTMLElement>(`[data-scope="${CSS.escape(focused)}"]`)?.focus();   // 書き直しても選んでいる行を保つ
    el.querySelector(".qrow")!.innerHTML = `${many ? "" : squares(p.list)}<span class="mono">答えた問い ${p.done}/${p.all}</span>`;
    el.querySelector(".steps2")!.innerHTML = stepRows(list);
    this.layout();
  }
  // いま調べているサイトとデータベース
  private paintNow(): void {
    const el = this.n.read?.el; if (!el) return;
    el.querySelector(".nowlist")!.innerHTML = [...this.reading.values()].map((r) =>
      `<li class="${r.llm ? "llm" : ""}">${icon(r.host)}<span class="wt">${esc(r.host)}${r.db ? ` <small>${esc(r.db)}</small>` : ""}</span><small>${esc(r.state)}</small></li>`).join("");
    el.querySelector(".dbrow")!.innerHTML = this.dbs.map((d) =>
      `<span class="dbchip ${d.cls}" title="${esc(`${d.name}: ${d.state}`)}">${d.host ? icon(d.host) : ""}${esc(d.name)} <small>${esc(d.state)}</small></span>`).join("");
    this.layout();
  }
  private icons(hosts: string[]): void {
    const box = this.n.search?.el.querySelector(".icons"); if (!box) return;
    box.innerHTML = [...new Set(hosts)].slice(0, 10).map((h) => `<span title="${esc(h)}">${icon(h)}</span>`).join("");
    this.layout();
  }
  on(e: UIEvent): void {
    if (e.type === "aspects") {                        // V1.0 は観点の一覧を書き直すので、それまでの行（四角と判定）を戻す
      const old = this.covRow;
      this.covRow = {};
      super.on(e);
      for (const [name, row] of Object.entries(old)) if (this.covRow[name]) { this.covRow[name].replaceWith(row); this.covRow[name] = row; }
      this.layout();
    } else super.on(e);
    const who = this.many() && e.task_id ? labelOfTask(e.task_id) : "";
    switch (e.type) {
      case "decision": if (who) this.setText("hub", undefined, `${who} のため`); break;
      case "search.start": this.setText("search", undefined, "SearXNG と Wikidata に問い合わせている"); this.icons([]); break;
      case "search.done": this.icons(e.results.map((r: { host: string }) => r.host)); break;
      case "databases.start":
        this.dbs = e.databases.map((d: { name: string; host: string }) => ({ ...d, state: "問い合わせ中", cls: "busy" }));
        this.setText("read", who ? `${who} のデータベース` : "分野別データベース", this.dbs.length ? "問い合わせている" : "この種類に使えるものがない");
        this.paintNow();
        break;
      case "databases": {
        const known = new Map(this.dbs.map((d) => [d.name, d.host]));
        this.dbs = (e.statuses || []).filter((s: { state: string }) => DB_STATE[s.state]).map((s: { name: string; state: string; records: number }) => ({
          name: s.name, host: known.get(s.name) || "", state: s.state === "ok" ? `${s.records} 件` : DB_STATE[s.state][0], cls: DB_STATE[s.state][1] }));
        this.setText("read", undefined, e.used?.length ? `記録 ${e.records.length} 件` : "この種類に使えるものがない");
        this.paintNow();
        break;
      }
      case "page.start": this.reading.set(e.url, { host: e.host || host(e.url), db: e.db || "", state: "取得中", llm: false }); this.paintNow(); break;
      case "page.fetched": if (!e.ok) { this.reading.delete(e.url); this.paintNow(); } break;
      case "page.llm": { const r = this.reading.get(e.url); if (r) { Object.assign(r, { state: "モデルが読んでいる", llm: true }); this.paintNow(); } break; }
      case "page.done": this.reading.delete(e.url); this.paintNow(); break;
      case "step.end": case "run.end": case "run.error": case "run.cancelled":
        if (this.reading.size && (e.type !== "step.end" || e.node === "read_pages")) { this.reading.clear(); this.paintNow(); }
        break;
      case "question.op": if (e.op === "reset") this.n.plan?.el.querySelectorAll(".steps2, .taskrows").forEach((x) => { x.innerHTML = ""; }); break;
    }
    if (PLAN_EVENTS.includes(e.type) || (e.type === "step.start" && e.node === "decide" && !this.e["plan>hub"])) this.paintPlan();
    if (e.type === "plan.update" && e.status === "実行中") this.flow("plan", "hub", 1);
  }
}
