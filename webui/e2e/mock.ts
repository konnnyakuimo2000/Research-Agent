// /api の返事を決める（ゲートウェイの代わり）。形は src/types/api.ts と同じ
import type { Page, Route } from "@playwright/test";
import { readFileSync } from "node:fs";
import chain from "./fixtures/chain.json" with { type: "json" };
import compare from "./fixtures/compare.json" with { type: "json" };
import enumerated from "./fixtures/enumerate.json" with { type: "json" };
import single from "./fixtures/single.json" with { type: "json" };

export const AGENT = {
  id: "research", name: "Research-Agent V1.0", version: "1", description: "", levels: [0, 1], extensions: ["research/v1"],
  capabilities: ["questions", "pause", "cancel"], ok: true, error: null, default: true,
  ui: { plugin: "/agent/v1/ui/plugin.js" },          // 図は調査のプラグイン（npm run build:plugin が作ったもの）が描く
  settings_schema: { type: "object", properties: {
    max_seconds: { type: "integer", title: "時間の上限（秒）", default: 900, minimum: 420, maximum: 3600 },
    max_pages: { type: "integer", title: "読むページの数", default: 12, minimum: 2, maximum: 30 },
    images: { type: "boolean", title: "画像も探す", default: true } } },
  presets: { quick: { title: "すばやく", values: { max_seconds: 420, max_pages: 6 } } },
  model_roles: [{ role: "decide", title: "判断", needs: ["json_schema"] }],
  graph: { nodes: [{ id: "start", label: "依頼", kind: "terminal" }, { id: "decide", label: "判断", kind: "hub" },
    { id: "search", label: "検索", kind: "step" }, { id: "respond", label: "報告", kind: "step" }, { id: "end", label: "終わり", kind: "terminal" }],
    edges: [["start", "decide"], ["decide", "search"], ["search", "decide"], ["decide", "respond"], ["respond", "end"]] },
};

// V1.0 と並ぶ V2.0（docs/research_agent_v2_spec.md 1.5。頭の行で切り替える）
export const AGENT_V2 = { ...AGENT, id: "research-v2", name: "Research-Agent V2.0", version: "2.0.0", default: false,
  extensions: ["research/v2", "research/v1"], capabilities: [...AGENT.capabilities, "tasks", "files"],
  files: { accept: ["application/pdf", "text/csv"], max_bytes: 1000, max_files: 2 } };
export const CHAT = { ...AGENT, id: "chat", name: "チャット", levels: [0], extensions: [], default: false, background: true, ui: {} };

// コードなしでパネルを出すエージェント（examples/panels_agent.py の形）
export const PANELS_AGENT = { ...AGENT, id: "panels-demo", name: "Panels demo", default: false, extensions: [], graph: null, ui: {},
  settings_schema: { type: "object", properties: {} }, presets: {}, panels: [{ id: "plan", title: "Plan", widget: "list" }] };
export const PANELS_RUN = { id: "20261222-120000-pane", agent: "panels-demo", request: "tea", status: "done", question: "", created: 1795700000,
  events: 9, seconds: 9, models: {}, settings: {}, effective_settings: null };
const PANEL_EVENTS: [string, Record<string, unknown>][] = [
  ["run.start", { request: "tea" }],
  ["panel", { id: "plan", widget: "list", title: "Plan", items: [{ id: "a", title: "Search", status: "planned" }, { id: "b", title: "Read", status: "planned" }] }],
  ["step.start", { node: "Search" }],
  ["panel", { id: "plan", widget: "list", op: "upsert", items: [{ id: "a", status: "done" }] }],
  ["panel", { id: "sources", widget: "table", title: "Sources", key: "url", columns: [{ id: "title", title: "Title" }, { id: "url", title: "URL", format: "link" }],
    rows: [{ url: "https://example.org/", title: "Example Domain", status: "done", details: { markdown: "Read **Example**" } }] }],
  ["panel", { id: "topics", widget: "tree", title: "Topics", nodes: [{ id: "r", label: "tea" }, { id: "c", parent: "r", label: "green tea", status: "done" }] }],
  ["step.end", { node: "Search", seconds: 1 }],
  ["artifact", { id: "s.csv", title: "Sources table", media_type: "text/csv", data: "title,url\nExample,https://example.org/" }],
  ["run.end", { report: "# tea\nDone." }],
];

