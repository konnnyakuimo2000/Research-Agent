// テレメトリー画面（docs/telemetry_design.md、部品の分け方は docs/telemetry_enhancement_plan.md 8.1）。
// サーバーから届くイベント（/api/runs/{id}/events）を受け取り、チャット・流れの図・木に配る。
// 動いている調査はそのまま、終わった調査は記録を再生する（速さを選べる）。
//
// 部品:
//   core/       … API・共有の状態・イベントの配り方と差し込み口・カメラ・JSON Schema の欄
//   views/      … 流れの図（名乗りの graph を一般的な並べ方で）・木（共通。1 段）
//   panels/     … チャット（0 段）・詳細・設定のパネル（調査・モデル・接続と使用量・表示・履歴の詳細）・ペインの幅
//   core/plugin … エージェントのプラグイン（名乗りの ui.plugin）。右の欄の図を sandbox の iframe で描く
//                 （調査エージェントの図は webui/plugins/research。共通の画面のビルドには入らない）
//
// 画面の形（.claude/ui-gateway-settings-plan.md）: チャットの下は入力欄と送信ボタンだけ。次の依頼に効く設定の要約は
// チャットの上に 1 行で出し、設定は左の一覧の下の「設定」から開く。一時停止・再開は作業記録の上に置く
//
// 部品の間で共有する状態（エージェント・モデルの一覧・次の依頼の設定・履歴・調査の動き）は stores/state.ts のストア。
// ここはそれを読んで（subscribe）、チャットの上・履歴・ボタンを描き直す
import "./style.css";
import { locale, t, translate } from "./i18n/index.ts";
import { $, esc } from "./core/util.ts";
import { api, withKey } from "./core/api.ts";
import { ctx, hasFlow, caps, wake } from "./core/ctx.ts";
import type { View } from "./core/ctx.ts";
import { dispatchChat, dispatchTrack, dispatchViews, forgetRun, layoutFor, ownedPanels, norm, present, active, rememberExtensions, resetExtensions, runExtensions, setCite } from "./core/events.ts";
import { PluginHost, pluginOf, rememberPlugins } from "./core/plugin.ts";
import type { PluginHandlers } from "./core/plugin.ts";
import { attachProblem, attachedIds, clearAttachments } from "./core/files.ts";
import { fitMode, fitTarget, resetCamera, stepCamera, useView } from "./core/camera.ts";
import { tree } from "./views/tree.ts";
import { GraphFlow, TaskGraphFlow } from "./views/flow.ts";
import { PanelsView } from "./views/panels.ts";
import { chatAgent, chatFile, resetChat, runMeta, setEmpty, now } from "./panels/chat.ts";
import { closeDetails, showDetails } from "./panels/details.ts";
import { answeredMeta, fmtUsd, loadModels, modelMeta } from "./panels/models.ts";
import { consumeOneTime, followAgent, headState, hooks as setHooks, initSettings, loadAgentStatus, openPanel,
  panelOpen, requestBody, rerunSettings, settingsMeta, summary } from "./panels/settings.ts";
import { initLayout, showPane } from "./panels/layout.ts";
import { agents, catalog, live as liveStore, nextAgent, openRunId, refreshRuns, runMenu, runsById, sendAnswer, setLive, waitAnswer } from "./stores/state.ts";
import { mount } from "svelte";
import SettingsPanel from "./components/settings/SettingsPanel.svelte";
import RunList from "./components/history/RunList.svelte";
import RunMenu from "./components/history/RunMenu.svelte";
import Recent from "./components/history/Recent.svelte";
import ChatLog from "./components/chat/ChatLog.svelte";
import AgentSwitch from "./components/chat/AgentSwitch.svelte";
import Attachments from "./components/chat/Attachments.svelte";
import UpdateNotice from "./components/UpdateNotice.svelte";
import KeyDialog from "./components/KeyDialog.svelte";
import ConnectDialog from "./components/ConnectDialog.svelte";
import { initApi } from "./core/api.ts";
import { DESKTOP } from "./core/desktop.ts";
import { registerSW } from "virtual:pwa-register";
import { update } from "./stores/state.ts";
import { notifyFor } from "./panels/notify.ts";
import type { AgentInfo, AgentsReply, RunSummary, SettingsValues, UIEvent } from "./types/api.ts";

/** チャットの上の行（panels/settings.ts の headState） */
type Head = { agent: string; preset: string; models: string; oneTime: string; external: boolean; warnings: string[] } | null;
const appEl = () => document.querySelector<HTMLElement>(".app")!;


translate();   // static text in index.html
// デスクトップアプリ: つなぐ先と鍵を読んでから、API を呼び始める（ブラウザでは何もしない）
await initApi();

