// 行動計画の見せ方（仕様書 8.2.5・8.2a）: 流れの図のノードに入れる短い一覧と、押したときに詳細の欄に出す全体。
// 計画のための表示（ボタン）は足さない。流れの図の「行動計画」のノードが入口
import { esc, host, link, uploadOf } from "@ui/core/util.ts";
import { tier } from "../research-v1/tier.ts";
import type { Details } from "@ui/panels/details.ts";
import { V, leaves, level, progress, stateOf, steps, tasks } from "./store.ts";
import type { Answer, Question, Step } from "./store.ts";

export const KIND: Record<string, string> = { file: "資料を読む", lookup: "データベース", search: "検索", read: "ページを読む", conflicts: "食い違い",
  images: "画像", list_search: "対象を探す", list: "対象を抜き出す" };
const MARK: Record<string, string> = { 予定: "・", 実行中: "▶", 済み: "✓", 空振り: "✓", 飛ばした: "─" };
const CLASS: Record<string, string> = { 予定: "plan", 実行中: "run", 済み: "done", 空振り: "empty", 飛ばした: "skip" };
const DONE = ["済み", "空振り", "飛ばした"];
const ROWS = 9;

const questionNames = (s: Step): string => {
  const names = s.questions.map((id) => V.q[id]?.predicate).filter(Boolean);
  return names.length > 2 ? `観点 ${names.length} つ` : names.join("・");
};
/** 手順の中身の一言（検索の言葉・狙う観点） */
export const what = (s: Step): string => s.args.query || questionNames(s) || "";
const gain = (s: Step): string => {
  if (s.status === "飛ばした") return s.result.why || "";
  if (s.status !== "済み" && s.status !== "空振り") return "";
  return s.result.claims ? `+${s.result.claims}` : s.kind.startsWith("search") || s.kind === "list_search" ? "" : "+0";
};

export const doneCount = (list: Step[]): number => list.filter((s) => DONE.includes(s.status)).length;

/** ノードの中の手順の行。多いときは、済んだものと先の予定を畳んで、今の手順のまわりを見せる */
export function stepRows(list: Step[]): string {
  const now = Math.max(0, list.findIndex((s) => !DONE.includes(s.status)));
  const all = doneCount(list) === list.length;
  const from = list.length <= ROWS ? 0 : Math.min(Math.max(0, (all ? list.length : now) - 3), list.length - ROWS);
  const shown = list.slice(from, from + ROWS), rest = list.length - from - shown.length;
  return (from ? `<li class="more">前の ${from} 件</li>` : "") + shown.map((s) =>
    `<li class="${CLASS[s.status] || "plan"}"><i>${MARK[s.status] || "・"}</i><span class="kd">${s.origin !== "計画" ? "＋" : ""}${esc(KIND[s.kind] || s.kind)}</span>`
    + `<span class="wt" title="${esc(s.why)}">${esc(what(s))}</span><b>${esc(s.status === "飛ばした" ? "" : gain(s))}</b></li>`).join("")
    + (rest ? `<li class="more">あと ${rest} 件</li>` : "");
}

/** 問いの答え（値・根拠の引用・出典）。ほかの答えと食い違うものには印を付ける */
export function answerHtml(a: Answer): string {
  return `<div class="ans"><strong>${esc(a.value)}</strong>${a.as_of ? ` <small>${esc(a.as_of)} 年時点</small>` : ""}${a.conflicts?.length ? ` <small class="clash">ほかの出典と食い違う</small>` : ""}`
    + `<ul>${a.evidence.map((x) => `<li>${tier(x.tier)} ${uploadOf(x.source) ? link(x.source) : `<a href="${esc(x.source)}" target="_blank" rel="noopener noreferrer">${esc(host(x.source))}</a>`}`
      + `<div class="q">「${esc(x.quote)}」</div></li>`).join("")}</ul></div>`;
}
const stateText = (q: Question): string => stateOf(q) + (q.coverage ? `（${q.coverage}）` : "");

