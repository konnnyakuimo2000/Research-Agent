<!-- 履歴の一覧（左の列）。行を押すと開き、「…」でメニュー（詳細・削除）を出す -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { agents, catalog, openRunId, runMenu, runs } from "../../stores/state.ts";
  import { statusLabel, versionTag } from "../../panels/settings.ts";
  import { runModelTag } from "../../panels/models.ts";
  import type { RunSummary } from "../../types/api.ts";

  let { onOpen }: { onOpen: (r: RunSummary) => void } = $props();
  const defAgent = $derived(Object.values($agents).find((a) => a.default)?.id);
  const when = (id: string) => id.slice(0, 13).replace(/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2}).*/, "$2/$3 $4:$5");
  // 版の札（V1.0・V2.0）を出すエージェントは、行の文に名前を書かない（札で分かる）
  const vtag = (r: RunSummary): string => versionTag($agents[r.agent]?.name);
  function line(r: RunSummary, tag: string): string {
    const agent = $agents[r.agent] && r.agent !== defAgent && !vtag(r) ? " · " + $agents[r.agent].name : "";
    return `${when(r.id)} · ${statusLabel(r.status)}${agent}${tag ? " · " + tag : ""}`;
  }
  function toggleMenu(r: RunSummary, anchor: HTMLElement) {
    runMenu.set($runMenu?.anchor === anchor ? null : { run: r, anchor });
  }
</script>

{#if $runs.error}
  <p style="padding:8px;color:var(--muted)">{t("runs.loadFailed")}: {$runs.error}</p>
{:else if $runs.loaded}
  {#each $runs.list as r (r.id)}
    {@const tag = $catalog ? runModelTag(r.models) : ""}
    <div class="runrow" data-id={r.id}>
      <button type="button" class="run" class:on={r.id === $openRunId} data-id={r.id} data-agent={r.agent || ""} onclick={() => onOpen(r)}>
        <span class="r1">{#if vtag(r)}<span class="vtag" title={$agents[r.agent]?.name}>{vtag(r)}</span>{/if}{r.request || t("runs.noRequest")}{#if r.files?.length}<span class="clip" title={r.files.map((f) => f.name).join(t("list.sep"))}>📎 {r.files.length}</span>{/if}</span><span class="r2">{line(r, tag)}</span>
      </button>
      <button type="button" class="more" data-id={r.id} aria-haspopup="menu" aria-expanded={$runMenu?.run.id === r.id}
        aria-label={t("runs.actionsFor", { text: r.request || t("notify.aRun") })} title={t("runs.actions")}
        onclick={(e) => { e.stopPropagation(); toggleMenu(r, e.currentTarget); }}>…</button>
    </div>
  {:else}
    <p class="r2" style="padding:8px;color:var(--muted)">{t("runs.none")}</p>
  {/each}
{/if}
