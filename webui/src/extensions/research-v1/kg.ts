// research/v1 のイベント（V1.0 の調査の記録）から知識グラフを組み立てる（core/kg.ts）。
// V1.0 の事実は「観点の名前 + 文 + 引用 + 出典」なので、主張は「調べた対象 ─観点→ 文」になる。
// - 対象: search.done の target（Wikidata の ID・説明）。決まるまでは依頼の文を仮の名前にする
// - 述語: aspects の観点。状態は coverage（網羅表）
// - 主張と根拠: page.done の事実（引用・出典の URL・Tier）
// - 控えの実体: search.done の同名の候補、page.done の other_entity（ページに出てきた同名の別の対象）
// - 食い違い: conflicts、転載: page.reprint
// 画面だけの変換で、エージェントのイベントの形は変えない
import type { KgLevel, KnowledgeGraph } from "../../core/kg.ts";
import type { UIEvent } from "../../types/api.ts";

const FOCUS = "focus";
// 網羅表の状態 → 図の線の種類と、表示の言葉（summary.ts の網羅表の言葉と同じ）
const LEVEL: Record<string, [KgLevel, string]> = {
  "確認済み": ["ok", "出典条件を満たす"], "出典不足": ["weak", "出典条件に届かない"], "未発見": ["miss", "採用した記述なし"],
};
const MAX_CANDIDATES = 4;

function focus(g: KnowledgeGraph): string {
  if (!g.entities.has(FOCUS)) g.upsertEntity({ id: FOCUS, label: String(g.meta.request || "調べた対象"), focus: true });
  return FOCUS;
}

export function kgFromV1(e: UIEvent, g: KnowledgeGraph): void {
  switch (e.type) {
    case "run.start": g.meta.request = e.request; break;
    case "search.done": {
      const t = e.target;
      if (t && t.label) g.upsertEntity({ id: focus(g), label: t.label, qid: t.id || undefined, description: t.description || undefined, focus: true });
      const chosen = t?.id || "";
      (e.candidates || []).filter((c: { id: string }) => c.id && c.id !== chosen).slice(0, MAX_CANDIDATES).forEach((c: { id: string; label: string; description: string }) =>
        g.upsertEntity({ id: "cand:" + c.id, label: c.label, qid: c.id, description: c.description, relation: "同名の候補", of: focus(g) }));
      break;
    }
    case "aspects": {
      const s = focus(g);
      g.upsertEntity({ id: s, label: g.entities.get(s)!.label, type: e.subject_type });
      (e.aspects || []).forEach((a: string) => g.predicate(s, a));
      break;
    }
    case "page.done": {
      if (e.error) break;
      const s = focus(g), src = e.final_url || e.url;
      g.addSource({ url: src, title: e.title, tier: e.tier ?? e.base_tier });
      (e.facts || []).forEach((f: { text: string; aspect: string; quote?: string }) =>
        g.addClaim(s, f.aspect || "その他", f.text, { source: src, quote: f.quote || "" }));
      const other = String(e.other_entity || "").trim();
      if (other) g.upsertEntity({ id: "other:" + other, label: other, relation: "ページに出てきた同名の別の対象", of: s });
      break;
    }
    case "coverage": {
      const s = focus(g);
      (e.rows || []).forEach((r: { aspect: string; status: string; facts: number; independent: number; best_tier: number }) =>
        g.setPredicate(s, r.aspect, { level: (LEVEL[r.status] || ["miss"])[0], statusText: (LEVEL[r.status] || ["", r.status])[1],
                                      facts: r.facts, independent: r.independent, bestTier: r.best_tier || undefined }));
      break;
    }
    case "conflicts": {
      const s = focus(g);
      (e.conflicts || []).forEach((c: { aspect: string; facts: { text: string; source: string }[] }) => {
        const ids = c.facts.map((f) => g.findClaim(s, c.aspect, f.text, f.source)?.id).filter((x): x is string => !!x);
        g.markConflict(ids);
      });
      break;
    }
    case "page.reprint": g.addSource({ url: e.url, reprintOf: e.original }); break;
  }
}
