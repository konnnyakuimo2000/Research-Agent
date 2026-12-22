// 依頼に付けるファイル。選んだらすぐゲートウェイへ送り（取り出しの結果を、依頼を送る前に見せるため）、依頼には id だけを付ける。
// 受け付けるか・大きさ・数は、エージェントの名乗り（files）で決まる。画面でも確かめるが、正しくはゲートウェイが確かめる
import { t } from "../i18n/index.ts";
import { get, writable } from "svelte/store";
import { api, upload } from "./api.ts";
import { ctx } from "./ctx.ts";
import type { FileInfo, FileRules } from "../types/api.ts";

export interface Attachment {
  key: number;
  name: string;
  size: number;
  agent: string;                                   // 渡した先のエージェント（別のエージェントの依頼には付けられない）
  state: "sending" | "ready" | "error";
  info?: FileInfo;
  error?: string;
}
export const attachments = writable<Attachment[]>([]);
let seq = 0;

export const rulesOf = (agent: string): FileRules | null => ctx.AGENTS[agent]?.files || null;
export const sizeText = (n: number): string => n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
/** 添付の一行（ページ数と、取り出しの注意） */
export function infoText(a: Attachment): string {
  if (a.state === "error") return a.error || t("file.unusable");
  if (a.state === "sending") return t("file.reading");
  const i = a.info!, size = i.pages ? t("file.pages", { n: i.pages }) : sizeText(a.size);
  return [size, ...(i.warnings || [])].join(" · ");
}

const set = (key: number, p: Partial<Attachment>) => attachments.update((l) => l.map((a) => (a.key === key ? { ...a, ...p } : a)));

/** ファイルを足して送る。送り終えるまで待つ（テストのため） */
export async function attach(files: Iterable<File>, agent: string = ctx.agentId): Promise<void> {
  const rules = rulesOf(agent);
  if (!rules) return;
  const jobs: Promise<void>[] = [];
  for (const f of files) {
    const a: Attachment = { key: ++seq, name: f.name, size: f.size, agent, state: "sending" };
    const used = get(attachments).filter((x) => x.state !== "error");
    const problem = f.size > rules.max_bytes ? t("file.tooBig", { size: sizeText(rules.max_bytes) })
      : used.length >= rules.max_files ? t("file.tooMany", { n: rules.max_files })
      : rules.max_total_bytes && used.reduce((s, x) => s + x.size, f.size) > rules.max_total_bytes ? t("file.totalTooBig", { size: sizeText(rules.max_total_bytes) }) : "";
    attachments.update((l) => [...l, problem ? { ...a, state: "error", error: problem } : a]);
    if (problem) continue;
    jobs.push(upload<FileInfo>(`/api/files?agent=${encodeURIComponent(agent)}`, f)
      .then((info) => {
        if (get(attachments).some((x) => x.key === a.key)) set(a.key, { state: "ready", info });
        else discard(info.id);                      // 送っている間に外した
      })
      .catch((err) => set(a.key, { state: "error", error: (err as Error).message })));
  }
  await Promise.all(jobs);
}
const discard = (id: string): void => { api(`/api/files/${id}`, undefined, "DELETE").catch(() => { /* 使われないファイルは 24 時間で消える */ }); };
export function detach(key: number): void {
  const a = get(attachments).find((x) => x.key === key);
  attachments.update((l) => l.filter((x) => x.key !== key));
  if (a?.info) discard(a.info.id);
}
/** 依頼を送った（ファイルは依頼のものになったので、消さずに欄だけ空にする） */
export const clearAttachments = (): void => attachments.set([]);

/** 送れない理由（なければ空） */
export function attachProblem(agent: string = ctx.agentId): string {
  const list = get(attachments);
  if (!list.length) return "";
  if (!rulesOf(agent)) return t("file.notAccepted", { agent: ctx.AGENTS[agent]?.name || agent });
  if (list.some((a) => a.state === "sending")) return t("file.stillReading");
  if (list.some((a) => a.state === "error")) return t("file.hasBad");
  if (list.some((a) => a.agent !== agent)) return t("file.otherAgent");
  return "";
}
export const attachedIds = (): string[] => get(attachments).filter((a) => a.info).map((a) => a.info!.id);
