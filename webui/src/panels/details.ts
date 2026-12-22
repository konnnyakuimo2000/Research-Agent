// 詳細の欄（ノードを押すと右から出る）。d = { title, photo, alt, kv: [[名前, HTML]], list: [HTML], note, events, ...拡張の項目 }
// 拡張は、自分の項目（調査エージェントの「引用が見つかった記述」など）の描き方を registerDetailsPart で足す
import { $, esc } from "../core/util.ts";
import { t } from "../i18n/index.ts";

/** 詳細の欄の中身。kv の値・list・note は呼ぶ側が esc した HTML。ほかの項目は、拡張の描き方が読む */
export interface Details {
  title?: string; photo?: string; alt?: string;
  kv?: [string, string | number | null | undefined][];
  list?: string[]; note?: string; events?: unknown[];
  [key: string]: any;
}
/** 拡張の項目の描き方（HTML を返す。その項目がなければ空） */
export type DetailsPart = (d: Details) => string;
const parts: DetailsPart[] = [];
export const registerDetailsPart = (fn: DetailsPart): void => { if (!parts.includes(fn)) parts.push(fn); };

const closers: (() => void)[] = [];
export const onDetailsClose = (fn: () => void): number => closers.push(fn);

export function showDetails(d: Details): void {
  $("dTitle").textContent = d.title || "";
  let h = "";
  if (d.photo) h += `<img class="big" src="${d.photo}" alt="${esc(d.alt || "")}">`;
  if (d.kv) h += `<dl class="kv">${d.kv.filter(([, v]) => v !== "" && v != null).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>`;
  h += parts.map((part) => part(d)).join("");
  if (d.list?.length) h += `<ul>${d.list.map((x) => `<li>${x}</li>`).join("")}</ul>`;
  if (d.note) h += `<p class="q">${d.note}</p>`;
  // 描き手のないイベント（知らない拡張・新しい版）は、中身をそのまま見せる
  if (d.events?.length) h += `<details class="raw"><summary>${esc(t("details.rawEvents", { n: d.events.length }))}</summary>${d.events.map((e) =>
    `<pre>${esc(JSON.stringify(e, null, 1))}</pre>`).join("")}</details>`;
  $("dBody").innerHTML = h; $("drawer").classList.add("open");
}
export const closeDetails = () => $("drawer").classList.remove("open");
$("dClose").addEventListener("click", () => { closeDetails(); closers.forEach((f) => f()); });
