// コードのプラグイン（docs/oss_webui_design.md 5.3。型は plugin-api/index.ts）。
// 名乗りに ui.plugin があるエージェントの依頼では、右の欄の図をプラグインが描く。プラグインは sandbox の iframe
// （allow-scripts と allow-popups だけ。同じ出どころにしないので、画面の鍵・保存した値・ほかの依頼は読めない）で動き、
// やり取りは postMessage だけ。iframe はエージェントごとに 1 つ作り、依頼を開き直しても使い回す
import { api, store } from "./api.ts";
import { lang } from "../i18n/index.ts";
import type { AgentInfo, UIEvent } from "../types/api.ts";
import type { HostMessage, PluginAgent, PluginMessage, PluginView } from "../../plugin-api/index.ts";

type Item = Extract<HostMessage, { type: "batch" }>["items"][number];
export interface PluginHandlers {
  ready(p: PluginHost): void;
  status(text: string): void;
  file(name: string): void;
  scope(id: string): void;
  details(title: string, markdown: string, kv: [string, string][]): void;
}

// 画面の鍵の代わりに渡す、アイコンと画像だけに使える鍵（ゲートウェイが作る。鍵を求めないゲートウェイでは空）
let assetKey: Promise<string> | null = null;
const getAssetKey = () => (assetKey ||= api<{ key: string }>("/api/plugins/asset-key").then((r) => r.key || "").catch(() => ""));

/** エージェントの名乗りのプラグイン（つながらないときは、前に名乗ったもの） */
export function pluginOf(id: string, agents: Record<string, AgentInfo>): string {
  const m = agents[id];
  if (m && m.ok !== false) return typeof m.ui?.plugin === "string" ? m.ui.plugin : "";
  return store.get<string>("plug:" + id, "") || "";
}
export function rememberPlugins(list: AgentInfo[]): void {
  list.filter((a) => a.ok).forEach((a) => store.set("plug:" + a.id, typeof a.ui?.plugin === "string" ? a.ui.plugin : ""));
}

export class PluginHost {
  readonly frame: HTMLIFrameElement;
  views: PluginView[] = [];
  panels: string[] = [];
  cite = false;
  private ready = false;
  private out: HostMessage[] = [];
  private items: Item[] | null = null;
  private scheduled = false;
  private readonly onMessage: (ev: MessageEvent) => void;
  readonly agent: AgentInfo;
  private readonly on: PluginHandlers;

  constructor(agent: AgentInfo, parent: HTMLElement, on: PluginHandlers) {
    this.agent = agent; this.on = on;
    const f = this.frame = document.createElement("iframe");
    f.className = "plugin"; f.title = agent.name || agent.id; f.hidden = true;
    f.setAttribute("sandbox", "allow-scripts allow-popups allow-popups-to-escape-sandbox");
    f.src = `${import.meta.env.BASE_URL}plugin-frame.html#agent=${encodeURIComponent(agent.id)}&lang=${lang()}`;
    parent.appendChild(f);
    this.onMessage = (ev) => { if (ev.source === f.contentWindow && ev.data && typeof ev.data.type === "string") this.receive(ev.data as PluginMessage); };
    window.addEventListener("message", this.onMessage);
  }
  private async receive(m: PluginMessage): Promise<void> {
    switch (m.type) {
      case "hello":     // プラグインが読み込まれた（ここから受け取れる）
        this.frame.contentWindow?.postMessage({ type: "init", agent: this.agent as unknown as PluginAgent, lang: lang(), theme: "", assetKey: await getAssetKey() } satisfies HostMessage, "*");
        return;
      case "ready":
        this.views = Array.isArray(m.views) ? m.views.filter((v) => v && typeof v.id === "string").map((v) => ({ id: v.id, label: String(v.label || v.id), title: v.title ? String(v.title) : "" })) : [];
        this.panels = Array.isArray(m.panels) ? m.panels.map(String) : [];
        this.cite = !!m.cite; this.ready = true;
        this.flush(); this.on.ready(this);
        return;
      case "status": this.on.status(String(m.text || "")); return;
      case "file": this.on.file(String(m.name || "")); return;
      case "scope": this.on.scope(String(m.id || "all")); return;
      case "details": this.on.details(String(m.title || ""), String(m.markdown || ""), Array.isArray(m.kv) ? m.kv.map(([k, v]) => [String(k), String(v)]) : []); return;
    }
  }
  /** 送る（読み込まれる前のものは、読み込まれてから順に送る）。イベントはまとめて 1 通にする */
  post(m: HostMessage): void { this.closeBatch(); this.out.push(m); this.schedule(); }
  event(e: UIEvent): void { this.item({ type: "event", e }); }
  feed(e: UIEvent, instant: boolean): void { this.item({ type: "feed", e, instant }); }
  private item(i: Item): void {
    if (!this.items) { this.items = []; this.out.push({ type: "batch", items: this.items }); }
    this.items.push(i); this.schedule();
  }
  private closeBatch(): void { this.items = null; }
  private schedule(): void {
    if (this.scheduled) return;
    this.scheduled = true;
    queueMicrotask(() => { this.scheduled = false; this.flush(); });
  }
  private flush(): void {
    if (!this.ready || !this.frame.contentWindow) return;
    const out = this.out; this.out = []; this.closeBatch();
    out.forEach((m) => this.frame.contentWindow!.postMessage(m, "*"));
  }
  destroy(): void { window.removeEventListener("message", this.onMessage); this.frame.remove(); }
}
