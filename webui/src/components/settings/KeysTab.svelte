<!-- 設定のパネルの「モデルを足す」: ローカルのサーバー（OpenAI 互換の URL。Ollama・LM Studio など）か、外部の Web API の鍵を入れる。
     鍵は鍵の形から提供元を判別し、その提供元のモデル一覧で確かめてから、
     選んだモデルを窓口に足す（modelgw/keys.py）。鍵はモデルの窓口だけが持ち、画面には末尾 4 文字だけが返る。
     入れた鍵は、足すか「やめる」までこの部品の中だけに持つ（ブラウザには保存しない） -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { onMount } from "svelte";
  import { api } from "../../core/api.ts";
  import { loadModels } from "../../panels/models.ts";

  interface KeyModel { model: string; title: string; capabilities: string[] | null; price?: Record<string, number>; context_tokens?: number }
  interface Pick { title: string; capabilities: string[]; price: Record<string, number>; context_tokens: number }
  const SHOW = 60;                     // 一覧に出すモデルの数（多い提供元は絞り込みで探す）
  const capLabel: Record<string, string> = { vision: t("keys.capVision"), json_schema: t("keys.capJson") };

  let list = $state<any[] | null>(null), loadError = $state("");
  let checked = $state<{ provider_title: string; models: KeyModel[] } | null>(null);
  let keyInput = $state(""), pendingKey = "", picks = $state<Record<string, Pick>>({}), filter = $state("");
  let busy = $state(""), message = $state(""), problem = $state("");
  // どちらで足すか: ローカルのサーバー（URL と任意の鍵）か、商用 API の鍵（docs/oss_webui_design.md 6）
  let source = $state<"local" | "key">("local"), urlInput = $state(""), pendingUrl = "";
  const local = $derived(source === "local");

  const shown = $derived(checked ? checked.models.filter((m) => !filter || (m.model + " " + m.title).toLowerCase().includes(filter.toLowerCase())) : []);
  const chosen = $derived(Object.keys(picks));

  async function loadKeys() {
    try { list = (await api("/api/models/keys")).keys || []; loadError = ""; }
    catch (err) { list = []; loadError = (err as Error).message; }
  }
  onMount(loadKeys);
  function reset() { checked = null; pendingKey = ""; pendingUrl = ""; picks = {}; filter = ""; busy = ""; keyInput = ""; urlInput = ""; }
  function choose(s: "local" | "key") { if (source !== s) { reset(); message = ""; problem = ""; source = s; } }

  async function check() {
    const key = keyInput.trim(), url = urlInput.trim();
    if (local ? !url : !key) { problem = t(local ? "local.enterUrl" : "keys.enterKey"); return; }
    busy = "check"; problem = ""; message = "";
    try {
      if (local) { const r = await api("/api/models/local/check", { url, key }); checked = { provider_title: t("local.title"), models: r.models }; pendingUrl = r.url; }
      else checked = await api("/api/models/keys/check", { key });
      pendingKey = key; picks = {};
    }
    catch (err) { problem = (err as Error).message; checked = null; }
    busy = "";
  }
  function pick(m: KeyModel, on: boolean) {
    if (on) picks[m.model] = { title: m.title, capabilities: [...(m.capabilities || [])], price: { ...(m.price || {}) }, context_tokens: m.context_tokens || 0 };
    else delete picks[m.model];
  }
  function cap(model: string, c: string, on: boolean) {
    const p = picks[model];
    p.capabilities = on ? [...new Set([...p.capabilities, c])] : p.capabilities.filter((x) => x !== c);
  }
  function price(model: string, field: string, value: string) {
    const p = picks[model];
    if (value === "") delete p.price[field]; else p.price[field] = +value;
  }
  async function add() {
    const models = Object.entries(picks).map(([model, p]) => ({ model, ...p }));
    const missing = models.filter((m) => m.price.input_per_mtok == null || m.price.output_per_mtok == null);
    if (missing.length && !local) { problem = t("keys.enterPrices", { names: missing.map((m) => m.title).join(t("list.sep")) }); return; }
    busy = "add"; problem = "";
    try {
      const entry = local ? await api("/api/models/local", { url: pendingUrl, key: pendingKey, models: $state.snapshot(models) })
        : await api("/api/models/keys", { key: pendingKey, models: $state.snapshot(models) });
      message = t("keys.added", { provider: entry.provider_title, n: entry.models.length });
      reset(); await loadModels(); await loadKeys();
    } catch (err) { problem = (err as Error).message; busy = ""; }
  }
  async function remove(k: any) {
    if (!window.confirm(t("keys.confirmRemove", { provider: k.provider_title, key: k.key, n: k.models.length }))) return;
    try { await api(`/api/models/keys/${encodeURIComponent(k.id)}`, undefined, "DELETE"); message = t("keys.removed", { provider: k.provider_title }); problem = ""; }
    catch (err) { problem = (err as Error).message; }
    await loadModels(); await loadKeys();
  }
  const num = (v: unknown) => (v == null || v === "" ? "" : String(v));
  const value = (e: Event) => (e.currentTarget as HTMLInputElement);
