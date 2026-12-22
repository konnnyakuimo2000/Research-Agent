// 添付（core/files.ts と Attachments.svelte）: 名乗りの files で出し分け、選んだらすぐ送り、使えないものは理由を出す
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import { get } from "svelte/store";
import Attachments from "./Attachments.svelte";
import { attach, attachProblem, attachedIds, attachments, clearAttachments, detach } from "../../core/files.ts";
import { fileUrl, host, icon, link } from "../../core/util.ts";
import { tier } from "../../extensions/research-v1/tier.ts";
import { renderReport } from "../../panels/chat.ts";
import { agents, live, prefs } from "../../stores/state.ts";

const FILES = { accept: ["text/csv"], max_bytes: 100, max_files: 2, max_total_bytes: 150 };
const info = (id: string, name: string) => ({ id, name, size: 10, pages: 2, warnings: [] });
const file = (name: string, size = 10) => new File(["a".repeat(size)], name);
let app: ReturnType<typeof mount>, calls: { url: string; init: RequestInit }[];
const pane = () => document.getElementById("pane")!;
const use = (agent: string) => { prefs.set({ saved: { agent, settings: { preset: "", values: {} }, models: { all: "", roles: {} } }, oneTime: null }); flushSync(); };

beforeEach(() => {
  document.body.innerHTML = `<div id="pane"><div id="root"></div></div>`;
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    const name = decodeURIComponent((init.headers as Record<string, string>)["X-File-Name"] || "");
    return name === "だめ.bin" ? { ok: false, status: 415, json: async () => ({ detail: "この形式には対応していません" }) }
      : { ok: true, status: 200, json: async () => info(String(calls.length).repeat(32), name) };
  }));
  agents.set({ v1: { id: "v1", name: "V1.0", levels: [0, 1] } as any, v2: { id: "v2", name: "V2.0", levels: [0, 1], files: FILES } as any });
  live.set({ state: "", waitingRun: null });
  clearAttachments(); use("v2");
  app = mount(Attachments, { target: document.getElementById("root")!, props: { pane: pane() } });
  flushSync();
});
afterEach(() => { unmount(app); vi.unstubAllGlobals(); });

describe("添付", () => {
  it("ファイルを受け付けるエージェントのときだけ、選ぶボタンを出す", () => {
    expect(pane().querySelector(".clipbtn")).not.toBeNull();
    use("v1");
    expect(pane().querySelector(".clipbtn")).toBeNull();
    use("v2"); live.set({ state: "", waitingRun: "r1" }); flushSync();
    expect(pane().querySelector(".clipbtn")).toBeNull();                 // 質問の答えにファイルは付けられない
  });

  it("選んだらすぐ送り、読み取りの結果を出す。外すとゲートウェイからも消す", async () => {
    const sent = attach([file("報告.csv")], "v2");
    expect(attachProblem("v2")).toContain("読み取っています");
    await sent; flushSync();
    expect(calls[0].url).toBe("/api/files?agent=v2");
    expect((calls[0].init.headers as any)["X-File-Name"]).toBe(encodeURIComponent("報告.csv"));
    expect(pane().querySelector(".attached li")!.textContent).toContain("2 ページ");
    expect(attachProblem("v2")).toBe("");
    expect(attachedIds()).toEqual(["1".repeat(32)]);
    pane().querySelector<HTMLButtonElement>(".attached button")!.click(); flushSync();
    expect(get(attachments)).toEqual([]);
    expect(calls[1]).toMatchObject({ url: `/api/files/${"1".repeat(32)}`, init: { method: "DELETE" } });
  });

  it("大きさ・数・形式で使えないものは、理由を出して送らせない", async () => {
    await attach([file("大.csv", 101), file("だめ.bin"), file("a.csv", 80)], "v2");
    expect(get(attachments).map((a) => a.error || a.state)).toEqual(["1 ファイルは 1 KB までです", "この形式には対応していません", "ready"]);
    expect(attachProblem("v2")).toContain("使えないファイル");
    get(attachments).filter((a) => a.error).forEach((a) => detach(a.key));
    expect(attachProblem("v2")).toBe("");
    await attach([file("b.csv", 90)], "v2");
    expect(get(attachments)[1].error).toContain("合計は");
    expect(attachProblem("v1")).toContain("V1.0 はファイルを受け付けません");
  });

  it("送っている間に外したファイルは、送り終えたら消す", async () => {
    const sent = attach([file("a.csv")], "v2");
    detach(get(attachments)[0].key);
    await sent;
    expect(get(attachments)).toEqual([]);
    expect(calls[1].init.method).toBe("DELETE");
  });

  it("チャットに落としても付けられる", async () => {
    const ev = new Event("drop", { bubbles: true, cancelable: true }) as any;
    ev.dataTransfer = { types: ["Files"], files: [file("a.csv")] };
    pane().dispatchEvent(ev);
    expect(ev.defaultPrevented).toBe(true);
    await vi.waitFor(() => expect(attachedIds()).toHaveLength(1));
  });
});

describe("渡した資料の出典", () => {
  const id = "ab".repeat(16), url = `upload://${id}/Sheet1!r5`;
  it("サイトの名前・アイコン・Tier の代わりに「資料」と出し、元のファイルを開くリンクにする", () => {
    expect([host(url), tier(0)]).toEqual(["資料", `<span class="tier">資料</span>`]);
    expect(icon("資料")).not.toContain("favicon");
    expect(link(url)).toContain(`href="${fileUrl(id)}"`);
    const html = renderReport(`[1] 資料: 会社.csv 5 行目 — ${url}\n[2] x — upload://../../etc/passwd`);
    expect(html).toContain(`href="/api/files/${id}"`);
    expect(html).toContain("ファイルを開く（Sheet1!r5）");
    expect(html).not.toContain("href=\"upload");
    expect(html).toContain("upload://../../etc/passwd");                  // 形の違うものは、ただの文字
  });
});
