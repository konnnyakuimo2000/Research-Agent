<!-- 設定の「エージェント」の下: つないでいるエージェントの一覧と、URL で足す・外す（docs/oss_webui_design.md 4.1）。
     ゲートウェイ（Hub）が名乗り（GET /agent/v1/manifest）を読んで確かめてから足す。設定ファイルのものは外せない -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { api } from "../../core/api.ts";
  import { agents } from "../../stores/state.ts";
  import { hooks } from "../../panels/settings.ts";

  let url = $state(""), key = $state(""), busy = $state(false), problem = $state(""), message = $state("");
  const list = $derived(Object.values($agents).filter((a) => !a.background || a.removable));

  async function add() {
    if (!url.trim()) { problem = t("agents.enterUrl"); return; }
    busy = true; problem = ""; message = "";
    try {
      const a = await api("/api/agents", { url: url.trim(), key: key.trim() });
      message = t("agents.added", { name: a.name }); url = ""; key = "";
      await hooks.reloadAgents();
    } catch (err) { problem = (err as Error).message; }
    busy = false;
  }
  async function remove(id: string, name: string) {
    if (!window.confirm(t("agents.confirmRemove", { name }))) return;
    try { await api(`/api/agents/${encodeURIComponent(id)}`, undefined, "DELETE"); message = t("agents.removed", { name }); problem = ""; }
    catch (err) { problem = (err as Error).message; }
    await hooks.reloadAgents();
  }
</script>

<h4>{t("agents.title")}</h4>
{#if list.length}
  <table class="usage" id="agentList"><tbody>
    {#each list as a (a.id)}
      <tr><td class="agdot"><i class="dot {a.ok ? 'ok' : 'ng'}"></i></td><td>{a.name}<br><small class="mono">{a.url || a.id}</small></td>
        <td>{#if a.removable}<button type="button" class="linkbtn" data-remove-agent={a.id} onclick={() => remove(a.id, a.name)}>{t("attach.remove")}</button>{/if}</td></tr>
    {/each}
  </tbody></table>
{:else}
  <p class="note">{t("agents.none")}</p>
{/if}
<div class="keyrow">
  <input type="url" id="agentUrl" autocomplete="off" spellcheck="false" placeholder="http://localhost:8110" aria-label={t("agents.url")} bind:value={url}>
</div>
<div class="keyrow">
  <input type="password" id="agentKey" autocomplete="off" spellcheck="false" placeholder={t("local.keyOptional")} aria-label={t("agents.key")} bind:value={key}>
  <button type="button" id="agentAdd" disabled={busy} onclick={add}>{busy ? t("connect.checking") : t("agents.add")}</button>
</div>
<p class="since">{t("agents.hint")}</p>
{#if problem}<p class="notice warn" role="alert">{problem}</p>{/if}
{#if message}<p class="notice" role="status">{message}</p>{/if}
