// V2.0 の画面の部品を、エージェントが実際に出した記録（e2e/fixtures。scripts/ui_fixtures.py が作る）で確かめる
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { UIEvent } from "@ui/types/api.ts";
import chain from "../../../e2e/fixtures/chain.json";
import compare from "../../../e2e/fixtures/compare.json";
import enumerated from "../../../e2e/fixtures/enumerate.json";
import single from "../../../e2e/fixtures/single.json";

type Row = { type: string; task_id: string; data: Record<string, unknown> };
const flat = (rows: unknown): UIEvent[] => (rows as Row[]).map((r, i) => ({ ...r.data, type: r.type.replace(/^research\/v\d:/, ""), task_id: r.task_id, seq: i + 1, t: i * 2 }));
let S: typeof import("./store.ts"), P: typeof import("./plan.ts");

beforeEach(async () => {
  document.body.innerHTML = `<div id="graph"><svg id="gedges"></svg></div><div id="qtree"><svg id="qedges"></svg></div><div id="canvas"><svg id="edges"></svg></div>
    <p id="flowEmpty"></p><aside id="drawer"><h3 id="dTitle"></h3><button id="dClose"></button><div id="dBody"></div></aside>`;
  vi.resetModules();
  S = await import("./store.ts"); P = await import("./plan.ts");
});
const play = (rows: unknown, until = Infinity) => { S.forget(); flat(rows).slice(0, until).forEach(S.track); };

describe("調査の様子の集計", () => {
  it("作業に分かれない依頼は、作業 t1 の問いと手順として読める", () => {
    play(single);
    expect(S.tasks()).toEqual([]);
    expect(S.leaves(S.SINGLE).length + S.leaves("").length).toBe(3);
    expect(S.steps(S.SINGLE).length).toBeGreaterThan(5);
    const height = S.leaves().find((q) => q.predicate === "高さ")!;
    expect(height.answers[0]).toMatchObject({ value: "高さは 333 m" });
    expect(height.answers[0].evidence).toHaveLength(2);
    expect(S.progress(height.task)).toMatchObject({ done: 1, all: 1 });
  });

  it("目標に届かなくても答えがあれば「答えられない」とは言わない", () => {
    play(compare);
    const states = Object.fromEntries(S.leaves("t1").map((q) => [q.predicate, S.stateOf(q)]));
    expect(states).toEqual({ 打ち上げ年: "回答済み", 目的: "答えの出典が足りない" });
    expect(S.stateOf(S.V.q.q0)).toBe("一部だけ答えた");
    expect(S.tasks().map((t) => [t.title, t.state, t.end])).toEqual([["はやぶさを調べる", "done", "一部だけ答えた"], ["はやぶさ2を調べる", "done", "一部だけ答えた"]]);
  });

  it("条件に合わない対象の問いは、理由を付けて残し、数えない", () => {
    play(enumerated);
    expect(S.V.tasks.t3).toMatchObject({ end: "条件に合わない", after: ["t1"] });
    expect(S.questions("t3").every((q) => q.gone.includes("満たさない"))).toBe(true);
    expect(S.leaves("t3")).toEqual([]);
  });

  it("前の段で名前が決まると、次の段の作業の題に入る", () => {
    play(chain, flat(chain).findIndex((e) => e.type === "task.start") + 1);
    expect(S.V.tasks.t2.title).toBe("?x の 所属する研究所");
    play(chain);
    expect(S.V.tasks.t2.title).toBe("山中伸弥 の 所属する研究所");
  });

  it("調べている途中で足した問いと、LLM の案（足さなかった理由つき）が行動計画に出る", () => {
    play(single);
    S.track({ type: "question.created", qid: "q9", parent: "q0", text: "東京タワーの改修工事の内容は？", form: { subject: "東京タワー", predicate: "改修工事の内容" },
      kind: "value", combine: "leaf", weight: "標準", goal: "出典あり", status: "未着手", origin: "見直し", why: "見直し: 改修されたと分かった" });
    S.track({ type: "plan.update", replan: { task: "t1", added: ["改修工事の内容"], dropped: { 入場料: "依頼にも事実にも出てこない" },
      proposed: [{ predicate: "改修工事の内容", why: "改修されたと分かった" }, { predicate: "入場料", why: "料金" }] } });
    expect(S.V.q.q9.origin).toBe("見直し");
    const note = P.planDetails().note!;
    expect(note).toContain("調べている途中で出た問い");
    expect(note).toContain("<b>改修工事の内容</b> — 足した");
    expect(note).toContain("<b>入場料</b> — 足さなかった（依頼にも事実にも出てこない）");
    expect(S.leaves().some((q) => q.predicate === "改修工事の内容")).toBe(true);
  });

  it("計画を直したら、問いと手順を作り直す", () => {
    play(compare, 40);
    S.track({ type: "question.op", op: "reset", qids: [] });
    expect([S.questions(), S.steps(), S.tasks()]).toEqual([[], [], []]);
  });
});

