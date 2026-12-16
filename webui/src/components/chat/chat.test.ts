// チャットの吹き出しを、本物のイベントの描き手（panels/chat.ts）から描いて確かめる
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import ChatLog from "./ChatLog.svelte";
import { hooks, renderReport, resetChat, runMeta } from "../../panels/chat.ts";
import { icon } from "../../core/util.ts";
import { dispatch } from "../../core/events.ts";
import { ctx } from "../../core/ctx.ts";
import { live } from "../../stores/state.ts";

let app: ReturnType<typeof mount>;
const onMeta = vi.fn();
const chat = () => document.getElementById("chat")!;
const send = (type: string, data: Record<string, unknown> = {}) => { dispatch({ type, ...data }); flushSync(); };

beforeEach(() => {
  document.body.innerHTML = `<section id="chatpane" class="empty"><div id="chat"></div></section>`;
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ runs: [] }) })));
  ctx.replay = false; ctx.runId = "r1"; ctx.runAgent = "chat"; ctx.AGENTS = { chat: { levels: [0] } as any };   // 作業記録のないエージェント
  resetChat();
  app = mount(ChatLog, { target: chat(), props: { onMeta } });
  flushSync();
});
afterEach(() => { unmount(app); vi.unstubAllGlobals(); });

describe("チャット", () => {
  it("依頼・状態の一行・報告・保存の印を順に出す", () => {
    send("run.start", { request: "東京タワーの高さ" });
    expect(document.getElementById("chatpane")!.classList.contains("empty")).toBe(false);
    expect(chat().querySelector(".u")!.textContent).toBe("東京タワーの高さ");
    expect(chat().querySelector(".status .txt")!.textContent).toBe("始めた");
    send("status", { text: "検索している" });                      // 流れの図のないエージェントでは吹き出しに出す
    expect(chat().querySelector(".status .txt")!.textContent).toBe("検索している");
    send("run.end", { report: "## 答え\n- 高さは 333 m [1]\n- https://example.org/x" });
    expect(chat().querySelector(".status")).toBeNull();
    expect(chat().querySelector(".body h4")!.textContent).toBe("答え");
    const cite = chat().querySelector(".cite") as HTMLButtonElement;
    expect(cite.textContent).toBe("1");
    expect(cite.disabled).toBe(true);                                // 出典を見せる拡張がない
    expect(chat().querySelector(".body a")!.getAttribute("href")).toBe("https://example.org/x");
    expect(chat().querySelector(".ractions button")!.textContent).toBe("報告をコピー");
    send("run.saved");
    expect(chat().querySelector(".saved")!.textContent).toBe("報告と成果物を保存した");
  });

  it("番号で答える質問は、ライブでは押すと答えを送り、再生では読むだけ", () => {
    const sent: string[] = [];
    const before = hooks.sendAnswer;
    hooks.sendAnswer = (a: string) => { sent.push(a); };
    try {
      ctx.replay = true;
      send("question", { question: "どれ？\n1. 塔\n2. 山", choices: true });
      const replayBtn = chat().querySelector(".opts button") as HTMLButtonElement;
      expect(replayBtn.disabled).toBe(true);
      ctx.replay = false;
      send("question", { question: "どれ？\n1. 塔\n2. 山\n（ライブ）", choices: true });
      send("run.waiting", { question: "どれ？\n1. 塔\n2. 山\n（ライブ）" });
      let waiting: string | null = null; live.subscribe((l) => { waiting = l.waitingRun; })();
      expect(waiting).toBe("r1");
      const buttons = chat().querySelectorAll(".opts button");
      (buttons[buttons.length - 1] as HTMLButtonElement).click();
      expect(sent).toEqual(["2"]);
    } finally { hooks.sendAnswer = before; }
  });

  it("文の続きを流し、止めたら止めたと出す", () => {
    send("run.start", { request: "x" });
    send("message.delta", { text: "途中" });
    send("message.delta", { text: "まで" });
    expect(chat().querySelector(".a .body p")!.textContent).toBe("途中まで");
    send("run.cancelled");
    expect(chat().textContent).toContain("止めました。");
  });

  it("頭の行（使ったモデル・設定・費用）を押すと詳細を開く", () => {
    runMeta.set({ models: "応答したモデル: LAB 3 回", modelsTitle: "", settings: "設定: 画像も探す: いいえ", cost: "費用 $0.01" }); flushSync();
    const meta = document.getElementById("runMeta") as HTMLButtonElement;
    expect(meta.textContent).toContain("LAB 3 回");
    meta.click();
    expect(onMeta).toHaveBeenCalledWith(meta);
    resetChat(); flushSync();
    expect(document.getElementById("runMeta")).toBeNull();
  });
});