/** 行動計画の欄: 問いの表（重み・目標・今の状態）と、手順の一覧（結果・足した理由） */
export function planDetails(task?: string): Details {
  const list = steps(task), qs = leaves(task), many = tasks().length > 0 && !task;
  const title = (id: string) => V.tasks[id]?.title || "";
  const table = `<table class="plantable"><thead><tr>${many ? "<th>作業</th>" : ""}<th>観点</th><th>重み</th><th>目標</th><th>今の状態</th></tr></thead><tbody>`
    + qs.map((q) => `<tr class="${q.weight === "必須" && q.status !== "回答済み" ? "open" : ""}">${many ? `<td>${esc(title(q.task))}</td>` : ""}<td>${esc(q.predicate)}</td><td>${esc(q.weight)}</td>`
      + `<td>${esc(q.goal || "—")}</td><td>${q.status === "回答済み" ? "✓ " : ""}${esc(stateText(q))}</td></tr>`).join("") + "</tbody></table>";
  const rows = `<ol class="plansteps">${list.map((s) => `<li class="${CLASS[s.status] || "plan"}"><span class="kd">${esc(KIND[s.kind] || s.kind)}</span> ${esc(what(s))}`
    + `<div class="q">${esc(s.status)}${gain(s) ? `（${esc(gain(s))}）` : ""}${s.result.seconds ? ` · ${Math.round(s.result.seconds)} 秒` : ` · 見込み ${Math.round(s.est_seconds)} 秒`}`
    + `${many && s.task ? ` · ${esc(title(s.task))}` : ""}<br>${s.origin !== "計画" ? `<em>${esc(s.origin)}で追加</em>: ` : ""}${esc(s.why)}</div></li>`).join("")}</ol>`;
  const asked = V.replans.filter((r) => !task || r.task === task);
  const replans = asked.length ? `<div class="k">調べている途中で出た問い</div><ul class="replans">${asked.flatMap((r) => r.proposed.map((p) => {
    const why = r.dropped[p.predicate];
    return `<li class="${why ? "skip" : "done"}">${many && r.task ? `${esc(title(r.task))}: ` : ""}<b>${esc(p.predicate)}</b> — ${why ? `足さなかった（${esc(why)}）` : "足した"}`
      + `<div class="q">${esc(p.why)}</div></li>`;
  })).join("")}</ul>` : "";
  return { title: task && V.tasks[task] ? `行動計画: ${V.tasks[task].title}` : "行動計画", note: table + rows + replans,
    kv: [["手順", `${doneCount(list)} / ${list.length} 件`], ["時間の上限", V.budget ? `${Math.round(V.budget / 60)} 分` : ""],
      ["見直し", V.revisions ? `${V.revisions} 回（足した手順に ＋ を付けている）` : ""]] };
}

/** 作業ごとの行（全体の図の「行動計画」のノード）。押すと、その作業だけの図になる */
export const taskRows = (): string => tasks().map((t) => {
  const p = progress(t.id);
  return `<li class="${t.state}${t.why ? " out" : ""}" data-scope="${esc(t.id)}" tabindex="0" role="button" title="押すと（Enter・Space でも）、この作業だけの図になる"><i>${t.why ? "─" : t.state === "done" ? "✓" : t.state === "running" ? "▶" : t.state === "failed" ? "×" : "・"}</i>`
    + `<span class="wt">${esc(t.title)}</span>${squares(p.list)}<b>${esc(t.state === "running" ? t.line : t.end || "予定")}</b></li>`;
}).join("");

/** 必須（なければ標準）の問いの小さな四角 */
export const squares = (list: Question[]): string =>
  `<span class="qsq">${list.map((q) => `<i class="${level(q)}" title="${esc(`${q.predicate}: ${stateText(q)}`)}"></i>`).join("")}</span>`;
