<!-- 履歴の行の「…」のメニュー。動いている調査は削除できない（終わってから） -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { tick } from "svelte";
  import { agents, runMenu } from "../../stores/state.ts";
  import { statusLabel, switchable } from "../../panels/settings.ts";
  import type { RunSummary } from "../../types/api.ts";

  let { onDetail, onDelete, onRerun }: {
    onDetail: (r: RunSummary, anchor: HTMLElement) => void;
    onDelete: (r: RunSummary, anchor: HTMLElement) => void;
    onRerun?: (r: RunSummary, agent: string) => void;   // 同じ依頼を、もう一方のエージェント（V1.0 ⇄ V2.0）で調べ直す
  } = $props();
  const UNFINISHED = ["running", "waiting", "paused", "finishing"];
  let el: HTMLElement | undefined = $state();
  const m = $derived($runMenu);
  const busy = $derived(!!m && UNFINISHED.includes(m.run.status));
  // 調べ直せる相手: 頭の行で選べるエージェントのうち、この依頼のエージェント以外でつながるもの（この依頼が調査のときだけ）
  const others = $derived.by(() => {
    if (!m || !onRerun || !m.run.request) return [];
    const list = switchable(Object.values($agents));
    return list.some((a) => a.id === m.run.agent) ? list.filter((a) => a.id !== m.run.agent && a.ok) : [];
  });
  const pos = $derived.by(() => {
    if (!m) return "";
    const rect = m.anchor.getBoundingClientRect();
    return `top:${Math.min(rect.bottom + 4, window.innerHeight - 140)}px;left:${Math.max(8, rect.right - 190)}px`;
  });
  $effect(() => { if (m) tick().then(() => el?.querySelector("button")?.focus()); });
  const close = () => runMenu.set(null);
  // 閉じるとストアが空になるので、依頼とボタンは閉じる前に取っておく
  function act(fn: (r: RunSummary, anchor: HTMLElement) => void) {
    if (!m) return;
    const { run, anchor } = m; close(); fn(run, anchor);
  }
  function outside(ev: MouseEvent) {
    if (m && el && !el.contains(ev.target as Node) && ev.target !== m.anchor) close();
  }
</script>

<svelte:document onclick={outside} />

{#if m}
  <div class="runmenu" id="runMenu" role="menu" style={pos} bind:this={el}>
    <button type="button" role="menuitem" data-act="detail" onclick={() => act(onDetail)}>{t("menu.detail")}</button>
    {#each others as a (a.id)}
      <button type="button" role="menuitem" data-act="rerun" data-agent={a.id}
        onclick={() => { const r = m!.run; close(); onRerun!(r, a.id); }}>{t("menu.rerun", { name: a.name })}</button>
    {/each}
    <button type="button" role="menuitem" data-act="delete" aria-disabled={busy ? "true" : undefined}
      onclick={() => { if (!busy) act(onDelete); }}>{t("menu.delete")}</button>
    {#if busy}<p class="mnote">{t("menu.deleteLater", { status: statusLabel(m.run.status) })}</p>{/if}
  </div>
{/if}
