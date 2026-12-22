// 流れの図（1 段）。ノードと線は、イベントが起きたときに初めて生まれる（線が伸びてから、ノードが実るように膨らむ）。
// 線のエフェクト: 制御の流れ（作業から作業へ）は尾を引く点、情報の流れは線を流れる粒。
//
// FlowBase は、ノード・線・点・粒の描き方の土台。並べ方（layout）と線の形（geometry）とイベントの読み方（on）を
// 差し替えて使う:
// - GraphFlow（この下）: エージェントの名乗りの graph を、左から右への層に並べる一般的な並べ方。
//   ノードの種類は step・data・terminal だけを知っている。エージェントがノードを足しても、画面を直さずに出る
// - 拡張の並べ方（例: extensions/research-v1/flow.js の、判断を中心に作業が並ぶ図）
import { t as tr } from "../i18n/index.ts";
import { $, esc, clamp, bezierTo, bezierPoint, easeOut, easeInOut, grownScale, fmtPt, STEM, RIPEN, ARRIVE } from "../core/util.ts";
import type { Box, Curve, Point } from "../core/util.ts";
import { ctx, labelOf, manifest } from "../core/ctx.ts";
import { nodeKind, registerNodeKind } from "../core/events.ts";
import { showDetails } from "../panels/details.ts";
import type { Details } from "../panels/details.ts";
import type { GraphNode, UIEvent } from "../types/api.ts";

/** ノードの見た目（並べ方の def() が決める） */
export interface NodeDef { w: number; label: string; cls?: string; kind?: string; [key: string]: any }
export interface FlowNode extends NodeDef {
  id: string;
  el: HTMLElement;
  hist: string[];        // 最近の出来事（新しいものが先）
  cur: Point;
  tgt: Point;
  born: number;
  delay?: number;        // 線が届くまで現れるのを待つ秒数
}
export interface FlowEdge {
  a: string; b: string; kind: string;
  path: SVGPathElement; label: SVGTextElement | null;
  count: number;         // 通った回数
  over: number;          // うち、プログラムが行動を変えた回数
  born: number;
  pts?: Curve;           // 今のフレームの線の形
}
interface Token { e: FlowEdge; t0: number }
interface Particle { e: FlowEdge; t0: number; dur: number; done: boolean; onArrive: ((i: number) => void) | null; i: number }

const SVGNS = "http://www.w3.org/2000/svg";

