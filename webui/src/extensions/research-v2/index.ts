// research/v2 の画面の部品（docs/research_agent_v2_spec.md 8.2）。V2.0 が名乗りの extensions の先頭に research/v2 を入れているときだけ、
// 画面がこれを読み込む。Flow と Tree は research/v1 の部品で V1.0 と同じに描く（V1.0 のファイルは変えない）
// - Flow: V1.0 の流れの図 ＋ いま調べているサイト・データベース ＋ 行動計画のノード（flow.ts）
// - Tree: V1.0 の判断ごとの木（対象が複数なら、観点と判断に対象の名前を付ける。present.ts）
// - 問い: 問いの木（分かったことも、葉の答えとしてここに出る。questions.ts）
// - 報告の出典番号: 木にそのページがあれば V1.0 と同じく示す。なければ（作業の中を見ているときなど）事実と引用を出す
import { ctx } from "../../core/ctx.ts";
import { active, registerExtension } from "../../core/events.ts";
import { canonicalUrl, esc, link } from "../../core/util.ts";
import { tier } from "../research-v1/tier.ts";
import { chatFile, now } from "../../panels/chat.ts";
import { showDetails } from "../../panels/details.ts";
import { S, pageIdFor } from "../research-v1/tree.ts";
import { ResearchFlowV2 } from "./flow.ts";
import { prefix, present, resetPresent, treeExtras } from "./present.ts";
import { QuestionTree } from "./questions.ts";
import { V, forget, tasks, track } from "./store.ts";
import type { UIEvent } from "../../types/api.ts";

// チャットの状態の一行（「作業 2/4 はやぶさ2: ページを読んでいる」）。見ている図にない作業のイベントでも出す
function line(e: UIEvent): void {
  const t = V.tasks[e.task_id || ""];
  if (t?.state === "running") now(prefix(t.id) + t.line);
}

registerExtension("research/v2", {
  renderers: {
    tree: treeExtras,
    chat: {
      "file.read": (e: UIEvent) => chatFile(e.name),
      "task.created": () => now("問いを分けて、計画を立てている"),
      "task.start": line, "step.start": (e: UIEvent) => { if (e.node === "respond" && tasks().length) now("報告をまとめている"); else line(e); }, "page.start": line,
    },
  },
  layouts: { flow: ResearchFlowV2, overview: ResearchFlowV2, extra: QuestionTree },
  extraLabel: ["問い", "問いの木（何を調べ、何が分かったか）"],
  panels: ["questions", "plan"],          // 問いの木と行動計画は自分の図で描く（同じ中身のパネルはタブに出さない）
  track, forget, present, reset: resetPresent,
  cite(n: number) {
    const s = V.sources[n - 1]; if (!s) return;
    if (ctx.view !== "extra" && S.sources.length && pageIdFor(s.url)) { active().find((x) => x.name === "research/v1")?.cite?.(n); return; }
    const page = V.pages.get(canonicalUrl(s.url));
    // 表の行など、ページとして読んでいない資料は、問いの答えの根拠から引用を集める
    const quoted = Object.values(V.q).flatMap((q) => q.answers.flatMap((a) => a.evidence.filter((x) => canonicalUrl(x.source) === canonicalUrl(s.url))
      .map((x) => ({ text: a.value, aspect: q.predicate, quote: x.quote }))));
    showDetails({ title: s.title || esc(s.url), kv: [["出典番号", `${n}`], ["資料", link(s.url)], ["Tier", tier(s.tier)]], facts: page?.facts.length ? page.facts : quoted });
  },
});