export const DONE_RUN = {
  id: "20261125-134518-f70c", agent: "research", request: "東京タワーの高さ", status: "done", question: "", created: 1795700000,
  events: 12, seconds: 40, models: {}, settings: { images: false }, effective_settings: { max_seconds: 900, max_pages: 12, images: false },
};

const PAGE = "https://ja.wikipedia.org/wiki/東京タワー";
// 終わった調査の記録（研究エージェントの拡張のイベントは「research/v1:種類」）
const EVENTS: [string, Record<string, unknown>][] = [
  ["run.start", { request: "東京タワーの高さ" }],
  ["step.start", { node: "decide", step: 1 }],
  ["research/v1:decision", { action: "search", query: "東京タワー 高さ", llm: { action: "search", query: "東京タワー 高さ", reason: "まず調べる" } }],
  ["step.end", { node: "decide", step: 1, seconds: 1 }],
  ["step.start", { node: "search", step: 2 }],
  ["research/v1:search.start", { query: "東京タワー 高さ", kind: "free" }],
  ["research/v1:search.done", { results: [{ title: "東京タワー - Wikipedia", url: PAGE, host: "ja.wikipedia.org", tier: 2, relevant: true }],
    unresponsive: [], official: [], variants: [] }],
  ["step.end", { node: "search", step: 2, seconds: 2 }],
  ["step.start", { node: "read_pages", step: 3 }],
  ["research/v1:page.planned", { url: PAGE, host: "ja.wikipedia.org", tier: 2 }],
  ["research/v1:page.start", { url: PAGE, host: "ja.wikipedia.org", tier: 2 }],
  ["research/v1:page.fetched", { url: PAGE, ok: true, chars: 1000, title: "東京タワー" }],
  ["research/v1:page.done", { url: PAGE, tier: 2, base_tier: 2, dropped: [],
    facts: [{ text: "高さは 333 m", aspect: "高さ", quote: "333メートル" }] }],
  ["step.end", { node: "read_pages", step: 3, seconds: 4 }],
  ["step.start", { node: "respond", step: 4 }],
  ["research/v1:report", { sources: [{ url: PAGE, title: "東京タワー - Wikipedia", tier: 2 }] }],
  ["step.end", { node: "respond", step: 4, seconds: 3 }],
  ["run.end", { report: "## 答え\n東京タワーの高さは 333 m です [1]。" }],
];
// V2.0 の記録（scripts/ui_fixtures.py が、偽物の LLM でグラフを動かして作る）。依頼の id → 記録の名前
export const V2_RUNS: Record<string, string> = { "20261216-100000-sing": "single", "20261216-100000-comp": "compare",
  "20261216-100000-enum": "enumerate", "20261216-100000-chai": "chain", "20261216-100000-work": "working" };
