<!-- チャットの頭の行の、エージェントの切り替え（docs/research_agent_v2_spec.md 8.0）。
     V1.0 と V2.0 のように、作業記録のあるエージェントが 2 つ以上あるときだけ出す。選んだものは次の依頼に効き、
     設定のパネルの「エージェント」と同じ値（どちらで変えても両方に映る）。調査が動いている・答えを待っている間は替えられない。
     部品は名乗り（名前・段・裏処理か）だけを見て出し分け、id で分けない -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { agents, live, nextAgent } from "../../stores/state.ts";
  import { switchable, switchAgent, versionTag } from "../../panels/settings.ts";

  const list = $derived(switchable(Object.values($agents)));
  const busy = $derived($live.state !== "" || !!$live.waitingRun);
</script>

{#if list.length >= 2}
  <div class="agentswitch" role="radiogroup" aria-label={t("agent.next")}>
    {#each list as a (a.id)}
      {@const tag = versionTag(a.name)}
      <button type="button" role="radio" aria-checked={a.id === $nextAgent} data-agent={a.id}
        disabled={!a.ok || (busy && a.id !== $nextAgent)}
        title={a.ok ? (busy ? t("agent.busy", { name: a.name }) : t("agent.use", { name: a.name })) : t("agent.down", { name: a.name })}
        onclick={() => { if (a.id !== $nextAgent) switchAgent(a.id); }}>
        {tag || a.name}{a.ok ? "" : " ✕"}
      </button>
    {/each}
  </div>
{/if}
