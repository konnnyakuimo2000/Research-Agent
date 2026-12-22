<!-- 設定のパネルの「表示」: 言語・ペインの幅を既定に戻す・作業の知らせ（OS の通知） -->
<script lang="ts">
  import { LANGS, lang, setLang, t } from "../../i18n/index.ts";
  import type { Lang } from "../../i18n/index.ts";
  import { panel, setNotice } from "../../panels/settings.ts";
  import { resetWidths, widthsText } from "../../panels/layout.ts";
  import { notifyState, setNotify } from "../../panels/notify.ts";

  let text = $state(widthsText());
  function reset() { resetWidths(); text = widthsText(); setNotice(t("display.widthsReset")); }
  // 許可を断られた・閉じられたときは、切り替えを戻す（状態が変わらないと、部品は欄を描き直さないため）
  async function toggle(e: Event) {
    const box = e.currentTarget as HTMLInputElement;
    box.checked = (await setNotify(box.checked)) === "on";
  }
  const NOTE: Record<string, string> = {
    on: t("display.notifyOn"),
    off: "",
    denied: t("display.notifyDenied"),
    unsupported: t("display.notifyUnsupported"),
  };
</script>

{#if $panel.notice}<p class="notice" role="status">{$panel.notice}</p>{/if}
<label class="rrow"><span>{t("display.language")}</span>
  <select id="langSelect" onchange={(e) => setLang((e.currentTarget as HTMLSelectElement).value as Lang)}>
    {#each LANGS as [id, label] (id)}<option value={id} selected={id === lang()}>{label}</option>{/each}
  </select>
</label>

<h4>{t("display.widths")}</h4>
<p class="note">{t("display.widthsNote")}</p>
<p class="since">{text}</p>
<div class="fbtns"><button type="button" id="resetWidths" onclick={reset}>{t("display.resetWidths")}</button></div>

<h4>{t("display.notify")}</h4>
<label class="frow bool"><span>{t("display.notifyToggle")}</span>
  <input type="checkbox" id="notifyToggle" checked={$notifyState === "on"} disabled={$notifyState === "unsupported"}
    onchange={toggle}>
</label>
{#if NOTE[$notifyState]}<p class="since">{NOTE[$notifyState]}</p>{/if}