// ---- エージェント（ゲートウェイがつないでいるもの） ----
function setLayout(id: string): void {
  const only = !hasFlow(id);
  appEl().classList.toggle("chatonly", only);
  if (only) showPane("chat");
  // 一時停止・再開のボタンは作業記録の上に置く。作業記録のないエージェントでは、チャットの上に置く
  (only ? $("headCtl") : document.querySelector(".hud-top")!).appendChild($("runCtl"));
  $("hello").textContent = ctx.AGENTS[id]?.ui?.greeting || t("chat.greeting");   // エージェントが名乗った言葉があれば、それを使う
  showComposer();
}
let defaultAgent = "";
async function loadAgents() {
  try {
    const { agents: list, default: def } = await api<AgentsReply>("/api/agents");
    defaultAgent = def;
    rememberExtensions(list); rememberPlugins(list);
    agents.set(Object.fromEntries(list.map((a) => [a.id, a])));
    initSettings(def);                                   // 覚えているエージェントと設定（ctx.agentId を決める）
    if (!ctx.runId) { ctx.runAgent = ctx.agentId; reset(); }
    setLayout(ctx.runId ? ctx.runAgent : ctx.agentId);   // 名乗りが届く前に開いた依頼も、段に合わせて出し直す
    loadModels();
  } catch (err) { /* 一覧が取れなければ、既定のエージェントに送る */ }
}
// 次の依頼のエージェントが変わったとき。開いている履歴と、ライブの購読はそのまま
nextAgent.subscribe((a) => {
  if (!a) return;
  if (!ctx.runId) { ctx.runAgent = a; reset(); setLayout(a); }
  loadAgentStatus(a);
});
setHooks.startNew = () => newRun();
setHooks.reloadAgents = loadAgents;   // 設定でエージェントを足す・外したとき

// チャットの上: 次の依頼に効くエージェント・プリセット・モデルと、送信に響く異常（外部モデル・接続・使えなくなったモデル）
headState.subscribe(renderHead);
function renderHead(s: Head): void {
  const btn = $("headSummary");
  if (!s) { btn.textContent = ""; $("headWarn").hidden = true; return; }
  const parts = [s.agent, s.preset, s.models].filter(Boolean);
  btn.innerHTML = `<span class="lbl">${esc(t("head.next"))}</span><span class="txt">${esc(parts.join(" · "))}</span>`
    + (s.oneTime ? `<span class="badge">${esc(s.oneTime)}</span>` : "") + (s.external ? `<span class="ext">${esc(t("head.external"))}</span>` : "");
  const once = s.oneTime ? ` (${s.oneTime})` : "";
  btn.title = t("head.nextTitle", { parts: parts.join(" · ") + once });   // 幅が狭くて切れても読めるように
  btn.setAttribute("aria-label", t("head.nextAria", { parts: parts.join(", ") + once + (s.external ? t("head.externalAria") : "") }));
  $("headWarn").hidden = !s.warnings.length;
  $("headWarn").innerHTML = s.warnings.map(esc).join("<br>");
}
$("headSummary").addEventListener("click", (ev) => openPanel("agent", ev.currentTarget as HTMLElement));
$("settingsBtn").addEventListener("click", (ev) => { closeSide(); openPanel("agent", narrow() ? $("runsBtn") : ev.currentTarget as HTMLElement); });

// ---- 図（流れの図 / 木）とカメラ ----
// 流れの図は、依頼のエージェントの拡張に並べ方があればそれを、なければ名乗りの graph の一般的な並べ方を使う
// 木は、作業の木（拡張の描き手があればそれで描く）。拡張に 3 つ目の図（問いの木など）があれば、そのボタンも出す。
//
// 作業（task.created）に分かれた依頼は、2 つの高さで見せる: 依頼の全体（ctx.scope = "all"）と、
// 1 つの作業の中（ctx.scope = 作業の id。その作業のイベントだけで描く、作業に分かれない依頼と同じ図）。
// 範囲を替えるときは、覚えておいたイベント（runEvents）を新しい範囲で絞って、一度に流し直す
let runEvents: UIEvent[] = [], follow = false;
const overview = () => ctx.tasks && ctx.scope === "all";
const OUTER = ["run.start", "run.end", "run.error", "run.cancelled"];
const inScope = (e: UIEvent) => !ctx.tasks || ctx.scope === "all" || e.task_id === ctx.scope || OUTER.includes(e.type)
  || (!e.task_id && ["panel", "artifact"].includes(e.type));