</script>

<p class="note">{t("local.intro")}</p>
<h4>{t("keys.current")}</h4>
{#if list === null}
  <p class="note">{t("common.loading")}</p>
{:else if loadError}
  <p class="ngline"><i class="dot ng"></i>{loadError}</p>
{:else if list.length}
  <table class="usage"><thead><tr><th>{t("keys.provider")}</th><th>{t("connect.key")}</th><th>{t("keys.models")}</th><th></th></tr></thead><tbody>
    {#each list as k (k.id)}
      <tr><td>{k.provider_title}</td><td class="mono">{k.base_url || ""}{k.base_url && k.key ? " · " : ""}{k.key}</td><td>{#each k.models as m, i (i)}{#if i}<br>{/if}{m.title}{/each}</td>
        <td><button type="button" class="linkbtn" data-remove={k.id} onclick={() => remove(k)}>{t("attach.remove")}</button></td></tr>
    {/each}
  </tbody></table>
{:else}
  <p class="note">{t("keys.noneYet")}</p>
{/if}

<h4>{t("keys.add")}</h4>
<div class="presets" role="group" aria-label={t("keys.add")}>
  <button type="button" class="pre" id="srcLocal" class:on={local} aria-pressed={local} onclick={() => choose("local")}>{t("local.title")}</button>
  <button type="button" class="pre" id="srcKey" class:on={!local} aria-pressed={!local} onclick={() => choose("key")}>{t("keys.apiKey")}</button>
</div>
<p class="since">{local ? t("local.hint") : t("keys.intro")}</p>
{#if local}
  <div class="keyrow">
    <input type="url" id="localUrl" autocomplete="off" spellcheck="false" placeholder="http://localhost:11434/v1" aria-label={t("local.url")}
      disabled={!!checked} bind:value={urlInput}>
  </div>
{/if}
<div class="keyrow">
  <input type="password" id="keyInput" autocomplete="off" spellcheck="false" placeholder={local ? t("local.keyOptional") : "sk-ant-… / sk-… / AIza… / sk-or-…"} aria-label={t("keys.apiKey")}
    disabled={!!checked} bind:value={keyInput}>
  {#if !checked}
    <button type="button" id="keyCheck" disabled={!!busy} onclick={check}>{busy === "check" ? t("connect.checking") : t("keys.check")}</button>
  {/if}
</div>
{#if problem}<p class="notice warn" role="alert">{problem}</p>{/if}
{#if message}<p class="notice" role="status">{message}</p>{/if}
{#if checked}
  <p class="spend">{t("keys.detected", { provider: checked.provider_title, n: checked.models.length })}</p>
  {#if checked.models.length > 12}
    <input type="search" id="keyFilter" placeholder={t("keys.filter")} aria-label={t("keys.filter")} bind:value={filter}>
  {/if}
  <div class="keymodels">
    {#each shown.slice(0, SHOW) as m (m.model)}
      {@const p = picks[m.model]}
      <div class="kmodel" class:on={!!p}>
        <label class="kpick"><input type="checkbox" data-pick={m.model} checked={!!p} onchange={(e) => pick(m, value(e).checked)}>
          <span>{m.title}{#if m.title !== m.model} <small class="mono">{m.model}</small>{/if}</span></label>
        {#if p}
          <div class="kdetail">
            {#if m.capabilities === null}<small class="warn">{t("keys.chooseCaps")}</small>{/if}
            <span class="kcaps">
              {#each Object.entries(capLabel) as [c, label] (c)}
                <label><input type="checkbox" data-cap={c} data-model={m.model} checked={p.capabilities.includes(c)}
                  onchange={(e) => cap(m.model, c, value(e).checked)}>{label}</label>
              {/each}
            </span>
            {#if !local}<span class="kprice">{t("keys.perM")} $<input type="number" min="0" step="any" data-price="input_per_mtok" data-model={m.model}
                value={num(p.price.input_per_mtok)} aria-label={t("keys.inPrice", { name: m.title })} onchange={(e) => price(m.model, "input_per_mtok", value(e).value)}>
              {t("keys.out")} $<input type="number" min="0" step="any" data-price="output_per_mtok" data-model={m.model}
                value={num(p.price.output_per_mtok)} aria-label={t("keys.outPrice", { name: m.title })} onchange={(e) => price(m.model, "output_per_mtok", value(e).value)}></span>
            {#if !m.price}<small>{t("keys.enterPrice")}</small>{/if}{/if}
          </div>
        {/if}
      </div>
    {/each}
    {#if shown.length > SHOW}<p class="since">{t("keys.more", { n: shown.length - SHOW })}</p>{/if}
  </div>
  <div class="fbtns">
    <button type="button" class="primary" id="keyAdd" disabled={!chosen.length || !!busy} onclick={add}>{busy === "add" ? t("keys.adding") : t("keys.addChosen", { n: chosen.length })}</button>
    <button type="button" id="keyCancel" onclick={() => { reset(); message = ""; problem = ""; }}>{t("common.cancel")}</button>
  </div>
{/if}
