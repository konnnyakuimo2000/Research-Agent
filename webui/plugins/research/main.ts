// 調査エージェント（V1.0・V2.0）の画面のプラグイン（docs/design/oss_webui_design.md 5.3）。
// 画面の sandbox の iframe で動き、右の欄の図（流れの図・判断ごとの木・問いの木）と詳細の欄を描く。
// 画面とのやり取りは plugin-api の postMessage だけ:
//   画面 → ここ: init（名乗り・言語・アイコンと画像の鍵）、reset（依頼を開いた・範囲を替えた）、batch（event = すべてのイベント、
//                feed = 見ている範囲のイベント）、view（図を替える）、cite（報告の出典番号を押した）
//   ここ → 画面: hello・ready（図の一覧・自分で描くパネル）、status・file（チャットの一行）、scope（作業の中を見る）
// 図の部品は共通の画面と同じもの（@ui/views など）を使うので、V1.0・V2.0 の画面は前と同じに見える
import { AGENT_ID } from "./dom.ts";
import { t } from "@ui/i18n/index.ts";
import { $ } from "@ui/core/util.ts";
import { useAssetKey } from "@ui/core/api.ts";
import { ctx, wake } from "@ui/core/ctx.ts";
import type { View } from "@ui/core/ctx.ts";
import { active, dispatchChat, dispatchTrack, dispatchViews, forgetRun, layoutFor, ownedPanels, present, resetExtensions } from "@ui/core/events.ts";
import { fitMode, fitTarget, resetCamera, stepCamera, useView } from "@ui/core/camera.ts";
import { tree } from "@ui/views/tree.ts";
import { GraphFlow, TaskGraphFlow } from "@ui/views/flow.ts";
import { closeDetails } from "@ui/panels/details.ts";
import type { UIEvent } from "@ui/types/api.ts";
import { listen, send } from "../../../vendor/agent-hub/plugin-api/index.ts";
import type { HostMessage, PluginView } from "../../../vendor/agent-hub/plugin-api/index.ts";
import "./research-v1/index.ts";
import "./research-v2/index.ts";

const overview = () => ctx.tasks && ctx.scope === "all";
const activeView = () => (ctx.view === "flow" ? ctx.flow : ctx.view === "extra" && ctx.extra ? ctx.extra : tree);

function buildViews(): void {
  tree.reset(); resetExtensions();
  const Flow = overview() ? layoutFor("overview") || TaskGraphFlow : layoutFor("flow") || GraphFlow;
  const Extra = layoutFor("extra");
  ctx.flow = new Flow(ctx.runAgent);
  ctx.extra = Extra ? new Extra(ctx.runAgent) : null;
  if (ctx.view === "extra" && !Extra) ctx.view = "flow";
}
function showCanvas(): void {
  $("graph").hidden = ctx.view !== "flow"; $("qtree").hidden = ctx.view !== "extra"; tree.el.hidden = ctx.view !== "tree";
}
function setView(v: View): void {
  ctx.view = v === "extra" && !ctx.extra ? "flow" : v;
  showCanvas();
  activeView().snap();
  $("flowEmpty").hidden = !activeView().isEmpty();
  useView(activeView()); fitMode(true); fitTarget(true);
  wake();
}
function views(): PluginView[] {
  const list: PluginView[] = [{ id: "flow", label: t("views.flow"), title: t("views.flowTitle") }, { id: "tree", label: t("views.tree"), title: t("views.treeTitle") }];
  const extra = active().find((x) => x.layouts.extra);
  if (extra) { const [label, title] = extra.extraLabel || [t("views.other"), ""]; list.push({ id: "extra", label, title }); }
  return list;
}

function feed(e: UIEvent): void {
  const x = present(e);
  dispatchViews(x); ctx.flow.on(x); ctx.extra?.on(e);
}
function receive(m: HostMessage): void {
  switch (m.type) {
    case "theme": document.documentElement.dataset.theme = m.theme; return;   // 画面と同じ色（ライト・ダーク）にする
    case "init":
      document.documentElement.dataset.theme = m.theme;
      ctx.AGENTS = { [m.agent.id]: { ...m.agent, ok: true } as never };
      ctx.runAgent = m.agent.id || AGENT_ID;
      useAssetKey(m.assetKey || "");
      buildViews(); setView("flow");
      send({ type: "ready", views: views(), panels: [...ownedPanels()], cite: active().some((x) => x.cite) });
      return;
    case "reset":
      ctx.runId = m.run; ctx.replay = m.replay; ctx.tasks = m.tasks; ctx.scope = m.scope;
      if (m.forget) forgetRun();
      buildViews(); closeDetails();
      if (m.forget) resetCamera();
      setView(ctx.view);
      return;
    case "batch": {
      let instant = false;
      for (const i of m.items) {
        const e = i.e as UIEvent;
        if (i.type === "event") { dispatchTrack(e); dispatchChat(e); continue; }
        const was = ctx.instant; ctx.instant = i.instant; instant ||= i.instant;
        feed(e);
        ctx.instant = was;
      }
      if (instant) { tree.layout(); ctx.flow.layout(); ctx.extra?.layout(); activeView().snap(); $("flowEmpty").hidden = !activeView().isEmpty(); fitTarget(true); }
      wake();
      return;
    }
    case "view": setView(m.id as View); return;
    case "cite": active().find((x) => x.cite)?.cite?.(m.n); wake(); return;
  }
}

// 作業の中を見る: 図の作業を二度押す（views が scope を知らせる）・詳細の欄の「この作業の中を見る」・Esc で全体へ
window.addEventListener("scope", (ev) => { if (ctx.tasks) send({ type: "scope", id: (ev as CustomEvent<string>).detail }); });
document.addEventListener("click", (ev) => {
  const el = (ev.target as Element).closest?.<HTMLElement>("[data-scope]");
  if (el && ctx.tasks) send({ type: "scope", id: el.dataset.scope! });
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && ctx.tasks && ctx.scope !== "all") { send({ type: "scope", id: "all" }); return; }
  // 作業の行（li。ボタンではない）は Enter・Space でも選べる
  const row = (ev.target as Element).closest?.<HTMLElement>("li[data-scope]");
  if (row && ctx.tasks && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); send({ type: "scope", id: row.dataset.scope! }); }
});
window.addEventListener("resize", () => { tree.layout(); ctx.flow?.layout(); ctx.extra?.layout(); wake(); });

// 毎フレーム: 動いている間だけ描き直す（画面の frame と同じ）
let last: number | null = null;
function frame(ts: number): void {
  requestAnimationFrame(frame);          // 先に次を頼む（描くところで投げても、止まらない）
  const dt = last === null ? 0 : Math.min(0.1, (ts - last) / 1000); last = ts;
  if (ctx.flow && (performance.now() < ctx.awakeUntil || ctx.flow.busy?.() || ctx.extra?.busy?.())) { activeView().draw(dt); stepCamera(dt); ctx.frames.drawn++; }   // init の前は図がない
  else ctx.frames.idle++;
}
requestAnimationFrame(frame);
(window as any).agentUiFrames = ctx.frames;   // 描いた・休んだフレームの数（テストで確かめる）

listen(receive);
send({ type: "hello" });
