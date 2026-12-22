// パネル（docs/oss_webui_design.md 5.2）。エージェントが `panel` イベントで送った表・一覧・木などを、右の欄のタブに出す。
// 画面はイベントの意味を知らない: 送られた部品（widget）をそのまま描く。コードを書かずに様子の画面を足せる
//
// - op: set（置き換え）・append（足す）・upsert（key が同じなら直す）・remove（key の一致を外す）・clear（空にする）
// - 成果物（artifact イベント）は、組み込みの「成果物」パネルに並べる。押すと media_type に合わせて詳細に出す
// - 項目の details（markdown か kv）は、押したときに詳細の欄に出す
import { esc } from "../core/util.ts";
import { renderReport } from "../panels/chat.ts";
import { showDetails } from "../panels/details.ts";
import type { Details } from "../panels/details.ts";
import { t } from "../i18n/index.ts";
import type { UIEvent } from "../types/api.ts";

export const WIDGETS = ["markdown", "kv", "metrics", "progress", "table", "list", "tree", "graph", "images"] as const;
export type Widget = (typeof WIDGETS)[number];
export type Status = "planned" | "running" | "done" | "failed" | "skipped";
type Item = Record<string, any>;

export interface Panel {
  id: string;
  title: string;
  widget: Widget;
  key: string;                       // upsert・remove で項目を見分ける欄（既定 id）
  items: Item[];                     // kv・metrics・list・images の items、table の rows、tree・graph の nodes
  edges: [string, string][];         // graph の線
  columns: { id: string; title?: string; format?: string }[];
  text: string;                      // markdown
  value: number; max: number; label: string;   // progress
}

// 部品ごとの、項目の一覧の名前
const LIST: Record<Widget, string> = { markdown: "", kv: "items", metrics: "items", progress: "", table: "rows",
  list: "items", tree: "nodes", graph: "nodes", images: "items" };
const OUTPUTS = "_outputs";

function blank(id: string, widget: Widget): Panel {
  return { id, title: id, widget, key: "id", items: [], edges: [], columns: [], text: "", value: 0, max: 0, label: "" };
}

/** パネルの集まり。イベントを受けて状態を進め（apply）、選んだパネルを HTML にする（html） */
export class PanelStore {
  panels = new Map<string, Panel>();
  order: string[] = [];

  constructor(declared: { id: string; title?: string; widget?: string }[] = []) {
    // 名乗りの panels で並びを先に決めてよい（中身はイベントで届く）
    for (const p of declared) if (p?.id && WIDGETS.includes(p.widget as Widget)) this.ensure(p.id, p.widget as Widget, p.title);
  }

  private ensure(id: string, widget: Widget, title?: string): Panel {
    let p = this.panels.get(id);
    if (!p) { p = blank(id, widget); this.panels.set(id, p); this.order.push(id); }
    if (title) p.title = title;
    return p;
  }

  /** パネルのイベント・成果物のイベントを受ける。画面を描き直す必要があれば true */
  apply(e: UIEvent): boolean {
    if (e.type === "artifact") return this.artifact(e);
    if (e.type !== "panel") return false;
    const id = String(e.id || ""), widget = e.widget as Widget;
    const known = this.panels.get(id);
    if (!id || (!known && !WIDGETS.includes(widget))) return false;
    const p = this.ensure(id, known && !WIDGETS.includes(widget) ? known.widget : widget, e.title);
    if (WIDGETS.includes(widget)) p.widget = widget;
    if (e.key) p.key = String(e.key);
    const op = String(e.op || "set"), field = LIST[p.widget];
    if (Array.isArray(e.columns)) p.columns = e.columns;
    if (typeof e.text === "string") p.text = op === "append" ? p.text + e.text : e.text;
    for (const k of ["value", "max"] as const) if (typeof e[k] === "number") p[k] = e[k];
    if (typeof e.label === "string") p.label = e.label;
    const incoming: Item[] = field && Array.isArray(e[field]) ? e[field] : [];
    const edges: [string, string][] = Array.isArray(e.edges) ? e.edges : [];
    const keyOf = (x: Item) => String(x?.[p.key] ?? "");
    switch (op) {
      case "clear": p.items = []; p.edges = []; p.text = ""; break;
      case "append": p.items = [...p.items, ...incoming]; p.edges = [...p.edges, ...edges]; break;
      case "upsert":
        for (const x of incoming) {
          const i = p.items.findIndex((y) => keyOf(y) === keyOf(x) && keyOf(x) !== "");
          if (i >= 0) p.items[i] = { ...p.items[i], ...x }; else p.items.push(x);
        }
        p.edges = [...p.edges, ...edges.filter((a) => !p.edges.some((b) => b[0] === a[0] && b[1] === a[1]))];
        break;
      case "remove": {
        const gone = new Set([...(Array.isArray(e.keys) ? e.keys.map(String) : []), ...incoming.map(keyOf)]);
        p.items = p.items.filter((x) => !gone.has(keyOf(x)));
        p.edges = p.edges.filter(([a, b]) => !gone.has(String(a)) && !gone.has(String(b)));
        break;
      }
      default: if (field) p.items = incoming; p.edges = edges;
    }
    return true;
  }

