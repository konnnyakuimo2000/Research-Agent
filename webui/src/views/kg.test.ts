// 知識グラフ: V1.0 の記録から組み立てる中身（core/kg.ts・extensions/research-v1/kg.ts）と、図（views/kg.ts）
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { KnowledgeGraph } from "../core/kg.ts";
import { kgFromV1 } from "../extensions/research-v1/kg.ts";
import type { UIEvent } from "../types/api.ts";

const W1 = "https://ja.wikipedia.org/wiki/東京タワー", W2 = "https://www.tokyotower.co.jp/about/", W3 = "https://example.com/tower";
// V1.0 の調査の記録（拡張の名前を外した後の形）
const RUN: UIEvent[] = [
  { type: "run.start", request: "東京タワーについて" },
  { type: "search.done", target: { id: "Q187542", label: "東京タワー", description: "東京都港区の電波塔" },
    candidates: [{ id: "Q187542", label: "東京タワー", description: "電波塔" }, { id: "Q999", label: "東京タワー（小説）", description: "リリー・フランキーの小説" }] },
  { type: "aspects", subject_type: "場所・建造物", origin: "LLM", aspects: ["高さ", "所在地", "開業"] },
  { type: "page.done", url: W1, title: "東京タワー - Wikipedia", tier: 2,
    facts: [{ text: "高さは 333 m", aspect: "高さ", quote: "333メートル" }, { text: "東京都港区芝公園にある", aspect: "所在地", quote: "港区芝公園" }],
    other_entity: "東京タワー（小説）" },
  { type: "page.done", url: W2, final_url: W2, title: "東京タワーについて", tier: 1,
    facts: [{ text: "高さは 333 m", aspect: "高さ", quote: "高さ333m" }] },
  { type: "page.done", url: W3, title: "塔の雑学", tier: 4, facts: [{ text: "高さは 332.6 m", aspect: "高さ", quote: "332.6m" }] },
  { type: "coverage", rows: [{ aspect: "高さ", facts: 3, status: "確認済み", best_tier: 1, independent: 3 },
    { aspect: "所在地", facts: 1, status: "出典不足", best_tier: 2, independent: 1 }, { aspect: "開業", facts: 0, status: "未発見", best_tier: 0, independent: 0 }] },
  { type: "conflicts", aspects: ["高さ"], conflicts: [{ aspect: "高さ", topic: "高さ", facts: [{ text: "高さは 333 m", source: W1 }, { text: "高さは 332.6 m", source: W3 }] }] },
];
const build = () => { const g = new KnowledgeGraph(); RUN.forEach((e) => kgFromV1(e, g)); return g; };

describe("V1.0 の記録から知識グラフを組み立てる", () => {
  it("対象は Wikidata の対象の名前、述語は観点、状態は網羅表", () => {
    const g = build();
    const [focus] = g.focusEntities();
    expect(focus).toMatchObject({ label: "東京タワー", qid: "Q187542", type: "場所・建造物" });
    expect(g.predicatesOf(focus.id).map((p) => [p.name, p.level, p.statusText])).toEqual([
      ["高さ", "ok", "出典条件を満たす"], ["所在地", "weak", "出典条件に届かない"], ["開業", "miss", "採用した記述なし"]]);
  });

  it("同じ主語・述語・値の事実は 1 つの主張にまとめ、根拠を束ねる（別の値は別の主張）", () => {
    const g = build(), [focus] = g.focusEntities();
    const heights = g.claimsOf(focus.id, "高さ");
    expect(heights.map((c) => [c.value, c.evidence.length])).toEqual([["高さは 333 m", 2], ["高さは 332.6 m", 1]]);
    expect(g.bestTier(heights[0])).toBe(1);
  });

  it("食い違いを主張どうしで結び、同名の候補とページに出てきた別の対象を控えにする", () => {
    const g = build(), [focus] = g.focusEntities();
    const [a, b] = g.claimsOf(focus.id, "高さ");
    expect(a.conflicts).toEqual([b.id]); expect(b.conflicts).toEqual([a.id]);
    expect(g.stubsOf(focus.id).map((s) => [s.label, s.relation])).toEqual([
      ["東京タワー（小説）", "同名の候補"], ["東京タワー（小説）", "ページに出てきた同名の別の対象"]]);
  });

  it("対象が決まる前の事実は、依頼の文を仮の名前にした対象に付く", () => {
    const g = new KnowledgeGraph();
    kgFromV1({ type: "run.start", request: "謎の塔" }, g);
    kgFromV1({ type: "page.done", url: W1, tier: 2, facts: [{ text: "高い", aspect: "高さ", quote: "高い" }] }, g);
    expect(g.focusEntities().map((e) => e.label)).toEqual(["謎の塔"]);
  });
});

