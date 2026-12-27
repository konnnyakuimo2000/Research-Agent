// V2.0 の調査の、今の様子（作業・問いの木・行動計画・読んだページ・出典）。依頼のすべてのイベントから作り、見ている範囲が
// 変わっても捨てない。全体の図・問いの木・行動計画の欄・チャットの一行は、どれもこれを読んで描く（イベントの形は仕様書 7.1）
import { FILE_HOST, canonicalUrl } from "@ui/core/util.ts";
import type { UIEvent } from "@ui/types/api.ts";

export interface Evidence { source: string; quote: string; tier: number }
export interface Answer { id: string; value: string; evidence: Evidence[]; conflicts: string[]; as_of?: string }
export interface Question {
  id: string; parent: string | null; text: string; subject: string; predicate: string; kind: string; combine: string;
  weight: string; goal: string; task: string; why: string; status: string; coverage: string; answers: Answer[];
  bindings: Record<string, string>; gone: string;        // gone: 外した理由（空なら生きている）
  origin: string;        // 計画・見直し（調べている途中で足した問い）など
}
/** 調べている途中で問いを足すかの見直し（LLM の案と、足したもの・足さなかった理由。v2/replan.py） */
export interface Replan { task: string; proposed: { predicate: string; why: string; needed?: boolean }[]; added: string[]; dropped: Record<string, string> }
export interface Step {
  id: string; kind: string; group: number; questions: string[]; args: Record<string, any>; task: string; est_seconds: number;
  status: string; origin: string; why: string; result: Record<string, any>;
}
export interface Row { aspect: string; facts: number; status: string; independent: number; best_tier: number }
export interface Task {
  id: string; title: string; kind: string; after: string[]; state: "planned" | "running" | "done" | "failed";
  end: string;           // 終わったときの状態（回答済み・条件に合わない など）
  why: string; seconds: number; claims: number; sources: number; line: string; rows: Row[];
}
export interface PageFacts { url: string; title: string; tier: number; facts: { text: string; aspect: string; quote: string }[] }

export interface Store {
  request: string; shape: string; title: string; phase: "判定" | "計画" | "調査" | "報告" | "終わり"; feasibility: string; reason: string;
  tasks: Record<string, Task>; q: Record<string, Question>; steps: Record<string, Step>;
  budgets: Record<string, number>; budget: number; revisions: number; replans: Replan[];
  pages: Map<string, PageFacts>; sources: { url: string; title: string; tier: number }[]; files: string[];
  t: number; started: Record<string, number>;
}
const empty = (): Store => ({ request: "", shape: "single", title: "", phase: "判定", feasibility: "", reason: "", tasks: {}, q: {}, steps: {},
  budgets: {}, budget: 0, revisions: 0, replans: [], pages: new Map(), sources: [], files: [], t: 0, started: {} });
export let V: Store = empty();
export function forget(): void { V = empty(); }

export const SINGLE = "t1";                    // 作業に分かれない依頼は、作業 t1 の 1 つとして扱う
export const taskOf = (e: UIEvent): string => e.task_id || (Object.keys(V.tasks).length ? "" : SINGLE);
export const tasks = (): Task[] => Object.values(V.tasks);
export const questions = (task?: string): Question[] => Object.values(V.q).filter((x) => task === undefined || x.task === task);
export const leaves = (task?: string): Question[] => questions(task).filter((x) => x.combine === "leaf" && !x.gone);
export const steps = (task?: string): Step[] => Object.values(V.steps).filter((s) => !task || s.task === task);
/** 対象の名前（作業の題から）。全体の図で、観点・判断に付ける */
export const labelOfTask = (id: string): string => (V.tasks[id]?.title || id).replace(/を(調べる|探す)$/, "").split(" の ")[0];
export const open = (q: Question): boolean => q.status !== "回答済み";

const WORK: Record<string, string> = { search: "検索している", read_pages: "ページを読んでいる", find_images: "画像を探している",
  check_conflicts: "食い違いを確かめている", decide: "次の手順を選んでいる", ask_user: "答えを待っている" };

function addStep(s: any): void { V.steps[s.id] = { result: {}, ...s, args: s.args || {}, questions: s.questions || [] }; }