describe("行動計画の見せ方", () => {
  it("長い計画は、今の手順のまわりだけを出す", () => {
    const step = (i: number, status: string) => ({ id: `a${i}`, kind: "search", group: 2, questions: [], args: { query: `言葉${i}` }, task: "t1", est_seconds: 6,
      status, origin: i === 12 ? "見直し" : "計画", why: "", result: {} });
    const list = Array.from({ length: 20 }, (_, i) => step(i, i < 12 ? "済み" : i === 12 ? "実行中" : "予定"));
    const html = P.stepRows(list);
    expect(html).toContain("前の 9 件");
    expect(html).toContain("あと 2 件");
    expect(html).toMatch(/class="run"><i>▶<\/i><span class="kd">＋検索/);
    expect(P.stepRows(list.slice(0, 5))).not.toContain("more");
  });
  it("ページの文字は、HTML として動かない", () => {
    const html = P.answerHtml({ id: "a", value: "<img src=x>", evidence: [{ source: 'https://e.example/"><script>', quote: "<b>", tier: 2 }], conflicts: ["b"] });
    expect(html).not.toMatch(/<img|<script|<b>/);
    expect(html).toContain("ほかの出典と食い違う");
  });
  it("中止・失敗した調査の作業は「予定」に戻らず、中止・失敗・未実施と出す", () => {
    for (const [end, word] of [["run.cancelled", "中止"], ["run.error", "失敗"]] as const) {
      S.forget();
      const ev = (type: string, task_id: string, data: Record<string, unknown> = {}, i = 0) => S.track({ type, task_id, seq: i, t: i, ...data } as UIEvent);
      ev("task.created", "t1", { title: "一つ目" }); ev("task.created", "t2", { title: "二つ目" }); ev("task.created", "t3", { title: "三つ目" });
      ev("task.start", "t1"); ev("task.end", "t1", { status: "回答済み" }); ev("task.start", "t2"); ev(end, "");
      const rows = P.taskRows();
      expect(rows).toContain("<b>回答済み</b>");
      expect(rows).toMatch(new RegExp(`class="failed"[^>]*><i>×</i><span class="wt">二つ目</span>.*?<b>${word}</b>`));
      expect(rows).toMatch(/二つ目.*三つ目.*<b>未実施<\/b>/);
      expect(rows).not.toContain("予定");
    }
  });
  it("欄には、問いの表と、飛ばした理由まで出す", () => {
    play(compare);
    const d = P.planDetails("t1");
    expect(d.title).toBe("行動計画: はやぶさを調べる");
    expect(d.note).toContain("<td>打ち上げ年</td><td>必須</td><td>確認済み</td><td>✓ 回答済み（確認済み）</td>");
    expect(d.note).toContain("目標に届いた");
  });
});

describe("情報源の格の札（research-v1/tier.ts）", () => {
  it("渡した資料は Tier の代わりに「資料」と出す", async () => {
    const { tier } = await import("../research-v1/tier.ts");
    expect([tier(0), tier(1), tier(null)]).toEqual([`<span class="tier">資料</span>`, `<span class="tier t1">T1</span>`, ""]);
  });
});
