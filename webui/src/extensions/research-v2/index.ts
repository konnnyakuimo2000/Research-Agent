// research/v2 の画面の部品（docs/research_agent_v2_spec.md 8.2）。V2.0 が名乗りの extensions の先頭に research/v2 を入れているときだけ、
// 画面がこれを読み込む。作業の中の図は research/v1 の部品を継いで使う（V1.0 のファイルは変えない）
// - 流れの図: 作業に分かれた依頼は全体の図（overview）、作業の中は V1.0 の図 ＋ 行動計画のノード（flow）
// - 木: 問いの木（分かったことも、葉の答えとしてここに出る）
// - 報告の出典番号: 押すと、その資料で確かめた事実と引用を出す（どの作業で読んだページでも）
import { registerExtension } from "../../core/events.ts";
import { canonicalUrl, esc, link, tier } from "../../core/util.ts";
import { chatFile, now } from "../../panels/chat.ts";
import { showDetails } from "../../panels/details.ts";
import { ResearchFlowV2, TaskOverviewFlow } from "./flow.ts";
import { QuestionTree } from "./questions.ts";
import { V, forget, tasks, track } from "./store.ts";
import type { UIEvent } from "../../types/api.ts";

// チャットの状態の一行: 「作業 2/4 はやぶさ2 を調べる: ページを読んでいる」（作業に分かれない依頼では、V1.0 の部品が出す）
function line(e: UIEvent): void {
  const t = V.tasks[e.task_id || ""]; if (!t || t.state !== "running") return;
  now(`作業 ${tasks().indexOf(t) + 1}/${tasks().length} ${t.title}: ${t.line}`);
}

registerExtension("research/v2", {
  renderers: { chat: {
    "file.read": (e: UIEvent) => chatFile(e.name),
    "task.created": () => now("問いを分けて、計画を立てている"),
    "task.start": line, "step.start": (e: UIEvent) => { if (e.node === "respond" && tasks().length) now("報告をまとめている"); else line(e); }, "page.start": line,
  } },
  layouts: { flow: ResearchFlowV2, overview: TaskOverviewFlow, tree: QuestionTree },
  track, forget,
  cite(n: number) {
    const s = V.sources[n - 1]; if (!s) return;
    const page = V.pages.get(canonicalUrl(s.url));
    // 表の行など、ページとして読んでいない資料は、問いの答えの根拠から引用を集める
    const quoted = Object.values(V.q).flatMap((q) => q.answers.flatMap((a) => a.evidence.filter((x) => canonicalUrl(x.source) === canonicalUrl(s.url))
      .map((x) => ({ text: a.value, aspect: q.predicate, quote: x.quote }))));
    showDetails({ title: s.title || esc(s.url), kv: [["出典番号", `${n}`], ["資料", link(s.url)], ["Tier", tier(s.tier)]], facts: page?.facts.length ? page.facts : quoted });
  },
});