const activeView = () => (ctx.view === "flow" || ctx.view === "plugin" ? ctx.flow : ctx.view === "extra" && ctx.extra ? ctx.extra : ctx.view === "panel" ? ctx.panels : tree);
// パネルと成果物のイベントは、パネルだけが受ける。作業の id のないものは、どの範囲でも出す
const PANEL_TYPES = ["panel", "artifact"];
const BUILTIN: View[] = ["flow", "tree", "extra"];

// ---- プラグイン（名乗りの ui.plugin。core/plugin.ts） ----
// プラグインの依頼では、図はプラグインが iframe の中で描く。画面は図のボタン（プラグインが名乗った図）とパネルのタブを出し、
// イベントを渡す。ctx.view は "plugin"（ctx.pluginView がプラグインの図の id）か "panel"
const plugins: Record<string, PluginHost> = {};
const handlers: PluginHandlers = {
  ready: (p) => { if (ctx.plugin !== p) return; showViewButtons(); showPanelTabs(); if (ctx.view === "plugin") p.post({ type: "view", id: ctx.pluginView }); },
  status: (text) => now(text),
  file: (name) => chatFile(name),
  scope: (id) => { if (!ctx.tasks) return; follow = false; if (id !== ctx.scope) rescope(id); else showCrumbs(); },
  details: (title, md, kv) => showDetails({ title, kv: kv.map(([k, v]) => [k, esc(v)]), note: md ? esc(md).replace(/\n/g, "<br>") : "" }),
};
function pluginFor(id: string): PluginHost | null {
  if (!pluginOf(id, ctx.AGENTS)) return null;
  if (!plugins[id]) {
    const m: Partial<AgentInfo> = ctx.AGENTS[id] || {};
    // プラグインに渡す名乗りは、図に要るものだけ（エージェントの URL などは渡さない）
    const agent = { id, name: m.name || id, version: m.version || "", levels: m.levels, capabilities: m.capabilities,
      extensions: runExtensions(id), graph: m.graph ?? null, panels: m.panels || [], ui: m.ui || {} };
    plugins[id] = new PluginHost(agent as AgentInfo, $("flow"), handlers);
  }
  return plugins[id];
}
// 図の中身のない、プラグインの図の代わり（画面の描き直し・カメラは何もしない）
const pluginStage = (el: HTMLElement) => ({ el, static: true, on() {}, snap() {}, isEmpty: () => false, draw() {}, layout() {}, bounds: () => null, busy: () => false });
// 図のボタン: 共通の図（流れの図・木・拡張の 3 つ目）か、プラグインが名乗った図
function showViewButtons(): void {
  const plug: PluginHost | null = ctx.plugin;
  document.querySelectorAll<HTMLElement>('[data-view="flow"], [data-view="tree"]').forEach((b) => { b.hidden = !!plug; });
  if (plug) document.querySelector<HTMLElement>('[data-view="extra"]')!.hidden = true;
  const box = $("pluginViews"); box.hidden = !plug;
  box.innerHTML = plug ? plug.views.map((v) => `<button type="button" data-pview="${esc(v.id)}" title="${esc(v.title || "")}" aria-pressed="${ctx.view === "plugin" && ctx.pluginView === v.id}">${esc(v.label)}</button>`).join("") : "";
}
$("pluginViews").addEventListener("click", (ev) => {
  const b = (ev.target as Element).closest<HTMLElement>("[data-pview]"); if (b) setView("plugin", b.dataset.pview);
});