// フィールドは declare（初期化の式を持たない）。reset() が土台のコンストラクターの中で値を入れ、
// 拡張の並べ方も reset() を足すので、フィールドの初期化で上書きしないようにする
export class FlowBase {
  declare name: string;
  declare el: HTMLElement;
  declare svg: SVGSVGElement;
  declare margin: number;
  declare fx: SVGGElement;
  declare n: Record<string, FlowNode>;
  declare e: Record<string, FlowEdge>;
  declare tokens: Token[];
  declare particles: Particle[];
  declare ghosts?: unknown[];
  declare cur: string | null;
  declare lastFrom: string | null;
  declare visits: Record<string, number>;
  declare seconds: Record<string, number>;
  constructor(..._args: unknown[]) {
    const [view, el, svg] = this.host();
    this.name = view; this.el = $(el); this.svg = $(svg) as unknown as SVGSVGElement; this.margin = 56; this.reset();
  }
  // この図を見せる表示（ctx.view）と、描く場所（ノードを置く要素・線を描く SVG の id）。
  // コンストラクターの中で呼ぶので、継いだクラスはメソッドで返す（フィールドはまだ入っていない）
  host(): [string, string, string] { return ["flow", "graph", "gedges"]; }
  reset(): void {
    this.el.querySelectorAll(".fnode").forEach((e) => e.remove());
    this.svg.innerHTML = "";
    this.fx = document.createElementNS(SVGNS, "g"); this.svg.appendChild(this.fx);   // 点と粒（毎フレーム描き直す）
    this.n = {}; this.e = {}; this.tokens = []; this.particles = []; this.cur = null; this.lastFrom = null;
    this.visits = {}; this.seconds = {};
  }
  // ---- 差し替えるところ ----
  def(id: string): NodeDef { return { w: 220, label: id, cls: "" }; }     // ノードの幅・名前・class
  body(_id: string, _d?: NodeDef): string { return `<ul class="hist"></ul>`; }          // ノードの中身（題・一行の下）
  layout(): void {}
  geometry(e: FlowEdge): Curve {
    const a = this.boxOf(e.a), b = this.boxOf(e.b);
    const anchor = (n: Box) => n.y + Math.min(24, n.h / 2);
    const p0 = { x: a.x + a.w, y: anchor(a) }, p3 = { x: b.x, y: anchor(b) };
    const mx = (p0.x + p3.x) / 2;
    return [p0, { x: mx, y: p0.y }, { x: mx, y: p3.y }, p3];
  }
  labelled(_a: string, _b: string, kind: string): boolean { return kind !== "back" && kind !== "data"; }   // 通った回数を書く線か
  isHot(e: FlowEdge): boolean {
    const target = this.n[e.b];
    return this.cur === e.b && this.lastFrom === e.a && ["running", "llm", "waiting"].some((c) => target.el.classList.contains(c));
  }
  beforeDraw(): void {}
  extraFx(_t: number): string { return ""; }
  on(_e: UIEvent): void {}
  // ---- 土台 ----
  boxOf(id: string): Box { const n = this.n[id]; return { x: n.cur.x, y: n.cur.y, w: n.el.offsetWidth, h: n.el.offsetHeight }; }
  // ノードを（なければ）作る。生まれたノードは、その場所で実るように膨らむ
  node(id: string): FlowNode {
    if (this.n[id]) return this.n[id];
    const d = this.def(id);
    const el = document.createElement("div");
    el.className = `fnode ${d.cls || ""}`; el.style.setProperty("--w", d.w + "px");
    el.innerHTML = `<div class="k"><span>${esc(d.label)}</span><span class="row"><span class="cnt"></span><span class="st"></span></span></div>
      <div class="t"></div><div class="s"></div>${this.body(id, d)}`;
    el.tabIndex = 0; el.setAttribute("role", "button");
    el.addEventListener("click", (ev) => { if (!(ev.target as Element).closest(".pchip")) this.select(id); });
    el.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); this.select(id); } });
    this.el.appendChild(el);
    const n: FlowNode = this.n[id] = { id, el, ...d, hist: [], cur: { x: 0, y: 0 }, tgt: { x: 0, y: 0 }, born: ctx.instant ? -1e9 : performance.now() };
    this.visits[id] = 0; this.seconds[id] = 0;
    this.layout();
    n.cur = { ...n.tgt };
    if (!ctx.instant) { el.style.opacity = "0"; el.style.transform = `translate(${n.cur.x}px, ${n.cur.y}px) scale(0.55)`; }
    if (ctx.view === this.name) $("flowEmpty").hidden = true;
    return n;
  }
  // 線を（なければ）作る。生まれた線は、元のノードから伸びていく
  edge(a: string, b: string, kind = ""): FlowEdge {
    const key = `${a}>${b}`;
    if (this.e[key]) return this.e[key];
    this.node(a); this.node(b);
    const path = document.createElementNS(SVGNS, "path") as SVGPathElement;
    this.svg.insertBefore(path, this.fx);
    let label: SVGTextElement | null = null;
    if (this.labelled(a, b, kind)) {
      label = document.createElementNS(SVGNS, "text") as SVGTextElement; label.setAttribute("class", "glabel"); label.setAttribute("text-anchor", "middle");
      this.svg.insertBefore(label, this.fx);
    }
    const target = this.n[b];
    if (performance.now() - target.born < 150) target.delay = ARRIVE;   // 線が届いてから現れる
    return (this.e[key] = { a, b, kind, path, label, count: 0, over: 0, born: ctx.instant ? -1e9 : performance.now() });
  }
  removeEdge(key: string): void { const e = this.e[key]; if (!e) return; e.path.remove(); e.label?.remove(); delete this.e[key]; }
  setText(id: string, t?: string, s?: string): void { const n = this.n[id]; if (!n) return; if (t !== undefined) n.el.querySelector(".t")!.textContent = t; if (s !== undefined) n.el.querySelector(".s")!.textContent = s; }
  setState(id: string, st: string): void {
    const n = this.n[id]; if (!n) return;
    n.el.classList.remove("running", "llm", "waiting", "done", "failed");
    n.el.classList.add(st);
  }
  push(id: string, line: string): void {   // ノードの中の最近の出来事（新しいものを上に、3 つまで）。すべては詳細に残す
    const n = this.n[id]; if (!n) return;
    n.hist.unshift(line);
    const ul = n.el.querySelector(".hist"); if (ul) ul.innerHTML = n.hist.slice(0, 3).map((x) => `<li>${esc(x)}</li>`).join("");
    this.layout();
  }
  count(id: string): void {
    const n = this.n[id]; if (!n) return;
    n.el.querySelector(".cnt")!.textContent = `×${this.visits[id]}${this.seconds[id] ? ` · ${tr("flow.total", { s: Math.round(this.seconds[id]) })}` : ""}`;
  }
  // 作業が移る: 線を（なければ）作り、尾を引く点を流して回数を数える
  go(to: string, { back = false, state = "running" }: { back?: boolean; state?: string } = {}): void {
    const from = this.cur;
    this.node(to);
    if (from && from !== to) {
      const e = this.edge(from, to, back ? "back" : "");
      e.count++;
      this.tokens.push({ e, t0: performance.now() + (e.born > performance.now() - 300 ? STEM * 1000 : 0) });
      if (!["failed", "waiting"].some((c) => this.n[from].el.classList.contains(c))) this.setState(from, "done");
    }
    this.lastFrom = from; this.cur = to;
    this.visits[to]++; this.count(to);
    this.setState(to, state);
  }
  // 情報の流れ: 線の上に粒を n 個、少しずつずらして流す。届いたら onArrive を呼ぶ
  flow(a: string, b: string, n = 1, onArrive: ((i: number) => void) | null = null, kind = "data"): void {
    if (!this.n[a] || !this.n[b]) return;
    const e = this.edge(a, b, kind);
    const start = performance.now() + Math.max(0, e.born + STEM * 1000 - performance.now());
    for (let i = 0; i < Math.min(n, 12); i++) {
      if (ctx.instant) { onArrive?.(i); continue; }
      this.particles.push({ e, t0: start + i * 140, dur: 900, done: false, onArrive: i < n ? onArrive : null, i });
    }
    if (n > 12 && onArrive) for (let i = 12; i < n; i++) setTimeout(() => onArrive!(i), ctx.instant ? 0 : 900 + 12 * 140);
  }
  snap(): void { this.layout(); Object.values(this.n).forEach((n) => { n.cur = { ...n.tgt }; }); }
  isEmpty(): boolean { return Object.keys(this.n).length === 0; }
  // 点・粒などの動きが残っているか（残っている間は描き続ける）
  busy(): boolean { return this.tokens.length > 0 || this.particles.length > 0 || (this.ghosts?.length || 0) > 0; }
  bounds(): { x0: number; y0: number; x1: number; y1: number } {
    const ns = Object.values(this.n);
    if (!ns.length) return { x0: 0, y0: 0, x1: 400, y1: 300 };
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of ns) { x0 = Math.min(x0, n.tgt.x); y0 = Math.min(y0, n.tgt.y); x1 = Math.max(x1, n.tgt.x + n.el.offsetWidth); y1 = Math.max(y1, n.tgt.y + n.el.offsetHeight); }
    return { x0, y0, x1, y1 };
  }
  select(id: string): void {
    document.querySelectorAll(".fnode.sel").forEach((x) => x.classList.remove("sel")); this.n[id].el.classList.add("sel");
    showDetails(this.details(id));
  }
  details(id: string): Details {
    const n = this.n[id];
    return { title: n.label, kv: [[tr("flow.visits"), this.visits[id] ? tr("model.calls", { n: this.visits[id] }) : ""], [tr("flow.stepTotal"), this.seconds[id] ? tr("time.sec", { s: Math.round(this.seconds[id]) }) : ""]],
             list: n.hist.map((x) => esc(x)) };
  }
  // 毎フレーム: ノードを目標の位置へ近づけて膨らませ、線を伸ばし、点と粒を流す
  draw(dt: number): void {
    const t = performance.now();
    const k = ctx.instant ? 1 : 1 - Math.pow(0.0008, dt);
    for (const n of Object.values(this.n)) {
      n.cur.x += (n.tgt.x - n.cur.x) * k; n.cur.y += (n.tgt.y - n.cur.y) * k;
      const age = (t - n.born) / 1000, g = clamp((age - (n.delay || 0)) / RIPEN);
      n.el.style.transform = `translate(${n.cur.x.toFixed(1)}px, ${n.cur.y.toFixed(1)}px) scale(${grownScale(g).toFixed(3)})`;
      n.el.style.opacity = easeOut(g).toFixed(3);
    }
    this.beforeDraw();
    const pens: Point[] = [];
    for (const e of Object.values(this.e)) {
      const full = e.pts = this.geometry(e);
      const grow = clamp((t - e.born) / 1000 / STEM);
      const [p0, p1, p2, p3] = grow >= 1 ? full : bezierTo(...full, easeInOut(grow));
      e.path.setAttribute("d", `M${fmtPt(p0)} C${fmtPt(p1)} ${fmtPt(p2)} ${fmtPt(p3)}`);
      if (grow < 1) pens.push(p3);   // 描いている途中の線の先に、鉛筆の先を出す
      const busyData = e.kind === "data" && this.particles.some((q) => q.e === e);
      e.path.setAttribute("class", `gedge ${e.kind} ${e.count || busyData ? "used" : ""} ${this.isHot(e) ? "hot" : ""} ${grow < 1 ? "growing" : ""}`);
      e.path.style.strokeWidth = e.count && e.kind !== "data" ? String(Math.min(4, 1.4 + e.count * 0.4)) : "";
      if (e.label) {
        const lp = bezierPoint(...full, 0.8);
        e.label.setAttribute("x", String(lp.x)); e.label.setAttribute("y", String(lp.y - 7));
        e.label.textContent = e.count ? `×${e.count}${e.over ? ` · ${tr("flow.changed", { n: e.over })}` : ""}` : "";
        e.label.setAttribute("class", `glabel ${e.over ? "over" : ""}`);
      }
    }
    let fx = pens.map((p) => `<circle class="pen" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="2.6"/>`).join("");
    // 制御の流れ: 尾を引く点（0.75 秒で線をたどる）
    this.tokens = this.tokens.filter((tk) => {
      const u = (t - tk.t0) / 750; if (u >= 1) return false; if (u < 0 || !tk.e.pts) return true;
      for (let j = 4; j >= 0; j--) {
        const p = bezierPoint(...tk.e.pts, easeOut(clamp(u - j * 0.035)));
        fx += `<circle class="token" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${(5 - j * 0.8).toFixed(1)}" opacity="${(1 - j * 0.18).toFixed(2)}"/>`;
      }
      return true;
    });
    // 情報の流れ: 線を流れる粒。届いたら知らせる
    this.particles = this.particles.filter((q) => {
      const u = (t - q.t0) / q.dur; if (u < 0 || !q.e.pts) return true;
      if (u >= 1) { if (!q.done) { q.done = true; q.onArrive?.(q.i); } return false; }
      const p = bezierPoint(...q.e.pts, u * u * (3 - 2 * u));
      fx += `<circle class="particle" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3"/>`;
      return true;
    });
    this.fx.innerHTML = fx + this.extraFx(t);
  }
}

