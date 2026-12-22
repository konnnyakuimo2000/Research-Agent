<!-- 設定のパネルの「エージェント」: 対象エージェント・プリセット・設定の欄 -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { agents } from "../../stores/state.ts";
  import { chooseAgent, choosePreset, panel, presetName, presetsOf, schemaOf, setField } from "../../panels/settings.ts";
  import { defaults, hasFields } from "../../core/schema-form.ts";
  import SchemaFields from "./SchemaFields.svelte";
  import AgentList from "./AgentList.svelte";

  const draft = $derived($panel.draft!);
  const list = $derived(Object.values($agents));
  const sc = $derived.by(() => { void $agents; return schemaOf(draft.agent); });
  const presets = $derived.by(() => { void $agents; return Object.entries(presetsOf(draft.agent)); });
  const name = $derived.by(() => { void $agents; return presetName(draft.agent, draft.settings.values); });
  const tip = (values: Record<string, unknown>) =>
    Object.entries(values).map(([k, v]) => `${sc.properties?.[k]?.title || k}: ${v}`).join("\n");
</script>

{#if list.length > 1}
  <label class="rrow"><span>{t("agentTab.target")}</span>
    <select id="pAgent" onchange={(e) => chooseAgent((e.currentTarget as HTMLSelectElement).value)}>
      {#each list as a (a.id)}
        <option value={a.id} selected={a.id === draft.agent} disabled={!a.ok}>{a.ok ? a.name : t("agent.down", { name: a.name })}</option>
      {/each}
    </select>
  </label>
{/if}
{#if !hasFields(sc)}
  <p class="note">{t("agentTab.noFields")}</p>
{:else}
  {#if presets.length}
    <div class="presets" role="group" aria-label={t("agentTab.presets")}>
      <button type="button" class="pre" class:on={name === t("preset.default")} data-p="" aria-pressed={name === t("preset.default")} onclick={() => choosePreset("")}>{t("preset.default")}</button>
      {#each presets as [id, p] (id)}
        <button type="button" class="pre" class:on={name === (p.title || id)} data-p={id} aria-pressed={name === (p.title || id)}
          title={tip(p.values || p)} onclick={() => choosePreset(id)}>{p.title || id}</button>
      {/each}
      {#if name === t("preset.custom")}<span class="pre on custom" aria-label={t("agentTab.isCustom")}>{t("preset.custom")}</span>{/if}
    </div>
  {/if}
  <SchemaFields schema={sc} values={{ ...defaults(sc), ...draft.settings.values }} onchange={setField} />
{/if}
<AgentList />