function buildViews(forget = false): void {
  tree.reset(); resetExtensions();
  const plug = ctx.plugin = pluginFor(ctx.runAgent);
  ctx.panels = new PanelsView($("panels"), ctx.AGENTS[ctx.runAgent]?.panels || [], showPanelTabs);
  setCite(plug ? (n: number) => { if (ctx.view !== "plugin") setView("plugin"); plug.post({ type: "cite", n }); } : null);
  if (plug) {
    ctx.flow = pluginStage(plug.frame); ctx.extra = null;
    if (BUILTIN.includes(ctx.view)) { ctx.pluginView = ctx.view; ctx.view = "plugin"; }   // 前の依頼で見ていた図を続けて出す
    ctx.pluginView ||= "flow";
    plug.post({ type: "reset", run: ctx.runId, replay: ctx.replay, tasks: ctx.tasks, scope: ctx.scope, forget });
  } else {
    if (ctx.view === "plugin") ctx.view = BUILTIN.includes(ctx.pluginView) ? ctx.pluginView : "flow";
    const Flow = overview() ? layoutFor("overview") || TaskGraphFlow : layoutFor("flow") || GraphFlow;
    const Extra = layoutFor("extra"), btn = document.querySelector<HTMLElement>('[data-view="extra"]')!;
    ctx.flow = new Flow(ctx.runAgent);
    ctx.extra = Extra ? new Extra(ctx.runAgent) : null;
    btn.hidden = !Extra;
    if (Extra) [btn.textContent, btn.title] = active().find((x) => x.layouts.extra)?.extraLabel || [t("views.other"), ""];
    else if (ctx.view === "extra") setView("flow");                   // 前に開いた依頼で 3 つ目の図を見ていた
  }
  showViewButtons(); showPanelTabs();
  if (ctx.view === "panel" && ctx.panels.isEmpty()) setView(plug ? "plugin" : "flow");
}
// パネルのタブ（エージェントが送ったパネルの数だけ）
function showPanelTabs(): void {
  if (!ctx.panels) return;
  const owned = new Set([...ownedPanels(), ...(ctx.plugin?.panels || [])]);   // 拡張・プラグインが自分の図で描くもの
  $("panelTabs").innerHTML = ctx.panels.tabs().filter((p: { id: string }) => !owned.has(p.id)).map((p: { id: string; title: string }) => `<button type="button" data-panel="${esc(p.id)}" aria-pressed="${ctx.view === "panel" && ctx.panels.current === p.id}">${esc(p.title)}</button>`).join("");
}
$("panelTabs").addEventListener("click", (ev) => {
  const b = (ev.target as Element).closest<HTMLElement>("[data-panel]"); if (!b) return;
  ctx.panels.select(b.dataset.panel!); setView("panel");
});
function reset() {
  runEvents = []; ctx.tasks = false; ctx.scope = "all"; follow = false;
  forgetRun(); buildViews(true); showCrumbs(); showCanvas();
  closeDetails(); $("flowEmpty").hidden = !!ctx.plugin && ctx.view === "plugin";
  resetCamera(); useView(activeView()); wake(1);
}
function showCanvas(): void {
  $("graph").hidden = ctx.view !== "flow"; $("qtree").hidden = ctx.view !== "extra"; tree.el.hidden = ctx.view !== "tree";
  Object.values(plugins).forEach((p) => { p.frame.hidden = p !== ctx.plugin || ctx.view !== "plugin"; });
  $("panels").hidden = ctx.view !== "panel";
  document.querySelector<HTMLElement>(".hud-right")!.hidden = ctx.view === "panel" || ctx.view === "plugin";   // プラグインは自分の拡大・縮小を持つ
}
function setView(v: View, pluginView?: string): void {
  if (pluginView) ctx.pluginView = pluginView;
  ctx.view = v;
  showCanvas();
  activeView().snap();
  $("flowEmpty").hidden = !activeView().isEmpty();
  document.querySelectorAll<HTMLElement>("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v)));
  showViewButtons(); showPanelTabs();
  if (v === "plugin") ctx.plugin?.post({ type: "view", id: ctx.pluginView });
  useView(activeView()); fitMode(true); fitTarget(true);   // 切り替えたら、カメラもすぐ全体に合わせる
  wake();
}
document.querySelectorAll<HTMLElement>("[data-view]").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view as View)));
// 見ている図へ配る
function feed(e: UIEvent): void {
  if (PANEL_TYPES.includes(e.type)) { ctx.panels.on(e); if (ctx.view === "panel") $("flowEmpty").hidden = true; return; }
  if (ctx.plugin) { ctx.plugin.feed(e, ctx.instant); return; }       // 図はプラグインが描く
  const x = present(e);
  dispatchViews(x); ctx.flow.on(x); ctx.extra?.on(e);
}
function rescope(scope: string): void {
  ctx.scope = scope;
  const was = ctx.instant;
  ctx.instant = true;
  buildViews(); runEvents.filter(inScope).forEach(feed);
  showCanvas(); activeView().snap();
  ctx.instant = was;
  closeDetails(); showCrumbs(); setView(ctx.view);
}
// 作業の一覧（道しるべと、前後の作業へ移るボタン）
const taskList = () => runEvents.filter((e) => e.type === "task.created").map((e) => ({ id: e.task_id || "", title: String(e.title || e.task_id) }));
function showCrumbs(): void {
  const box = $("crumbs"); box.hidden = !ctx.tasks;
  if (!ctx.tasks) return;
  const list = [...new Map(taskList().map((t) => [t.id, t])).values()], i = list.findIndex((t) => t.id === ctx.scope);
  box.innerHTML = `<button type="button" data-scope="all" aria-pressed="${ctx.scope === "all"}" title="${esc(t("scope.allTitle"))}">${esc(t("scope.all"))}</button>`
    + (i >= 0 ? `<span class="sep">›</span><button type="button" data-scope="${esc(list[(i - 1 + list.length) % list.length].id)}" aria-label="${esc(t("scope.prev"))}">◀</button>`
      + `<span class="here" title="${esc(list[i].title)}">${i + 1}/${list.length} ${esc(list[i].title)}</span>`
      + `<button type="button" data-scope="${esc(list[(i + 1) % list.length].id)}" aria-label="${esc(t("scope.next"))}">▶</button>` : "")
    + `<button type="button" id="followBtn" aria-pressed="${follow}" title="${esc(t("scope.followTitle"))}">${esc(t("scope.follow"))}</button>`;
}
// 範囲を替える操作: 道しるべ・詳細の欄の「この作業の中を見る」（data-scope）と、図の作業を二度押す（scope の合図）
document.addEventListener("click", (ev) => {
  const el = (ev.target as Element).closest?.<HTMLElement>("[data-scope], #followBtn"); if (!el || !ctx.tasks) return;
  if (el.id === "followBtn") { follow = !follow; showCrumbs(); }
  else { follow = false; if (el.dataset.scope !== ctx.scope) rescope(el.dataset.scope!); else showCrumbs(); }
});
window.addEventListener("scope", (ev) => { if (ctx.tasks) rescope((ev as CustomEvent<string>).detail); });