describe("報告の描画", () => {
  it("画像の説明の中の URL で、属性を足せない（作った HTML をもう一度置き換えない）", () => {
    const html = renderReport("![看板 https://x.example/onerror=alert`1`//](https://img.example/a.jpg)");
    const box = document.createElement("div"); box.innerHTML = html;
    const img = box.querySelector("img")!;
    expect(img.getAttributeNames().sort()).toEqual(["alt", "src"]);
    expect(img.getAttribute("alt")).toBe("看板 https://x.example/onerror=alert`1`//");
    expect(box.querySelector("a")).toBeNull();
  });

  it("リンク・URL・出典の番号・太字は今までどおり", () => {
    const box = document.createElement("div");
    box.innerHTML = renderReport("**高さ** は 333 m [2]。[公式](https://a.example/x) と https://b.example/y（Tier 1） ?u=https://c.example/");
    const links = [...box.querySelectorAll("a")].map((a) => [a.textContent, a.getAttribute("href")]);
    expect(links).toEqual([["公式", "https://a.example/x"], ["https://b.example/y", "https://b.example/y"]]);
    expect(box.querySelector("strong")!.textContent).toBe("高さ");
    expect(box.querySelector(".cite")!.textContent).toBe("2");
  });

  it("Markdown の表（比較表）を表に描き、マスの中も出典の番号・リンクを描く", () => {
    const box = document.createElement("div");
    box.innerHTML = renderReport("### 比較表\n| 対象 | 打ち上げ年 | 目的 |\n|---|---|---|\n| はやぶさ | 2003年に打ち上げ [1] [2] | 小惑星イトカワ [1] |\n| はやぶさ2 | 2014年 [3] | 見つからなかった |\n本文 [1]");
    const table = box.querySelector("table")!;
    expect([...table.querySelectorAll("th")].map((t) => t.textContent)).toEqual(["対象", "打ち上げ年", "目的"]);
    expect(table.querySelectorAll("tbody tr")).toHaveLength(2);
    expect([...table.querySelectorAll("tbody tr")[0].querySelectorAll(".cite")].map((b) => b.textContent)).toEqual(["1", "2", "1"]);
    expect(box.querySelector("p")!.textContent).toBe("本文 1");                // 表の後の段落は普通に描く
  });

  it("表のマスの中でも、画像の説明の URL で属性を足せない", () => {
    const box = document.createElement("div");
    box.innerHTML = renderReport("| a | b |\n|---|---|\n| ![x https://e.example/onerror=alert`1`//](https://img.example/a.jpg) | <b>太</b> |");
    const img = box.querySelector("td img")!;
    expect(img.getAttributeNames().sort()).toEqual(["alt", "src"]);
    expect(box.querySelector("td b")).toBeNull();                               // 文字の < は描かない
  });

  it("URL の中の [1] は出典の番号にしない", () => {
    const box = document.createElement("div");
    box.innerHTML = renderReport("[表](https://a.example/t[1]) 本文 [1]");
    expect(box.querySelector("a")!.getAttribute("href")).toBe("https://a.example/t[1]");
    expect(box.querySelectorAll(".cite")).toHaveLength(1);
  });
});

describe("読めなかった画像", () => {
  it("サイトのアイコンは頭文字に、data-drop の画像は外す（埋め込みの onerror を使わない）", () => {
    const box = document.createElement("div"); document.body.appendChild(box);
    box.innerHTML = icon("www.example.org") + `<img src="x" alt="" data-drop>`;
    expect(box.innerHTML).not.toContain("onerror");
    box.querySelectorAll("img").forEach((img) => img.dispatchEvent(new Event("error")));
    expect(box.querySelectorAll("img")).toHaveLength(0);
    expect(box.querySelector(".ico.letter")!.textContent).toBe("E");
    box.remove();
  });
});

describe("履歴の一覧の読み直し", () => {
  it("ライブでは保存が済んだら一覧を読み直す（再生では読み直さない）", () => {
    const calls = () => (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.filter(([u]) => u === "/api/runs").length;
    ctx.replay = true; send("run.saved");
    expect(calls()).toBe(0);
    ctx.replay = false; send("run.saved");
    expect(calls()).toBe(1);
  });
});

describe("状態の一行の吹き出し", () => {
  it("聞き返し・エラーの後に、止まった「調べています」の吹き出しを残さない", () => {
    ctx.AGENTS = { research: { levels: [0, 1] } as any }; ctx.runAgent = "research";   // 作業記録のあるエージェント
    send("run.start", { request: "エージェントメモリについて" });
    send("status", { text: "x" });                                     // 図に出るので吹き出しには出さない
    send("question", { question: "製品ですか、一般的な概念ですか？" });
    send("run.waiting", { question: "製品ですか、一般的な概念ですか？" });
    expect(chat().querySelectorAll(".status")).toHaveLength(0);          // 前は「判断 5 · …」が点を回したまま残った
    send("question", { question: "製品ですか、一般的な概念ですか？" });  // 再開すると同じ質問がもう一度届く
    send("answer", { question: "製品ですか、一般的な概念ですか？", answer: "一般的な概念" });
    expect(chat().querySelectorAll(".status")).toHaveLength(1);          // 答えた後の「調べています」は 1 つ
    send("run.end", { report: "## 定義\n本文" });
    expect(chat().querySelectorAll(".status")).toHaveLength(0);
    send("run.start", { request: "y" });
    send("run.error", { error: "LLM が応答しない" });
    expect(chat().querySelectorAll(".status")).toHaveLength(0);          // エラーの後も残さない
  });
});