describe("V2.0 の kg.update（差分）", () => {
  it("実体・資料・主張・食い違い・マージを当てる", () => {
    const g = new KnowledgeGraph();
    g.applyKgUpdate({ entities: [{ id: "E1", label: "はやぶさ2", qid: "Q123", stub: false }],
      sources: [{ url: W1, tier: 1 }],
      claims: [{ id: "C1", subject: "E1", predicate: "打ち上げ", value: { kind: "date", value: "2014-12-03" }, status: "確認済み", level: "ok", evidence: [{ source: W1, quote: "2014年12月3日" }] },
               { id: "C2", subject: "E1", predicate: "打ち上げ", value: { kind: "date", value: "2014-12-04" }, conflicts: ["C1"] }] });
    expect(g.focusEntities().map((e) => e.label)).toEqual(["はやぶさ2"]);
    expect(g.claims.get("C1")!.conflicts).toEqual(["C2"]);
    g.applyKgUpdate({ merged: [["C2", "C1"]] });
    expect([...g.claims.keys()]).toEqual(["C1"]);
  });
});

describe("知識グラフの図", () => {
  let KgView: typeof import("./kg.ts").KgView;
  let ctx: typeof import("../core/ctx.ts").ctx;
  beforeAll(async () => {
    // 図の土台は読み込んだときに画面の要素を探すので、先に骨組みを置く
    document.body.innerHTML = `<div id="flow"><div id="graph"><svg id="gedges"></svg></div><div id="kg"><svg id="kgedges"></svg></div>
      <p id="flowEmpty"></p><button id="zoomFit"></button></div>
      <aside id="drawer"><h3 id="dTitle"></h3><button id="dClose"></button><div id="dBody"></div></aside>`;
    ({ KgView } = await import("./kg.ts"));
    ({ ctx } = await import("../core/ctx.ts"));
    const { registerExtension } = await import("../core/events.ts");
    registerExtension("research/v1", { kg: kgFromV1 });
    ctx.AGENTS = { research: { id: "research", extensions: ["research/v1"], ok: true } as any };
    ctx.runAgent = "research";
  });
  beforeEach(() => { ctx.view = "kg"; ctx.instant = true; });

  it("実体 → 述語 → 主張のノードと線を作り、状態を線の種類で出す", () => {
    const v = new KgView();
    RUN.forEach((e) => v.on(e));
    const node = (id: string) => v.n[id]?.el;
    expect(node("e:focus")!.querySelector(".t")!.textContent).toBe("東京タワー");
    expect(node("e:focus")!.querySelector(".k span")!.textContent).toBe("実体 · 場所・建造物");   // 種類は後の aspects で分かる
    expect(node("p:focus|高さ")!.classList.contains("ok")).toBe(true);
    expect(node("p:focus|所在地")!.classList.contains("weak")).toBe(true);
    expect(node("p:focus|開業")!.classList.contains("miss")).toBe(true);
    const claims = Object.keys(v.n).filter((k) => k.startsWith("c:"));
    expect(claims).toHaveLength(3);
    expect(Object.values(v.e).filter((e) => e.kind === "conflict")).toHaveLength(1);
    expect(Object.values(v.e).filter((e) => e.kind === "data").map((e) => e.b)).toEqual(["e:cand:Q999", "e:other:東京タワー（小説）"]);
    expect(v.isEmpty()).toBe(false);
  });

  it("主張を押すと、引用と資料（Tier）が詳細に出る", () => {
    const v = new KgView();
    RUN.forEach((e) => v.on(e));
    const id = Object.keys(v.n).find((k) => k.startsWith("c:") && v.n[k].el.textContent!.includes("333 m"))!;
    v.n[id].el.click();
    const body = document.getElementById("dBody")!.textContent!;
    expect(document.getElementById("dTitle")!.textContent).toBe("高さは 333 m");
    expect(body).toContain("「333メートル」"); expect(body).toContain("「高さ333m」"); expect(body).toContain("高さは 332.6 m");
  });

  it("エージェントが kg.update を送ってきたら、記録から組み立てた分を捨ててそれだけで描く（V2.0）", () => {
    const v = new KgView();
    RUN.forEach((e) => v.on(e));                                     // V1.0 の形のイベントから 3 つの主張ができる
    v.on({ type: "kg.update", entities: [{ id: "focus", label: "東京タワー", type: "場所・建造物", stub: false }],
      sources: [{ url: W1, tier: 2 }, { url: W2, tier: 1 }],
      claims: [{ id: "c1", subject: "focus", predicate: "高さ", value: "高さは 333 m", status: "確認済み", level: "ok",
                 evidence: [{ source: W1, quote: "333メートル" }, { source: W2, quote: "高さ333m" }], conflicts: [] }] } as UIEvent);
    v.on(RUN[3]);                                                    // その後の V1.0 の形のイベントは使わない
    const claims = Object.keys(v.n).filter((k) => k.startsWith("c:"));
    expect(claims).toEqual(["c:c1"]);
    expect(v.n["c:c1"].el.querySelector(".s")!.textContent).toContain("出典 2");
    expect(v.n["p:focus|高さ"].el.classList.contains("ok")).toBe(true);
  });

  it("拡張がない依頼（チャットなど）では、何も描かない", () => {
    ctx.runAgent = "chat";
    const v = new KgView();
    RUN.forEach((e) => v.on(e));
    expect(v.isEmpty()).toBe(true);
    ctx.runAgent = "research";
  });
});