function handle(e: UIEvent): void {
  runEvents.push(e);
  dispatchTrack(e); dispatchChat(e); ctx.plugin?.event(e);          // プラグインには、見ている範囲によらずすべてのイベント
  if (e.type === "task.created" && !ctx.tasks) { ctx.tasks = true; rescope("all"); }      // 作業に分かれた: 全体の図に替える
  else {
    if (inScope(e)) feed(e);
    if (e.type === "task.created") showCrumbs();
    if (follow && e.type === "task.start" && e.task_id && e.task_id !== ctx.scope) rescope(e.task_id);
  }
  wake();
  // ライブの調査が答えを待つ・終わる・止まったら、画面が後ろにあれば OS の通知で知らせる（設定の「表示」で入れたとき）
  if (!ctx.replay) notifyFor(e, ctx.runId, (ctx.runId && RUNS[ctx.runId]?.request) || "");
}

// ---- 調査の開始・答え・一覧 ----
// liveState（動いている調査の状態: running / paused / ""）と waitingRun（答えを待っている依頼）は、ストアの写し
let source: EventSource | null = null, waitingRun: string | null = null, liveState = "";
function showComposer() {
  $("composer").classList.toggle("answer", !!waitingRun);
  $<HTMLTextAreaElement>("input").placeholder = waitingRun ? t("composer.answerPlaceholder")
    : ctx.AGENTS[ctx.runId ? ctx.runAgent : ctx.agentId]?.ui?.placeholder || t("composer.placeholder");
}
// 調査が動いている間（再生中も）は、作業記録の上のボタンで一時停止・再開（止めるだけのエージェントは「止める」）
function busy() { return !waitingRun && (ctx.replay ? queue.length > 0 || !!source : liveState !== ""); }
function paused() { return ctx.replay ? !playing : liveState === "paused"; }
function updateSend() {
  const stop = busy(), p = paused(), canPause = ctx.replay || caps(ctx.runAgent).includes("pause");
  const ctl = $("runCtl");
  ctl.hidden = !stop;
  ctl.textContent = !canPause ? t("run.stop") : p ? t(ctx.replay ? "replay.resume" : "run.resume") : t(ctx.replay ? "replay.pause" : "run.pause");
  ctl.classList.toggle("on", stop && p);
  // ライブの調査が動いている間は、新しい依頼を送らない（答え待ちのときは答えを送る）
  const b = $<HTMLButtonElement>("sendBtn"), liveBusy = stop && !ctx.replay;
  b.disabled = liveBusy;
  b.title = t(liveBusy ? "composer.busy" : waitingRun ? "composer.sendAnswer" : "composer.send");
  b.setAttribute("aria-label", b.title);
}
async function togglePause() {
  if (ctx.replay) { playing = !playing; updateSend(); now(t(playing ? "replay.playing" : "replay.paused")); return; }
  const action = !caps(ctx.runAgent).includes("pause") ? "cancel" : liveState === "paused" ? "resume" : "pause";
  try { await api(`/api/runs/${ctx.runId}/${action}`, {}); }
  catch (err) { chatAgent(`<p>${esc(t(action === "resume" ? "run.resumeFailed" : "run.stopFailed"))}: ${esc((err as Error).message)}</p>`); }
}
$("runCtl").addEventListener("click", togglePause);
$("composer").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (busy() && !ctx.replay) return;
  const text = input.value.trim(); if (!text) return;
  if (waitingRun) {
    input.value = ""; growInput();
    sendAnswer(text).catch((err) => chatAgent(`<p>${esc(t("run.answerFailed"))}: ${esc((err as Error).message)}</p>`));
    return;
  }
  const body = requestBody(), files = attachedIds();
  const problem = attachProblem(body.agent);
  if (problem) { chatAgent(`<p>${esc(problem)}</p>`); return; }
  // ファイルの中身が外部の会社のモデルに渡る依頼は、送る前に確かめる（仕様書 13 章 D-2）
  if (files.length && summary()?.external
    && !window.confirm(t("run.confirmExternalFiles"))) return;
  try {
    const r = await api("/api/runs", { request: text, ...body, ...(files.length ? { files } : {}) });
    input.value = ""; growInput(); clearAttachments();
    consumeOneTime();                                  // 「この依頼だけ」は次の依頼に持ち越さない
    open(r.id, true, r.agent, r.models, r.settings || body.settings); refreshRuns();
  } catch (err) { chatAgent(`<p>${esc(t("run.startFailed"))}: ${esc((err as Error).message)}</p>`); }   // 送れなければ、入力した文は残す
});
function newRun() {
  openSeq++; closeSource(); ctx.runId = null; ctx.runAgent = ctx.agentId; reset(); setLayout(ctx.agentId); resetChat(); setEmpty(true);
  ctx.replay = false; setLive(""); showMode(); waitAnswer(false); openRunId.set(null); $("input").focus();
}
$("newBtn").addEventListener("click", () => { closeSide(); newRun(); });
// 履歴: 広い画面では列を出す・隠す。狭い画面（列にしない幅）では、チャットの上に重ねて開く
const narrow = () => window.matchMedia("(max-width: 1180px)").matches;
const closeSide = () => appEl().classList.remove("sideopen");
$("runsBtn").addEventListener("click", () => {
  const app = appEl();
  if (narrow()) app.classList.toggle("sideopen");
  else { app.classList.toggle("noside"); setTimeout(() => { fitMode(true); relayout(); }, 50); }
});
$("scrim").addEventListener("click", closeSide);
document.addEventListener("keydown", (ev) => { if (ev.key !== "Escape" || panelOpen()) return;
  const inner = ctx.tasks && ctx.scope !== "all" && !appEl().classList.contains("sideopen");
  closeSide(); runMenu.set(null);
  if (inner) rescope("all");                         // 作業の中の図から、全体の図へ戻る
});

