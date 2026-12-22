<!-- 履歴の詳細: 開始時に効いた設定と、役割ごとのモデル。実際に応答したモデルと費用は、窓口の記録があれば -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { api, withKey } from "../../core/api.ts";
  import { agents } from "../../stores/state.ts";
  import { presetName, runSettingRows, statusLabel } from "../../panels/settings.ts";
  import { answeredMeta, fmtUsd, mTitle, modelOf, roleList } from "../../panels/models.ts";
  import type { RunSummary } from "../../types/api.ts";

  let { run }: { run: RunSummary } = $props();
  const when = $derived(run.created ? new Date(run.created * 1000).toLocaleString("ja-JP") : "");
  const rows = $derived.by(() => { void $agents; return runSettingRows(run); });
  const roles = $derived.by(() => { void $agents; return Object.fromEntries(roleList(run.agent).map((x) => [x.role, x.title])); });
  const preset = $derived.by(() => { void $agents; return run.effective_settings ? presetName(run.agent, run.effective_settings) : ""; });
  const models = $derived(Object.entries(run.models || {}));
  const log = $derived(withKey(`/api/runs/${encodeURIComponent(run.id)}/llm-log`));

  let answered = $state({ text: t("common.loading"), title: "" });
  $effect(() => {
    const id = run.id, agent = run.agent;
    answered = { text: t("common.loading"), title: "" };
    api(`/api/runs/${encodeURIComponent(id)}/usage`).then((u) => {
      if (id !== run.id) return;
      const a = answeredMeta(u.answered, agent);
      const head = t("model.answered", { list: "" });
      let text = a ? (a.text.startsWith(head) ? a.text.slice(head.length) : a.text) : t("runDetail.notRecorded");
      if (u.usd || u.unmeasured) text += ` · ${t("cost.label")} ${fmtUsd(u.usd || 0)}${u.unmeasured ? t("cost.unmeasuredParen", { n: u.unmeasured }) : ""}`;
      answered = { text, title: a?.title || "" };
    }).catch((err) => { answered = { text: t("common.readFailed", { why: err.message }), title: "" }; });
  });
</script>

<dl class="kv"><dt>{t("flow.request")}</dt><dd>{run.request || ""}</dd><dt>{t("tab.agent")}</dt><dd>{$agents[run.agent]?.name || run.agent}</dd>
  <dt>{t("flow.state")}</dt><dd>{statusLabel(run.status)}</dd><dt>{t("runDetail.started")}</dt><dd>{when}</dd><dt>ID</dt><dd class="mono">{run.id}</dd></dl>
<h4>{t("runDetail.settings")}</h4>
{#if !run.effective_settings}<p class="note">{t("runDetail.onlyChanged")}</p>{/if}
{#if rows.length}
  <table class="usage"><thead><tr><th>{t("runDetail.item")}</th><th>{t("runDetail.value")}</th><th></th></tr></thead><tbody>
    {#each rows as r (r.title)}<tr><td>{r.title}</td><td>{r.value}</td><td>{r.mark}</td></tr>{/each}
  </tbody></table>
{:else}
  <p class="note">{t("runDetail.noSettings")}</p>
{/if}
{#if preset}<p class="since">{t("agentTab.presets")}: {preset}</p>{/if}
<h4>{t("runDetail.models")}</h4>
{#if models.length}
  <table class="usage"><tbody>
    {#each models as [role, id] (role)}<tr><td>{roles[role] || role}</td><td>{mTitle(id)}{modelOf(id) ? "" : t("runDetail.notListedNow")}</td></tr>{/each}
  </tbody></table>
{:else}
  <p class="note">{t("runDetail.notRecorded")}</p>
{/if}
<h4>{t("runDetail.answered")}</h4><p class="spend" id="runAnswered" title={answered.title || undefined}>{answered.text}</p>
<h4>{t("runDetail.llmLog")}</h4>
<p class="fbtns"><a class="linkbtn" href={log} target="_blank" rel="noopener">{t("runDetail.openText")}</a>
  <a class="linkbtn" href={`${log}${log.includes("?") ? "&" : "?"}download=1`} download>{t("runDetail.save")}</a></p>
<p class="since">{t("runDetail.llmLogHint")}</p>
