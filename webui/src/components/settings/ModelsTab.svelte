<!-- 設定のパネルの「モデル」: 全役割共通の選択・役割ごとの上書き・最終的な割り当て。外部に送るなら料金とともに知らせる -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { agents, catalog } from "../../stores/state.ts";
  import { editDraft, panel } from "../../panels/settings.ts";
  import { mTitle, modelOf, priceText, resolveModels, roleDefault, roleList, whyNot } from "../../panels/models.ts";
  import StatusDot from "./StatusDot.svelte";

  const draft = $derived($panel.draft!);
  const choice = $derived(draft.models);
  const roles = $derived.by(() => { void $agents; return roleList(draft.agent); });
  const rows = $derived.by(() => { void $catalog; return resolveModels(choice, draft.agent).rows; });
  const defaultIds = $derived.by(() => { void $catalog; return [...new Set(roles.map((r) => roleDefault(r.role)))]; });
  const external = $derived(rows.filter((r) => modelOf(r.id)?.external));
  const all = (id: string) => editDraft((d) => { d.models.all = id; });
  function setRole(role: string, id: string) {
    editDraft((d) => { if (id) d.models.roles[role] = id; else delete d.models.roles[role]; });
  }
</script>

{#if !$catalog}
  <p class="note">{t("models.gwDown")}</p>
{:else if !roles.length}
  <p class="note">{t("models.none")}</p>
{:else}
  <h4>{t("models.allRoles")}</h4>
  <div class="opts">
    <button type="button" class="opt" class:on={!choice.all} data-all="" aria-pressed={!choice.all} onclick={() => all("")}>
      <span class="ot">{t("models.default")}</span>
      <span class="os">{defaultIds.length === 1 ? t("models.defaultOne", { name: mTitle(defaultIds[0]) }) : t("models.defaultPerRole")}</span>
    </button>
    {#each $catalog.models as m (m.id)}
      {@const why = whyNot(m, roles)}
      <button type="button" class="opt" class:on={choice.all === m.id} data-all={m.id} aria-pressed={choice.all === m.id} disabled={!!why}
        onclick={() => all(m.id)}>
        <span class="ot"><StatusDot id={m.id} />{m.title}{#if m.external}<span class="ext">{t("models.external")}</span>{/if}</span>
        <span class="os">{why ? t("models.cannot", { why }) : `${m.external ? t("models.external") : t("models.local")} · ${priceText(m)}`}</span>
      </button>
    {/each}
  </div>
  <h4>{t("models.override")}</h4>
  {#each roles as r (r.role)}
    <label class="rrow"><span>{r.title}{#if r.needs?.length}<small>{t("models.needs", { needs: r.needs.join(t("list.sep")) })}</small>{/if}</span>
      <select data-role={r.role} onchange={(e) => setRole(r.role, (e.currentTarget as HTMLSelectElement).value)}>
        <option value="">{t("models.sameAsAbove")}</option>
        {#each $catalog.models as m (m.id)}
          {@const why = whyNot(m, [r])}
          <option value={m.id} selected={choice.roles[r.role] === m.id} disabled={!!why}>{m.title}{m.external ? t("model.externalMark") : ""}{why ? ` (${t("models.cannot", { why })})` : ""}</option>
        {/each}
      </select>
    </label>
  {/each}
  <h4>{t("models.final")}</h4>
  <table class="usage assign"><thead><tr><th>{t("models.role")}</th><th>{t("models.used")}</th><th>{t("models.memo")}</th></tr></thead><tbody>
    {#each rows as r (r.role)}
      <tr><td>{r.title}</td><td>{mTitle(r.id)}{#if modelOf(r.id)?.external}<span class="ext">{t("models.external")}</span>{/if}</td>
        <td>{r.why ? t("models.unusable", { name: mTitle(r.asked), why: r.why }) : r.asked ? t("models.chosen") : t("models.default")}</td></tr>
    {/each}
  </tbody></table>
  <p class="since">{t("models.addHint")}</p>
  {#if external.length}
    <p class="note warn">{t("models.sendWarn", { names: [...new Set(external.map((r) => mTitle(r.id)))].join(t("list.sep")), prices: [...new Set(external.map((r) => `${mTitle(r.id)} ${priceText(modelOf(r.id))}`))].join(" / ") })}</p>
  {/if}
{/if}