  private artifact(e: UIEvent): boolean {
    const p = this.ensure(OUTPUTS, "list", t("panel.outputs"));
    const id = String(e.id || e.title || p.items.length + 1);
    const item = { id, title: e.title || id, sub: e.media_type || "", status: "done", artifact: e };
    const i = p.items.findIndex((x) => x.id === id);
    if (i >= 0) p.items[i] = item; else p.items.push(item);
    return true;
  }

  get(id: string): Panel | undefined { return this.panels.get(id); }
  list(): Panel[] { return this.order.map((id) => this.panels.get(id)!).filter((p) => p.items.length || p.text || p.max || p.id !== OUTPUTS); }
}

// ---- 描き方 ----

const mark = (s?: string) => (s ? `<i class="pst ${esc(s)}" title="${esc(t(`panel.status.${s}` as any) || s)}"></i>` : "");
const badge = (b?: unknown) => (b == null || b === "" ? "" : `<span class="pbadge">${esc(b)}</span>`);
const clickable = (x: Item, i: number) => (x.details || x.artifact ? ` data-pi="${i}" tabindex="0" role="button"` : "");
function cell(v: unknown, format?: string): string {
  if (v == null) return "";
  if (format === "link" && typeof v === "string" && /^https?:\/\//.test(v)) return `<a href="${esc(v)}" target="_blank" rel="noopener noreferrer">${esc(v.replace(/^https?:\/\/(www\.)?/, ""))}</a>`;
  if (format === "status") return mark(String(v));
  if (format === "badge") return badge(v);
  if (typeof v === "number") return `<span class="mono">${esc(v.toLocaleString())}</span>`;
  if (typeof v === "object") return `<span class="mono">${esc(JSON.stringify(v))}</span>`;
  return esc(v);
}

function table(p: Panel): string {
  const cols: Panel["columns"] = p.columns.length ? p.columns : [...new Set(p.items.flatMap((r) => Object.keys(r).filter((k) => k !== "details" && k !== "status")))].map((id) => ({ id, title: id }));
  const st = p.items.some((r) => r.status);
  return `<table class="usage ptable"><thead><tr>${st ? "<th></th>" : ""}${cols.map((c) => `<th>${esc(c.title ?? c.id)}</th>`).join("")}</tr></thead><tbody>`
    + p.items.map((r, i) => `<tr class="${r.status ? esc(r.status) : ""}"${clickable(r, i)}>${st ? `<td>${mark(r.status)}</td>` : ""}${cols.map((c) => `<td>${cell(r[c.id], c.format)}</td>`).join("")}</tr>`).join("")
    + "</tbody></table>";
}
function listHtml(p: Panel): string {
  return `<ul class="plist">${p.items.map((x, i) => `<li class="${esc(x.status || "")}"${clickable(x, i)}>${mark(x.status)}<span class="pt"><span class="pti">${esc(x.title ?? x.id ?? "")}</span>${x.sub ? `<small>${esc(x.sub)}</small>` : ""}</span>${badge(x.badge)}</li>`).join("")}</ul>`;
}
function treeHtml(p: Panel): string {
  const idx = new Map(p.items.map((x, i) => [String(x.id), i]));
  const kids = new Map<string, number[]>();
  p.items.forEach((x, i) => {
    const parent = x.parent != null && idx.has(String(x.parent)) ? String(x.parent) : "";
    (kids.get(parent) || kids.set(parent, []).get(parent)!).push(i);
  });
  const seen = new Set<number>();
  const node = (i: number): string => {
    if (seen.has(i)) return ""; seen.add(i);
    const x = p.items[i], sub = kids.get(String(x.id)) || [];
    return `<li class="${esc(x.status || "")}"><div class="prow"${clickable(x, i)}>${mark(x.status)}<span class="pt"><span class="pti">${esc(x.label ?? x.title ?? x.id)}</span>${x.sub ? `<small>${esc(x.sub)}</small>` : ""}</span>${badge(x.badge)}</div>`
      + (sub.length ? `<ul>${sub.map(node).join("")}</ul>` : "") + "</li>";
  };
  return `<ul class="ptree">${(kids.get("") || []).map(node).join("")}</ul>`;
}
// 層に並べる: 入ってくる線のないノードを 0 層に、そこから最長の道の長さで層を決める（輪があっても止まる）
function graphHtml(p: Panel): string {
  const ids = p.items.map((x) => String(x.id));
  const layer = new Map(ids.map((id) => [id, 0]));
  for (let pass = 0; pass < ids.length; pass++) {
    let moved = false;
    for (const [a, b] of p.edges) {
      const la = layer.get(String(a)), lb = layer.get(String(b));
      if (la != null && lb != null && lb < la + 1 && la + 1 < ids.length) { layer.set(String(b), la + 1); moved = true; }
    }
    if (!moved) break;
  }
  const cols: number[][] = [];
  p.items.forEach((x, i) => { const l = layer.get(String(x.id)) || 0; (cols[l] ||= []).push(i); });
  const W = 150, H = 40, GX = 46, GY = 14, pos = new Map<string, { x: number; y: number }>();
  cols.forEach((c, l) => c.forEach((i, r) => pos.set(String(p.items[i].id), { x: 8 + l * (W + GX), y: 8 + r * (H + GY) })));
  const w = 16 + cols.length * (W + GX) - GX, h = 16 + Math.max(1, ...cols.map((c) => c?.length || 0)) * (H + GY) - GY;
  const lines = p.edges.map(([a, b]) => {
    const s = pos.get(String(a)), d = pos.get(String(b)); if (!s || !d) return "";
    const x1 = s.x + W, y1 = s.y + H / 2, x2 = d.x, y2 = d.y + H / 2, mx = (x1 + x2) / 2;
    return `<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" />`;
  }).join("");
  const boxes = p.items.map((x, i) => {
    const q = pos.get(String(x.id))!;
    return `<g class="pg ${esc(x.status || "")}" transform="translate(${q.x},${q.y})"${clickable(x, i)}><rect width="${W}" height="${H}" rx="8" />`
      + `<text x="10" y="${H / 2 + 4}">${esc(String(x.label ?? x.id).slice(0, 22))}</text></g>`;
  }).join("");
  return `<div class="pgraph"><svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><g class="pe">${lines}</g>${boxes}</svg></div>`;
}

export function widgetHtml(p: Panel): string {
  switch (p.widget) {
    case "markdown": return `<div class="report pmd">${renderReport(p.text)}</div>`;
    case "kv": return `<dl class="kv">${p.items.map((x, i) => `<dt>${esc(x.label ?? x.id)}</dt><dd${clickable(x, i)}>${cell(x.value)}</dd>`).join("")}</dl>`;
    case "metrics": return `<div class="pmetrics">${p.items.map((x, i) => `<div class="pm"${clickable(x, i)}><b class="mono">${esc(x.value ?? "")}</b>${x.unit ? `<small>${esc(x.unit)}</small>` : ""}`
      + `<span>${esc(x.label ?? x.id ?? "")}</span>${typeof x.max === "number" && x.max > 0 ? `<i class="pbar"><i style="width:${Math.min(100, (Number(x.value) / x.max) * 100).toFixed(1)}%"></i></i>` : ""}</div>`).join("")}</div>`;
    case "progress": {
      const pct = p.max > 0 ? Math.min(100, (p.value / p.max) * 100) : 0;
      return `<div class="pprogress"><i class="pbar"><i style="width:${pct.toFixed(1)}%"></i></i><span>${esc(p.label)}</span><span class="mono">${esc(p.value)} / ${esc(p.max)}</span></div>`;
    }
    case "table": return table(p);
    case "list": return listHtml(p);
    case "tree": return treeHtml(p);
    case "graph": return graphHtml(p);
    case "images": return `<div class="pimages">${p.items.map((x, i) => `<figure${clickable(x, i)}>${x.link ? `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">` : ""}<img src="${esc(x.src)}" alt="${esc(x.caption || "")}" loading="lazy" referrerpolicy="no-referrer" data-drop>${x.link ? "</a>" : ""}${x.caption ? `<figcaption>${esc(x.caption)}</figcaption>` : ""}</figure>`).join("")}</div>`;
  }
}

// 成果物の中身（media_type で見せ方を選ぶ）
export function artifactHtml(a: Item): string {
  const type = String(a.media_type || ""), data = a.data;
  if (type.startsWith("image/") && typeof data === "string") return `<img class="big" src="${esc(data.startsWith("data:") || /^https?:/.test(data) ? data : `data:${type};base64,${data}`)}" alt="${esc(a.title || "")}">`;
  if (type === "text/markdown") return `<div class="report">${renderReport(String(data ?? ""))}</div>`;
  if (type === "text/csv") {
    const rows = String(data ?? "").trim().split(/\r?\n/).map((l) => l.split(","));
    return `<table class="usage"><thead><tr>${(rows[0] || []).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows.slice(1).map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  }
  if (type.includes("json") || typeof data === "object") return `<details class="raw" open><summary>JSON</summary><pre>${esc(typeof data === "string" ? data : JSON.stringify(data, null, 1))}</pre></details>`;
  return `<pre>${esc(String(data ?? ""))}</pre>`;
}

/** 押した項目の詳細 */
export function itemDetails(x: Item): Details {
  if (x.artifact) return { title: x.title, note: artifactHtml(x.artifact) };
  const d = x.details || {};
  return {
    title: String(x.title ?? x.label ?? x.id ?? ""),
    kv: Array.isArray(d.kv) ? d.kv.map((k: Item) => [String(k.label ?? k.id ?? ""), esc(k.value ?? "")]) : undefined,
    note: d.markdown ? `<span class="report">${renderReport(String(d.markdown))}</span>` : undefined,
  };
}

/** 右の欄のパネルの表示（流れの図・木と同じ口を持つ。カメラは使わない） */
export class PanelsView {
  el: HTMLElement;
  store: PanelStore;
  current = "";
  static = true;
  margin = 0;
  private onTabs: () => void;
  constructor(el: HTMLElement, declared: { id: string; title?: string; widget?: string }[] = [], onTabs: () => void = () => {}) {
    this.el = el; this.store = new PanelStore(declared); this.onTabs = onTabs;
    el.onclick = (ev) => this.pick(ev);
    el.onkeydown = (ev) => { if (ev.key === "Enter" || ev.key === " ") this.pick(ev); };
    this.render();
  }
  private pick(ev: Event): void {
    const it = (ev.target as Element).closest?.<HTMLElement>("[data-pi]"); if (!it) return;
    const x = this.store.get(this.current)?.items[+it.dataset.pi!];
    if (x) { ev.preventDefault(); showDetails(itemDetails(x)); }
  }
  on(e: UIEvent): void {
    if (e.type !== "panel" && e.type !== "artifact") return;
    const before = this.store.order.length;
    if (!this.store.apply(e)) return;
    if (!this.current || !this.store.get(this.current)) this.current = this.store.list()[0]?.id || "";
    if (this.store.order.length !== before || e.type === "artifact") this.onTabs();
    if (!e.id || e.id === this.current || e.type === "artifact") this.render();
  }
  select(id: string): void { this.current = id; this.render(); }
  tabs(): { id: string; title: string }[] { return this.store.list().map((p) => ({ id: p.id, title: p.title })); }
  render(): void {
    const p = this.store.get(this.current);
    this.el.innerHTML = p ? `<h3 class="ptitle">${esc(p.title)}</h3>${widgetHtml(p)}` : "";
  }
  isEmpty(): boolean { return !this.store.list().length; }
  bounds(): null { return null; }
  snap(): void {} draw(): void {} layout(): void {}
}