export function track(e: UIEvent): void {
  V.t = e.t ?? V.t;
  const id = taskOf(e), task = V.tasks[id];
  switch (e.type) {
    case "run.start": V.request = e.request || ""; break;
    case "feasibility": V.feasibility = e.verdict; V.reason = e.reason || ""; break;
    case "file.read": if (!V.files.includes(e.name)) V.files.push(e.name); break;
    case "plan": V.shape = e.shape; V.title = e.title || ""; V.phase = "計画"; break;
    case "task.created":
      V.tasks[e.task_id!] = { id: e.task_id!, title: e.title || e.task_id!, kind: e.kind || "", state: "planned", end: "", why: "", seconds: 0, claims: 0,
        sources: 0, line: "予定", rows: [], after: [...(e.depends_on || []), ...(e.spawned_from ? [e.spawned_from] : [])] };
      break;
    case "task.start": if (task) { task.state = "running"; task.line = "始めた"; V.started[id] = e.t ?? 0; } break;
    case "task.end":
      if (task) Object.assign(task, { state: "done", end: e.status || "済み", why: e.why || "", seconds: e.seconds || 0, claims: e.claims || 0,
        sources: e.sources || 0, line: e.status || "終わった" });
      break;
    case "question.created":
      V.q[e.qid] = { id: e.qid, parent: e.parent, text: e.text, subject: e.form?.subject || "", predicate: e.form?.predicate || "", kind: e.kind,
        combine: e.combine, weight: e.weight, goal: e.goal, task: e.task_id || "", why: e.why || "", status: e.status || "未着手", coverage: "", answers: [],
        bindings: {}, gone: "", origin: e.origin || "" };
      break;
    case "question.update": {
      const q = V.q[e.qid]; if (!q) break;
      Object.assign(q, { status: e.status, coverage: e.coverage || "", answers: e.answers || [], bindings: e.bindings || q.bindings, text: e.text || q.text });
      // 段の問い: 前の段の答えで主語が決まったら、作業の題も「?x の …」から名前に替える
      if (e.bindings && q.combine !== "leaf" && V.tasks[q.task]) V.tasks[q.task].title = q.text.replace(/\s*は？$/, "");
      break;
    }
    case "question.op":
      if (e.op === "reset") Object.assign(V, { q: {}, steps: {}, tasks: {}, budgets: {}, revisions: 0, replans: [] });   // 計画を直した: 問いと手順は作り直される
      else if (e.op === "merge") (e.task_ids || []).forEach((t: string) => { const x = V.tasks[t]; if (x) Object.assign(x, { state: "done", end: "まとめた", why: e.why, line: "まとめた" }); });
      else (e.qids || []).forEach((x: string) => { if (V.q[x]) V.q[x].gone = e.why || "外した"; });
      break;
    case "action_plan": V.steps = {}; (e.steps || []).forEach(addStep); V.budgets = e.budgets || {}; V.budget = e.budget_seconds || 0; V.phase = "調査"; break;
    case "plan.update":
      if (e.step_id && V.steps[e.step_id]) Object.assign(V.steps[e.step_id], { status: e.status, result: e.result || V.steps[e.step_id].result });
      if (e.revision) { (e.revision.added || []).forEach(addStep); V.revisions++; }
      if (e.replan) V.replans.push(e.replan);
      if (e.budgets) V.budgets = e.budgets;
      break;
    case "coverage": if (task) task.rows = e.rows || []; break;
    case "step.start":
      if (e.node === "respond") V.phase = "報告";
      if (task && task.state === "running" && WORK[e.node]) task.line = WORK[e.node];
      break;
    case "page.start": if (task?.state === "running") task.line = e.host === FILE_HOST ? "渡した資料を読んでいる" : `${e.host} を読んでいる`; break;
    case "page.done": {
      const url = e.final_url || e.url, key = canonicalUrl(url), have = V.pages.get(key);
      V.pages.set(key, { url, title: e.title || have?.title || "", tier: e.tier ?? have?.tier ?? 0, facts: [...(have?.facts || []), ...(e.facts || [])] });
      break;
    }
    case "report": V.sources = e.sources || []; break;
    case "run.end": case "run.error": case "run.cancelled":
      V.phase = "終わり";
      tasks().forEach((t) => {   // 終わった後に「予定」と出さない: 途中のものは中止・失敗、始めなかったものは未実施
        if (t.state === "running") Object.assign(t, e.type === "run.end" ? { state: "done", end: t.end || "済み" } : { state: "failed", end: END[e.type] });
        else if (t.state === "planned" && !t.end) t.end = "未実施";
      });
      break;
  }
}

/** 作業の必須の問いの、答えた数・全体（必須がなければ標準） */
export function progress(task?: string): { done: number; all: number; list: Question[] } {
  const mine = leaves(task), must = mine.filter((q) => q.weight === "必須"), list = must.length ? must : mine.filter((q) => q.weight === "標準");
  return { done: list.filter((q) => !open(q)).length, all: list.length, list };
}
/** 問いの状態の言い方。目標（2 つの出典など）に届かなくても答えが見つかっていれば、「答えられない」とは言わない */
/** 調査が途中で終わったときの、動いていた作業の終わりの文言 */
const END: Record<string, string> = { "run.cancelled": "中止", "run.error": "失敗" };

export function stateOf(q: Question): string {
  if (q.status !== "答えられない") return q.status;
  const some = q.combine === "leaf" ? q.answers.length : leaves().some((x) => x.answers.length && (q.id === "q0" || x.task === q.task));
  return !some ? q.status : q.combine === "leaf" ? "答えの出典が足りない" : "一部だけ答えた";
}
/** 図の四角の形: 確認済み（塗り）・出典不足と資料のみ（薄い）・未発見（点線） */
export const level = (q: Question): string => (q.coverage === "確認済み" ? "ok" : q.coverage === "出典不足" || q.coverage === "資料のみ" ? "weak" : "");
