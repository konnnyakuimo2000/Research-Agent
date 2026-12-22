// 問いの木（「問い」のボタン。仕様書 8.2.3 の 8）: ノード = 問い、子 = 分けた問い。葉には、分かったこと（いちばん確かな答えと根拠の数）を出す。
// 待っている問いは点線、外した問い（条件に合わない候補・対象を決め直す前の問い）は薄く残す。押すと、答えと引用がすべて出る
import { esc } from "../../core/util.ts";
import { ctx } from "../../core/ctx.ts";
import { FlowBase } from "../../views/flow.ts";
import type { NodeDef } from "../../views/flow.ts";
import type { Details } from "../../panels/details.ts";
import type { Box } from "../../core/util.ts";
import type { UIEvent } from "../../types/api.ts";
import { KIND, answerHtml, what } from "./plan.ts";
import { V, level, open, stateOf, steps } from "./store.ts";
import type { Question } from "./store.ts";

const X = [0, 270, 560], GAP = 12;
const STATE: Record<string, string> = { 未着手: "", 待ち: "wait", 調べ中: "running", 回答済み: "done", 答えられない: "failed", 飛ばした: "" };

/** 葉の一行: いちばん確かな答え（サーバーが信頼度と根拠の数で並べる基準と同じ） */
export function best(q: Question) {
  const rank = (a: Question["answers"][number]) => Math.min(9, ...a.evidence.map((x) => x.tier || 9));
  return [...q.answers].sort((a, b) => rank(a) - rank(b) || b.evidence.length - a.evidence.length)[0];
}

export class QuestionTree extends FlowBase {
  declare aim: string | null;
  host(): [string, string, string] { return ["extra", "qtree", "qedges"]; }
  reset(): void { super.reset(); this.aim = null; }
  private depth(q: Question): number { let d = 0, p = q.parent; while (p && V.q[p]) { d++; p = V.q[p].parent; } return d; }
  def(id: string): NodeDef {
    const q = V.q[id];
    return { w: id === "q0" ? 220 : q.combine === "leaf" ? 320 : 240, label: id === "q0" ? "依頼" : q.combine === "leaf" ? (q.origin === "見直し" ? `＋ ${q.weight}` : q.weight) : "作業", cls: id === "q0" ? "start" : `qnode ${q.combine}` };
  }
  body(): string { return `<div class="best"></div>`; }
  labelled(): boolean { return false; }
  layout(): void {
    if (this.el.hidden) return;
    const h = (id: string) => this.n[id].el.offsetHeight || 60;
    const kids = (id: string) => Object.values(V.q).filter((q) => q.parent === id && this.n[q.id]).map((q) => q.id);
    let y = 0;
    const place = (id: string, d: number): void => {
      const below = kids(id), top = y;
      below.forEach((k) => place(k, d + 1));
      const first = below[0], last = below[below.length - 1];
      const mid = first ? (this.n[first].tgt.y + this.n[last].tgt.y + h(last)) / 2 : 0;
      this.n[id].tgt = { x: X[Math.min(d, X.length - 1)], y: first ? Math.max(top, mid - h(id) / 2) : y };
      y = Math.max(y, this.n[id].tgt.y + h(id) + GAP);
    };
    if (this.n.q0) place("q0", 0);
    if (ctx.instant) Object.values(this.n).forEach((n) => { n.cur = { ...n.tgt }; });
  }
  private paint(q: Question): void {
    if (!this.n[q.id]) {
      this.node(q.id);
      if (q.parent && this.n[q.parent]) this.edge(q.parent, q.id);
    }
    const el = this.n[q.id].el, leaf = q.combine === "leaf", a = leaf ? best(q) : undefined;
    this.setText(q.id, q.text, q.gone || (q.status === "待ち" ? "前の段の答えを待っている" : `${stateOf(q)}${leaf && q.coverage ? ` · ${q.coverage}` : ""}`));
    el.classList.remove("running", "done", "failed", "wait", "gone", "ok", "weak");
    if (!q.gone && STATE[stateOf(q)]) el.classList.add(STATE[stateOf(q)]);
    if (leaf && level(q)) el.classList.add(level(q));
    if (q.gone) el.classList.add("gone");
    // 一覧の問いは見つかった対象の数、ほかは一番確かな答えと根拠の数
    el.querySelector(".best")!.innerHTML = !a ? "" : q.kind === "list" ? `<b>${q.answers.length} 件</b> ${q.answers.slice(0, 4).map((x) => esc(x.value)).join("・")}${q.answers.length > 4 ? "…" : ""}`
      : `<b>${esc(a.value)}</b> <small>根拠 ${a.evidence.length}${a.conflicts?.length ? " · 食い違いあり" : ""}</small>`;
  }
  details(id: string): Details {
    const q = V.q[id], own = steps().filter((s) => s.questions.length === 1 && s.questions[0] === id);
    if (id === "q0") return { title: "依頼", kv: [["依頼文", esc(V.request)], ["状態", esc(stateOf(q))], ["渡した資料", esc(V.files.join("、"))]] };
    const bound = Object.entries(q.bindings).map(([k, v]) => `${esc(k)} = ${esc(v)}`).join("、");
    return { title: q.text, kv: [["状態", esc(stateOf(q))], ["外した理由", esc(q.gone)], ["重み", esc(q.weight)], ["目標", esc(q.goal)], ["網羅表の判定", esc(q.coverage)],
        ["決まった名前", bound], ["置いた時", q.origin === "見直し" ? "調べている途中で足した" : ""], ["この問いを置いた理由", esc(q.why)]],
      note: (q.answers.length ? q.answers.map(answerHtml).join("") : q.combine === "leaf" ? "<p>まだ答えが見つかっていません。</p>" : "")
        + (own.length ? `<div class="k">この問いのための手順</div><ul>${own.map((s) => `<li>${esc(KIND[s.kind] || s.kind)} ${esc(what(s))} <small>${esc(s.status)}${s.result.why ? `（${esc(s.result.why)}）` : ""}</small></li>`).join("")}</ul>` : "")
        + (ctx.tasks && q.task ? `<button type="button" class="linkbtn" data-scope="${esc(q.task)}">この作業の中を見る</button>` : "") };
  }
  // 図が窓に収まらないときに見せるところ: いま調べている（答えが変わった）問い
  aimBox(): Box | null { return this.aim && this.n[this.aim] ? { ...this.n[this.aim].tgt, w: this.n[this.aim].el.offsetWidth, h: this.n[this.aim].el.offsetHeight } : null; }
  on(e: UIEvent): void {
    if (e.type === "question.op" && e.op === "reset") { this.reset(); return; }
    if (e.type === "question.created" || e.type === "question.update") { const q = V.q[e.qid]; if (q) { this.paint(q); this.aim = q.id; } }
    else if (e.type === "question.op") (e.qids || []).forEach((id: string) => { if (V.q[id]) this.paint(V.q[id]); });
    else if (e.type === "plan.update" && e.step_id) {                  // 手順が狙っている問いを光らせる
      const s = V.steps[e.step_id];
      (s?.questions || []).forEach((id) => { const q = V.q[id], n = this.n[id]; if (q && n && open(q) && !q.gone) n.el.classList.toggle("running", e.status === "実行中" && s.questions.length === 1); });
      return;
    } else return;
    this.layout();
  }
}