// 入力欄: Enter で送る（Shift+Enter は改行。日本語の変換を確定する Enter では送らない）。行が増えたら高さを伸ばす
const input = $<HTMLTextAreaElement>("input");
function growInput() { input.style.height = "auto"; input.style.height = Math.min(180, input.scrollHeight) + "px"; }
input.addEventListener("input", growInput);
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); $<HTMLFormElement>("composer").requestSubmit(); }
});

setInterval(() => loadAgentStatus(), 30000);
setInterval(loadModels, 60000);

// 依頼で使ったモデル・設定・費用を、チャットの頭に小さく出す（押すと履歴の詳細。描くのは ChatLog）
let meta = { assigned: "", priced: false };
function showRunMeta(id: string, models?: Record<string, string>, settings?: SettingsValues): void {
  const m = modelMeta(models), s = settingsMeta(ctx.runAgent, settings);
  meta = { assigned: m?.text || "", priced: !!m?.priced };
  runMeta.set({ agent: ctx.AGENTS[ctx.runAgent]?.name || "", models: m?.text || "", modelsTitle: "", settings: s, cost: "" });   // モデルの一覧が後から届いたら、作り直す
  if (m) showRunCost(id);
}
// 窓口が数えた、この調査の費用と応答したモデル。応答したモデルが分かれば、割り当ての表示をそれに置き換える
// （割り当ては title に残す）。分からない（窓口を通していない古い記録など）ときは、割り当てのまま
async function showRunCost(id: string): Promise<void> {
  try {
    const u = await api(`/api/runs/${encodeURIComponent(id)}/usage`);
    if (id !== ctx.runId) return;
    const a = answeredMeta(u.answered);
    runMeta.update((cur) => cur && {
      ...cur,
      ...(a && cur.models ? { models: a.text, modelsTitle: `${a.title}\n${meta.assigned}` } : {}),
      cost: meta.priced ? t("run.cost", { usd: fmtUsd(u.usd || 0) }) + (u.limit_usd ? t("run.costLimit", { usd: fmtUsd(u.limit_usd) }) : "") : "",
    });
  } catch (err) { /* 費用を読めなくても、調査の表示は続ける */ }
}

