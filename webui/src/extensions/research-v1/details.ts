// 詳細の欄の、調査エージェントの項目（ページから取り出した記述と、引用が見つからず除いた記述）。共通の詳細の欄に足す
import { esc } from "../../core/util.ts";
import { registerDetailsPart } from "../../panels/details.ts";
import type { Details } from "../../panels/details.ts";

export interface Fact { text: string; aspect?: string; quote?: string; why?: string }

export function factsPart(d: Details): string {
  const facts = (d.facts || []) as Fact[], dropped = (d.dropped || []) as Fact[];
  let h = "";
  if (facts.length) h += `<div><strong>原文に引用が見つかった記述 ${facts.length} 件</strong><ul>${facts.map((f) =>
    `<li>${esc(f.text)} <span style="color:var(--muted)">· ${esc(f.aspect)}</span><div class="q">「${esc(f.quote)}」</div></li>`).join("")}</ul></div>`;
  if (dropped.length) h += `<div><strong>引用が見つからず除いた記述 ${dropped.length} 件</strong><ul>${dropped.map((f) =>
    `<li>${esc(f.text)}<div class="q">${esc(f.why)}${f.quote ? `：「${esc(f.quote)}」` : ""}</div></li>`).join("")}</ul></div>`;
  return h;
}
registerDetailsPart(factsPart);