// ---- ノードの種類（共通の画面が知っているのは step・data・terminal だけ。知らない種類は step として描く） ----
registerNodeKind("step", { cls: "", w: 220 });
registerNodeKind("data", { cls: "data", w: 240 });
registerNodeKind("terminal", { cls: "terminal", w: 180 });

const COL_W = 290, ROW_GAP = 30;

/** 列ごとに縦に並べる（どの列も縦の真ん中をそろえる）。cols は列の番号 → ノードの id（上から） */
export function stackColumns(flow: FlowBase, cols: Map<number, string[]>, x: (col: number) => number, gap = ROW_GAP): void {
  const h = (id: string) => flow.n[id].el.offsetHeight || 60;
  const height = (ids: string[]) => ids.reduce((s, id) => s + h(id) + gap, -gap);
  const tallest = Math.max(0, ...[...cols.values()].map(height));
  for (const [c, ids] of cols) {
    let y = (tallest - height(ids)) / 2;
    for (const id of ids) { flow.n[id].tgt = { x: x(c), y }; y += h(id) + gap; }
  }
  if (ctx.instant) Object.values(flow.n).forEach((n) => { n.cur = { ...n.tgt }; });
}

// 名乗りの graph から作る一般的な流れの図。層（左から右）は、始まりのノードからの近さで決める
export class GraphFlow extends FlowBase {
  declare agentId: string;
  declare nodes: Record<string, GraphNode & { i: number }>;
  declare edges: [string, string][];
  declare startId: string | null;
  declare endId: string | null;
  declare layer: Record<string, number>;
  constructor(agentId: string = ctx.runAgent) {
    super();
    const g = manifest(agentId).graph || { nodes: [], edges: [] };
    this.agentId = agentId;
    this.nodes = Object.fromEntries((g.nodes || []).map((n, i) => [n.id, { ...n, i }]));
    this.edges = (g.edges || []).filter((e) => this.nodes[e[0]] && this.nodes[e[1]]);
    const into = new Set(this.edges.map((e) => e[1])), out = new Set(this.edges.map((e) => e[0]));
    const terminals = Object.values(this.nodes).filter((n) => n.kind === "terminal");
    this.startId = terminals.find((n) => !into.has(n.id))?.id || null;
    this.endId = terminals.find((n) => !out.has(n.id) && n.id !== this.startId)?.id || null;
    // 層: 始まり（なければ、入ってくる線のないノード）からの最短の段数
    this.layer = {};
    const roots = this.startId ? [this.startId] : Object.keys(this.nodes).filter((id) => !into.has(id));
    const queue: [string, number][] = roots.map((id) => [id, 0]);
    while (queue.length) {
      const [id, d] = queue.shift()!;
      if (id in this.layer) continue;
      this.layer[id] = d;
      this.edges.filter((e) => e[0] === id).forEach((e) => queue.push([e[1], d + 1]));
    }
  }
  layerOf(id: string): number {
    if (id in this.layer) return this.layer[id];
    // 名乗りにないノード（新しい版のエージェントなど）: 直前のノードの次の層に置く
    this.layer[id] = this.cur ? this.layerOf(this.cur) + 1 : 1;
    return this.layer[id];
  }
  def(id: string): NodeDef {
    const m = this.nodes[id] || { id, label: labelOf(id, this.agentId), kind: "step" };
    const k = nodeKind(m.kind || "step");
    return { w: k.w, label: m.label || id, cls: `${k.cls}${id === this.startId ? " start" : ""}`, kind: m.kind };
  }
  layout() {
    if (this.el.hidden) return;   // 非表示の間は高さが測れない。表示を切り替えたときに並べ直す
    const cols: Record<string, string[]> = {};
    for (const id of Object.keys(this.n)) (cols[this.layerOf(id)] ||= []).push(id);
    const order = (id: string) => this.nodes[id]?.i ?? 1e6 + Object.keys(this.n).indexOf(id);
    for (const ids of Object.values(cols)) ids.sort((a, b) => order(a) - order(b));
    stackColumns(this, new Map(Object.entries(cols).map(([c, ids]) => [+c, ids])), (c) => c * COL_W);
  }
  // 同じ層のノードどうしは縦にまっすぐ、戻る線（右から左）はノードの下を回る
  geometry(e: FlowEdge): Curve {
    const la = this.layerOf(e.a), lb = this.layerOf(e.b);
    if (lb > la) return super.geometry(e);
    const a = this.boxOf(e.a), b = this.boxOf(e.b);
    if (la === lb) {
      const down = a.y < b.y;
      const p0 = { x: a.x + a.w / 2, y: down ? a.y + a.h : a.y }, p3 = { x: b.x + b.w / 2, y: down ? b.y : b.y + b.h };
      const my = (p0.y + p3.y) / 2;
      return [p0, { x: p0.x, y: my }, { x: p3.x, y: my }, p3];
    }
    const p0 = { x: a.x + a.w / 2, y: a.y + a.h }, p3 = { x: b.x + b.w / 2, y: b.y + b.h };
    const dip = Math.max(p0.y, p3.y) + 46;
    return [p0, { x: p0.x, y: dip }, { x: p3.x, y: dip }, p3];
  }
  labelled(_a: string, _b: string, kind: string): boolean { return kind !== "data"; }
  on(e: UIEvent): void {
    switch (e.type) {
      case "run.start":
        if (this.startId) { this.node(this.startId); this.setState(this.startId, "done"); this.setText(this.startId, e.request, ctx.runId ?? ""); this.cur = this.startId; }
        break;
      case "step.start":
        if (this.cur === e.node && this.n[e.node]?.el.classList.contains("waiting")) { this.setState(e.node, "running"); break; }   // 答えで再開した
        this.go(e.node, { back: !!this.cur && this.layerOf(e.node) <= this.layerOf(this.cur) });
        this.setText(e.node, "", "");
        break;
      case "step.end":
        if (!this.n[e.node]) break;
        this.seconds[e.node] += e.seconds || 0; this.count(e.node);
        if (e.error) { this.setState(e.node, "failed"); this.setText(e.node, undefined, e.error); }
        break;
      case "status": if (this.cur) { this.setText(this.cur, undefined, e.text); this.push(this.cur, e.text); } break;
      case "question": if (this.cur) { this.setState(this.cur, "waiting"); this.setText(this.cur, e.question.split("\n")[0], tr("flow.waiting")); } break;
      case "answer": if (this.cur) this.push(this.cur, tr("flow.answer", { text: e.answer })); break;
      case "run.end":
        if (this.endId) { this.go(this.endId); this.setState(this.endId, "done"); this.setText(this.endId, tr("time.sec", { s: Math.round(e.t ?? 0) }), tr("flow.done")); }
        else if (this.cur) this.setState(this.cur, "done");
        break;
      case "run.error": if (this.cur) { this.setState(this.cur, "failed"); this.setText(this.cur, undefined, e.error); } break;
      case "run.cancelled": if (this.cur) { this.setState(this.cur, "failed"); this.setText(this.cur, undefined, tr("flow.stopped")); } break;
    }
  }
}

