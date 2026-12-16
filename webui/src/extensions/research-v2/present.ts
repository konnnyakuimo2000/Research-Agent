// 全体の図（Flow・Tree）を V1.0 の部品でそのまま描くための読み替え。V1.0 の図は「1 つの対象」が前提なので、対象が複数ある依頼では
// - 観点の名前に対象の名前を付ける（「はやぶさ・目的」）。作業をまたいで同じ名前の観点が混ざらないように
// - 網羅表の知らせ（観点の一覧・判定）は作業ごとに届くので、これまでの分に足して渡す
// 1 つの作業の中を見ているとき・対象が 1 つの依頼では、何もしない。V1.0 のファイルは変えない
import { ctx } from "../../core/ctx.ts";
import { host } from "../../core/util.ts";
import { now } from "../../panels/chat.ts";
import { tree } from "../../views/tree.ts";
import type { RendererMap } from "../../core/events.ts";
import type { UIEvent } from "../../types/api.ts";
import { S, treeRenderers } from "../research-v1/tree.ts";
import { V, labelOfTask, tasks } from "./store.ts";

const shared = () => ctx.tasks && ctx.scope === "all";
let aspects: string[] = [], rows = new Map<string, any>();
export function resetPresent(): void { aspects = []; rows = new Map(); }

export const aspectName = (task: string, aspect: string): string => `${labelOfTask(task)}・${aspect}`;
export function present(e: UIEvent): UIEvent {
  const id = e.task_id || "";
  if (!id || !shared()) return e;
  const name = (a: string) => (a ? aspectName(id, a) : a);
  switch (e.type) {
    case "aspects": aspects = [...new Set([...aspects, ...e.aspects.map(name)])]; return { ...e, aspects };
    case "coverage": e.rows.forEach((r: any) => rows.set(name(r.aspect), { ...r, aspect: name(r.aspect) })); return { ...e, rows: [...rows.values()] };
    case "page.done": return { ...e, facts: (e.facts || []).map((f: any) => ({ ...f, aspect: name(f.aspect) })) };
    case "conflicts": return { ...e, conflicts: e.conflicts.map((c: any) => ({ ...c, aspect: name(c.aspect) })) };
    case "decision": case "search.start": return { ...e, aspect: name(e.aspect || "") };
    default: return e;
  }
}

/** チャットの一行の頭（「作業 2/4 はやぶさ2: 」） */
export function prefix(task: string): string {
  const i = tasks().findIndex((t) => t.id === task);
  return i < 0 ? "" : `作業 ${i + 1}/${tasks().length} ${labelOfTask(task)}: `;
}
const v1 = (type: string) => (e: UIEvent): void => treeRenderers[type](e);
const say = (type: string, text: (e: UIEvent) => string) => (e: UIEvent): void => { treeRenderers[type](e); if (e.task_id) now(prefix(e.task_id) + text(e)); };

/** 木の描き手のうち、V1.0 のものに足すところ（ほかは V1.0 のものがそのまま描く） */
export const treeExtras: RendererMap = {
  aspects: (e) => { v1("aspects")(e); if (tree.N.cov) tree.setTitle("cov", `観点 ${e.aspects.length} つ`); },
  // 判断に、どの対象のための判断かの札を付ける
  decision: (e) => {
    v1("decision")(e);
    const id = S.round; if (!id || !tree.N[id] || !e.task_id || !shared()) return;
    const tag = document.createElement("span"); tag.className = "tag task"; tag.textContent = labelOfTask(e.task_id);
    tree.N[id].el.querySelector(".row")!.appendChild(tag);
    (tree.info[id].kv ||= []).unshift(["作業", V.tasks[e.task_id]?.title || ""]);
    tree.layout();
  },
  // データベースを引き始めた（結果は V1.0 の databases の描き手が、サイトのアイコン付きのノードにする）
  "databases.start": (e) => {
    const w = tree.work, names = e.databases.map((d: { name: string }) => d.name);
    if (w && tree.N[w]) { tree.setTitle(w, "分野別データベースを引く"); tree.setSub(w, names.length ? `${names.join("・")} に問い合わせている` : "この種類に使えるものがない"); }
    if (names.length) now(`${prefix(e.task_id || "")}データベースに問い合わせている: ${names.join("・")}`);
  },
  "search.start": say("search.start", (e) => `検索している: ${e.query}`),
  "page.start": say("page.start", (e) => `${e.host} の${e.db ? `記録（${e.db}）を読み込んでいる` : "本文を取得している"}`),
  "page.llm": say("page.llm", (e) => `${host(e.url)} をモデルが読んでいる`),
  // 行動計画・問いの知らせは、木ではなく「行動計画」のノードと「問い」の図に出す
  ...Object.fromEntries(["plan", "plan.update", "action_plan", "question.created", "question.update", "question.op", "task.created", "task.start", "task.end",
    "compare.table", "value.rejected", "file.read"].map((t) => [t, () => {}])),
};
