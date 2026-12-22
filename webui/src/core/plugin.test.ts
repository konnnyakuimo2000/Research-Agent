// プラグインの橋渡し（core/plugin.ts）: sandbox の iframe、hello → init → ready の順、読み込まれる前のものを順に送る、
// イベントはまとめて 1 通、ほかの窓からのメッセージは受けない
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PluginHost, pluginOf } from "./plugin.ts";
import type { AgentInfo } from "../types/api.ts";

const AGENT = { id: "research", name: "Research", ok: true, extensions: ["research/v1"], ui: { plugin: "/agent/v1/ui/plugin.js" } } as unknown as AgentInfo;
const tick = () => new Promise((r) => setTimeout(r, 0));
let host: PluginHost, sent: any[], on: Record<string, ReturnType<typeof vi.fn>>;

function fromPlugin(data: unknown, source: unknown = host.frame.contentWindow) {
  window.dispatchEvent(new MessageEvent("message", { data, source: source as Window }));
}

beforeEach(() => {
  document.body.innerHTML = `<div id="flow"></div>`;
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ key: "asset-123" }), { status: 200 })));
  on = { ready: vi.fn(), status: vi.fn(), file: vi.fn(), scope: vi.fn(), details: vi.fn() };
  host = new PluginHost(AGENT, document.getElementById("flow")!, on as any);
  sent = [];
  vi.spyOn(host.frame.contentWindow!, "postMessage").mockImplementation((m: unknown) => { sent.push(m); });
});
afterEach(() => { host.destroy(); vi.unstubAllGlobals(); });

describe("プラグインの橋渡し", () => {
  it("同じ出どころにしない sandbox の iframe で、エージェントと言語を URL で渡す", () => {
    expect(host.frame.getAttribute("sandbox")).toBe("allow-scripts allow-popups allow-popups-to-escape-sandbox");
    expect(host.frame.getAttribute("sandbox")).not.toContain("allow-same-origin");
    expect(host.frame.src).toMatch(/plugin-frame\.html#agent=research&lang=(en|ja)$/);
  });

  it("hello に init（アイコンと画像の鍵）で答え、ready の後に、待たせていたものを順に送る。イベントは 1 通にまとめる", async () => {
    host.post({ type: "reset", run: "r1", replay: true, tasks: false, scope: "all", forget: true });
    host.event({ type: "run.start" }); host.feed({ type: "run.start" }, true); host.event({ type: "step.start" });
    await tick();
    expect(sent).toEqual([]);                               // まだ読み込まれていない
    fromPlugin({ type: "hello" }); await tick(); await tick();
    expect(sent[0]).toMatchObject({ type: "init", agent: { id: "research" }, assetKey: "asset-123" });
    fromPlugin({ type: "ready", views: [{ id: "flow", label: "Flow" }, { id: 3 }], panels: ["plan"], cite: true });
    await tick();
    expect(sent.slice(1).map((m) => m.type)).toEqual(["reset", "batch"]);
    expect(sent[2].items).toEqual([{ type: "event", e: { type: "run.start" } }, { type: "feed", e: { type: "run.start" }, instant: true }, { type: "event", e: { type: "step.start" } }]);
    expect(host.views).toEqual([{ id: "flow", label: "Flow", title: "" }]);   // 形の違う図は捨てる
    expect(host.panels).toEqual(["plan"]);
    expect(on.ready).toHaveBeenCalledWith(host);
    // 読み込まれた後も、間に挟んだ知らせの順を保つ
    sent = [];
    host.event({ type: "a" }); host.post({ type: "view", id: "tree" }); host.event({ type: "b" });
    await tick();
    expect(sent.map((m) => m.type)).toEqual(["batch", "view", "batch"]);
  });

  it("プラグインからの知らせを画面へ渡す。ほかの窓からのものは受けない", () => {
    fromPlugin({ type: "status", text: "ページを読んでいる" });
    fromPlugin({ type: "file", name: "a.pdf" });
    fromPlugin({ type: "scope", id: "t2" });
    fromPlugin({ type: "details", title: "x", markdown: "m", kv: [["k", 1]] });
    fromPlugin({ type: "status", text: "偽物" }, window);
    expect(on.status).toHaveBeenCalledTimes(1);
    expect(on.status).toHaveBeenCalledWith("ページを読んでいる");
    expect(on.file).toHaveBeenCalledWith("a.pdf");
    expect(on.scope).toHaveBeenCalledWith("t2");
    expect(on.details).toHaveBeenCalledWith("x", "m", [["k", "1"]]);
  });

  it("名乗りの ui.plugin。つながらないエージェントは、前に名乗ったもの", () => {
    expect(pluginOf("research", { research: AGENT })).toBe("/agent/v1/ui/plugin.js");
    expect(pluginOf("chat", { chat: { ...AGENT, ui: {} } })).toBe("");
    localStorage.setItem("plug:old", JSON.stringify("/agent/v1/ui/plugin.js"));
    expect(pluginOf("old", { old: { ...AGENT, ok: false } })).toBe("/agent/v1/ui/plugin.js");
  });
});