// 再生: 終わった調査は、記録の時刻どおりに（速さを掛けて）流す。動いている調査は届いたらすぐ描く
let RUNS: Record<string, RunSummary> = {};   // 一覧の依頼（id → 要約。使ったモデル・設定を出すため）
let queue: UIEvent[] = [], clock = 0, speed = 8, playing = true, lastTs: number | null = null, stopAt = Infinity, openSeq = 0, skipped = 0, lastSeen = 0;
// ライブか履歴の再生か。再生は実際の速さと、飛ばした無イベントの時間も出す
function showMode(text?: string): void { $("modeBadge").textContent = text ?? (ctx.replay
  ? (speed === 0 ? t("mode.replayInstant") : t("mode.replaySpeed", { speed })) + (skipped ? t("mode.skipped", { seconds: Math.round(skipped) }) : "")
  : ctx.runId ? t("mode.live") : ""); }
function closeSource() { if (source) { source.close(); source = null; } queue = []; }
async function open(id: string, live: boolean, agent?: string, models?: Record<string, string>, settings?: SettingsValues): Promise<void> {
  const seq = ++openSeq;
  closeSource();
  const agentId = agent || RUNS[id]?.agent || defaultAgent;
  await Promise.resolve();
  if (seq !== openSeq) return;                    // 待っている間に別の依頼を開いた
  ctx.runId = id; ctx.runAgent = agentId; reset(); setLayout(agentId); resetChat();
  if (!attachedIds().length) followAgent(agentId);      // 頭の切り替えを、開いた依頼のエージェントに合わせる
  showRunMeta(id, models || RUNS[id]?.models, settings || RUNS[id]?.settings);
  ctx.replay = !live; clock = 0; playing = true; skipped = 0; lastSeen = Date.now();
  setLive(live ? "running" : ""); showMode();
  waitAnswer(false); openRunId.set(id);
  source = new EventSource(withKey(`/api/runs/${encodeURIComponent(id)}/events`));
  source.onmessage = (m) => { lastSeen = Date.now(); const e = norm(JSON.parse(m.data)); if (ctx.replay) queue.push(e); else handle(e); };
  // 通信が切れて実行の状況を確かめられないときは、最後に受け取った時刻を出す（EventSource はつなぎ直す）
  source.onerror = () => { if (!ctx.replay && source) showMode(t("mode.disconnected", { time: new Date(lastSeen).toLocaleTimeString(locale()) })); };
  source.onopen = () => showMode();
  source.addEventListener("end", () => { if (source) { source.close(); source = null; } updateSend(); if (ctx.runId === id) showRunCost(id); });   // 終わったら、応答したモデルと費用を読み直す
  source.addEventListener("missing", () => { if (source) { source.close(); source = null; } chatAgent(`<p>${esc(t("run.missing"))}</p>`); });
}
// イベントの時刻（依頼の開始からの秒。届いた封筒には必ずある）
const at = (e: UIEvent): number => e.t ?? 0;
function frame(ts: number): void {
  if (lastTs === null) lastTs = ts;
  const dt = Math.min(0.1, (ts - lastTs) / 1000); lastTs = ts;
  if (ctx.replay && playing && queue.length) {
    if (speed === 0) { ctx.instant = true; while (queue.length && at(queue[0]) <= stopAt) handle(queue.shift()!); tree.layout(); ctx.flow.layout(); ctx.extra?.layout(); ctx.instant = false; }
    else {
      clock += dt * speed;
      if (at(queue[0]) - clock > 20) { skipped += at(queue[0]) - clock; clock = at(queue[0]); showMode(); }   // 利用者の答えを待った時間などの長い空白は飛ばす
      while (queue.length && at(queue[0]) <= clock) handle(queue.shift()!);
    }
    if (!queue.length && !source) updateSend();   // 再生し終えたら、送信ボタンに戻す
  }
  // 何も起きていない画面では描き直しを休む（前は再生が終わっても毎フレーム、線の計算と SVG の書き直しをしていた）
  if (performance.now() < ctx.awakeUntil || ctx.flow?.busy?.() || ctx.extra?.busy?.() || (ctx.replay && playing && queue.length)) {
    activeView().draw(dt);
    stepCamera(dt);
    ctx.frames.drawn++;
  } else ctx.frames.idle++;
  requestAnimationFrame(frame);
}

// ---- 履歴の一覧（components/history/。各行の「…」: 詳細・削除） ----
const LIVE = ["running", "waiting", "paused"];
async function deleteRun(r: RunSummary, btn: HTMLElement): Promise<void> {
  const ok = window.confirm(t("run.confirmDelete", { name: r.request || r.id }));
  if (!ok) { btn.focus(); return; }
  try {
    await api(`/api/runs/${encodeURIComponent(r.id)}`, undefined, "DELETE");
    if (ctx.runId === r.id) newRun();        // 開いていた履歴なら、購読と再生を閉じて新しい調査に戻る
    await refreshRuns();
  } catch (err) { window.alert(t("run.deleteFailed", { error: (err as Error).message })); }
}