// ---- 作業（task.*）に分かれた依頼の全体の図 ----
/** 作業 1 つ（task.created から） */
export interface TaskBox { id: string; title: string; after: string[]; state: "planned" | "running" | "done" | "failed"; note: string }
export const taskNode = (id: string): string => "task:" + id;
/** 作業の中の図を見せてほしい、という合図（app.ts が受ける） */
export const askScope = (scope: string): void => { window.dispatchEvent(new CustomEvent("scope", { detail: scope })); };

// 依頼 → 作業（前の作業を待つものは右の列）→ 終わり。契約の 1 段のイベントだけで描けるので、どのエージェントの作業でも出る。
// 拡張は、前後のノード（before・after）と作業のノードの中身を足して使う
export class TaskGraphFlow extends FlowBase {
  declare tasks: Record<string, TaskBox>;
  reset(): void { super.reset(); this.tasks = {}; }
  /** 作業の前・後に置くノード（左から右） */
  before(): string[] { return ["start"]; }
  after(): string[] { return ["end"]; }
  def(id: string): NodeDef {
    if (id === "start") return { w: 180, label: tr("flow.request"), cls: "start terminal" };
    if (id === "end") return { w: 180, label: tr("flow.end"), cls: "terminal" };
    return { w: 260, label: tr("flow.task"), cls: "task" };
  }
  labelled(): boolean { return false; }
  /** 作業の列（待っている作業の次の列） */
  depth(id: string, seen: string[] = []): number {
    const t = this.tasks[id];
    if (!t || seen.includes(id)) return 0;
    return t.after.length ? 1 + Math.max(...t.after.map((x) => this.depth(x, [...seen, id]))) : 0;
  }
  layout(): void {
    if (this.el.hidden) return;
    const cols = new Map<number, string[]>();
    const put = (c: number, id: string) => { if (this.n[id]) cols.set(c, [...(cols.get(c) || []), id]); };
    const pre = this.before(), ids = Object.keys(this.tasks);
    pre.forEach((id, i) => put(i, id));
    ids.forEach((id) => put(pre.length + this.depth(id), taskNode(id)));
    const deepest = ids.length ? Math.max(...ids.map((id) => this.depth(id))) + 1 : 0;
    this.after().forEach((id, i) => put(pre.length + deepest + i, id));
    // 列の幅は、その列でいちばん広いノードに合わせる
    const xs: number[] = []; let at = 0;
    for (let c = 0; c <= Math.max(-1, ...cols.keys()); c++) { xs[c] = at; at += Math.max(0, ...(cols.get(c) || []).map((id) => this.n[id].w)) + 60; }
    stackColumns(this, cols, (c) => xs[c], 22);
  }
  addTask(t: TaskBox): void {
    this.tasks[t.id] = t;
    const id = taskNode(t.id), pre = this.before();
    this.node(id); this.setText(id, t.title, t.note); this.setState(id, t.state);
    if (t.after.length) t.after.forEach((x) => { if (this.tasks[x]) this.edge(taskNode(x), id); });
    else { const from = [...pre].reverse().find((x) => this.n[x]); if (from) this.edge(from, id); }
    this.n[id].el.addEventListener("dblclick", () => askScope(t.id));
    this.layout();
  }
  moveTask(id: string, state: TaskBox["state"], note?: string): void {
    const t = this.tasks[id]; if (!t) return;
    t.state = state; if (note !== undefined) t.note = note;
    this.setState(taskNode(id), state); this.setText(taskNode(id), undefined, t.note);
  }
  details(id: string): Details {
    const t = this.tasks[id.replace(/^task:/, "")];
    if (!t) return super.details(id);
    return { title: t.title, kv: [[tr("flow.state"), esc(t.note)]], note: `<button type="button" class="linkbtn" data-scope="${esc(t.id)}">${esc(tr("flow.inside"))}</button>` };
  }
  on(e: UIEvent): void {
    const id = e.task_id || "";
    switch (e.type) {
      case "run.start": this.node("start"); this.setState("start", "done"); this.setText("start", e.request, ctx.runId ?? ""); break;
      case "task.created": this.addTask({ id, title: e.title || id, after: [...(e.depends_on || []), ...(e.spawned_from ? [e.spawned_from] : [])], state: "planned", note: tr("flow.planned") }); break;
      case "task.start": {
        this.moveTask(id, "running", tr("runStatus.running"));
        const line = Object.values(this.e).find((x) => x.b === taskNode(id));
        if (line) { line.count++; this.tokens.push({ e: line, t0: performance.now() }); }
        break;
      }
      case "task.end": this.moveTask(id, "done", e.status || tr("flow.done")); break;
      case "step.start": if (id && this.tasks[id]?.state === "running") this.setText(taskNode(id), undefined, labelOf(e.node)); break;
      case "run.end": case "run.error": case "run.cancelled": {
        const ok = e.type === "run.end";
        this.node("end"); this.setState("end", ok ? "done" : "failed");
        this.setText("end", tr("time.sec", { s: Math.round(e.t ?? 0) }), ok ? tr("flow.done") : e.type === "run.error" ? e.error : tr("flow.stopped"));
        const used = new Set(Object.values(this.tasks).flatMap((t) => t.after));
        Object.keys(this.tasks).filter((t) => !used.has(t)).forEach((t) => this.edge(taskNode(t), "end", "data"));
        this.layout();
        break;
      }
    }
  }
}