type Row = { type: string; task_id: string; data: Record<string, unknown> };
// 調査の途中（比べる調査の記録を、はじめのページを読んでいるところで止めたもの）
function working(): Row[] {
  const rows = compare as unknown as Row[], at = rows.findIndex((r) => r.type.endsWith(":databases.start"));
  const ev = (type: string, data: Record<string, unknown>): Row => ({ type, task_id: "t1", data });
  const page = (url: string, host: string, db = "") => ({ url, host, db, tier: 1 });
  const a = page("https://www.jaxa.jp/a", "www.jaxa.jp"), b = page("https://jpsearch.go.jp/b", "jpsearch.go.jp", "ジャパンサーチ");
  return [...rows.slice(0, at), ev("research/v2:databases.start", { databases: [{ name: "ジャパンサーチ", host: "jpsearch.go.jp" }, { name: "Crossref（論文）", host: "www.crossref.org" }] }),
    ev("research/v1:databases", { used: ["ジャパンサーチ", "Crossref（論文）"], failures: [], seconds: 2, records: [{ url: b.url, title: "b", database: "ジャパンサーチ" }],
      statuses: [{ name: "ジャパンサーチ", state: "ok", records: 2 }, { name: "Crossref（論文）", state: "empty", records: 0 }, { name: "楽天市場", state: "unconfigured", records: 0 }] }),
    ev("research/v1:page.planned", a), ev("research/v1:page.planned", b), ev("research/v1:page.start", a), ev("research/v1:page.start", b),
    ev("research/v1:page.fetched", { url: a.url, final_url: a.url, ok: true, title: "a", chars: 9 }), ev("research/v1:page.llm", { url: a.url })];
}
const recorded = (name: string): Row[] => (({ single, compare, enumerate: enumerated, chain, working: working() }) as Record<string, unknown>)[name] as Row[];
export const v2Run = (name: string) => {
  const id = Object.keys(V2_RUNS).find((k) => V2_RUNS[k] === name)!;
  return { ...DONE_RUN, id, agent: "research-v2", request: String(recorded(name)[0].data.request), settings: {}, files: [] as { id: string; name: string; size: number }[] };
};
export function sse(runId: string): string {
  const rows: Row[] = V2_RUNS[runId] ? recorded(V2_RUNS[runId])
    : (runId === PANELS_RUN.id ? PANEL_EVENTS : EVENTS).map(([type, data]) => ({ type, task_id: "", data }));
  const lines = rows.map(({ type, task_id, data }, i) => {
    const env = { v: 1, seq: i + 1, t: i * 2, run_id: runId, task_id, type, data };
    return `id: ${env.seq}\ndata: ${JSON.stringify(env)}\n\n`;
  });
  return lines.join("") + "event: end\ndata: {}\n\n";
}

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

/** 画面が呼ぶ /api をすべて受ける。送られた依頼（POST /api/runs の中身）を posted に積む */
const PLUGIN = new URL("../../src/research_agent/ui_plugins/research/plugin.js", import.meta.url);
/** 図を描くプラグインの iframe（見えているもの）。調査の図・詳細の欄はこの中にある */
export const stage = (page: Page) => page.frameLocator("iframe.plugin:visible");

export async function mockApi(page: Page, runs: Record<string, unknown>[] = [DONE_RUN], key = "", extraAgents: unknown[] = []) {
  const posted: any[] = [];
  // 調査のプラグイン（ゲートウェイの /plugins/{agent}/plugin.js の代わりに、ビルドしたものを返す）
  await page.route("**/plugins/*/plugin.js", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: readFileSync(PLUGIN) }));
  await page.route("**/api/**", async (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname;
    // 鍵を求めるゲートウェイ（AGENT_API_KEY）。EventSource は ?key= で送る
    if (key && req.headers()["authorization"] !== `Bearer ${key}` && url.searchParams.get("key") !== key) return json(route, { detail: "API キーが違います" }, 401);
    if (path === "/api/agents") return json(route, { agents: [AGENT, AGENT_V2, CHAT, ...extraAgents], default: "research" });
    if (path === "/api/models" || path === "/api/models/status") return json(route, { available: false });
    if (path === "/api/plugins/asset-key") return json(route, { key: "" });
    if (path === "/api/status") return json(route, { agent: "research", ok: true, checks: {} });
    if (path === "/api/runs" && req.method() === "POST") {
      const body = req.postDataJSON(); posted.push(body);
      return json(route, { id: "20261127-120000-new0", agent: body.agent, models: body.models, settings: body.settings });
    }
    if (path === "/api/runs") return json(route, { runs });
    if (path === "/api/files" && req.method() === "POST") {
      const name = decodeURIComponent(req.headers()["x-file-name"] || "");
      if (name.endsWith(".zip")) return json(route, { detail: "この形式には対応していません" }, 415);
      return json(route, { id: "f".repeat(32), name, size: req.postDataBuffer()?.length ?? 0, kind: "document", pages: 3, warnings: ["1 ページは文字を取り出せませんでした"] });
    }
    if (path.startsWith("/api/files/") && req.method() === "DELETE") { posted.push({ deleted: path.split("/").pop() }); return json(route, {}); }
    if (path.endsWith("/usage")) return json(route, { answered: [], usd: 0 });
    if (path.endsWith("/events")) {
      const id = decodeURIComponent(path.split("/")[3]);
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: sse(id) });
    }
    if (path.startsWith("/api/favicon")) return route.fulfill({ status: 404 });
    return json(route, { detail: `テストで決めていない: ${path}` }, 404);
  });
  return posted;
}