// 同じ依頼を、もう一方のエージェント（V1.0 ⇄ V2.0）で調べ直す（比べるため。docs/research_agent_v2_spec.md 8.0）。
// 依頼の文と、元の依頼で変えた設定のうち相手の名乗りにあるものを送る。モデルは相手の既定に任せる
async function rerun(r: RunSummary, agent: string): Promise<void> {
  if (liveState !== "" || waitingRun) { chatAgent(`<p>${esc(t("rerun.notYet"))}</p>`); return; }
  if (r.files?.length) { chatAgent(`<p>${esc(t("rerun.files"))}</p>`); return; }
  const settings = rerunSettings(r, agent);
  try {
    const res = await api("/api/runs", { request: r.request, agent, settings, models: {} });
    open(res.id, true, res.agent, res.models, res.settings || settings); refreshRuns();
  } catch (err) { chatAgent(`<p>${esc(t("rerun.failed"))}: ${esc((err as Error).message)}</p>`); }
}

// ---- ペインの幅（ドラッグ・矢印キー）と狭い画面の切り替え ----
function relayout(snap = false) {
  tree.layout(); ctx.flow?.layout(); ctx.extra?.layout();
  if (snap) { fitTarget(true); }                  // 隠れていた作業記録を出したときは、今の大きさに合わせ直す
  wake();
}
initLayout((snap) => relayout(snap));

window.addEventListener("resize", () => relayout());
(window as any).agentUiFrames = ctx.frames;   // 描いた・休んだフレームの数（ブラウザで確かめるため）

// ストアを読む（ここで購読するのは、上の変数がすべて用意できてから呼ばれるようにするため）
liveStore.subscribe((l) => { liveState = l.state; waitingRun = l.waitingRun; showComposer(); updateSend(); });
runsById.subscribe((v) => { RUNS = v; });
// モデルの一覧が後から届いたら、開いている調査の頭（使ったモデル・費用）を作り直す
catalog.subscribe(() => { if (ctx.runId && RUNS[ctx.runId]) showRunMeta(ctx.runId, RUNS[ctx.runId].models, RUNS[ctx.runId].settings); });

mount(SettingsPanel, { target: $("settingsRoot") });
mount(UpdateNotice, { target: $("updateRoot") });
mount(KeyDialog, { target: $("updateRoot") });
mount(ConnectDialog, { target: $("updateRoot") });   // デスクトップアプリのつなぐ先   // ゲートウェイが鍵を求めたら出す
// Service Worker（PWA）。HTTPS か localhost でないと登録できない（そのときは普通のページとして動く）。
// デスクトップアプリは画面をアプリの中に持つので、Service Worker を使わない
if (!DESKTOP) { const applyUpdate = registerSW({ onNeedRefresh: () => update.set({ ready: true, apply: () => applyUpdate(true) }) }); }
mount(RunList, { target: $("runs"), props: { onOpen: (r) => { closeSide(); open(r.id, LIVE.includes(r.status), r.agent); } } });
mount(RunMenu, { target: $("runMenuRoot"), props: {
  onDetail: (r, anchor) => { closeSide(); openPanel("run", anchor, r); },
  onDelete: (r, anchor) => deleteRun(r, anchor),
  onRerun: (r, agent) => { closeSide(); rerun(r, agent); },
} });
mount(AgentSwitch, { target: $("agentSwitchRoot") });
mount(Attachments, { target: $("attachRoot"), props: { pane: $("chatpane") } });
mount(Recent, { target: $("examples"), props: { onPick: (q) => { input.value = q; growInput(); input.focus(); } } });
mount(ChatLog, { target: $("chat"), props: { onMeta: (btn) => { const r = ctx.runId ? RUNS[ctx.runId] : undefined; if (r) openPanel("run", btn, r); } } });
reset(); requestAnimationFrame(frame);
const params = new URLSearchParams(location.search);
if (params.has("speed")) speed = +(params.get("speed") || 0);   // 再生の速さ（0 = すぐ全部を出す。確認用）
if (params.has("at")) stopAt = +(params.get("at") || 0);   // この時刻（秒）の状態で止める
const ready = Promise.all([loadAgents(), refreshRuns()]);
const first = params.get("run");
ready.then(() => {
  const panelTab = params.get("panel") as "agent" | "models" | "keys" | "status" | "display" | null;
  if (panelTab && ["agent", "models", "keys", "status", "display"].includes(panelTab)) openPanel(panelTab);   // 確認用: 開いた状態で出す
  if (!first) return;
  const r = RUNS[first];
  open(first, !!r && LIVE.includes(r.status), r?.agent, r?.models, r?.settings);
});
