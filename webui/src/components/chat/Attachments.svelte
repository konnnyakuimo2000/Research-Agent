<!-- 入力欄の添付（docs/research_agent_v2_spec.md 8.1）。ファイルを受け付けるエージェント（名乗りの files）のときだけ、選ぶボタンを出す。
     チャットの上に落とす・貼り付けるのでもよい。答えを待っている間は出さない -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { agents, live, nextAgent } from "../../stores/state.ts";
  import { attach, attachments, detach, infoText } from "../../core/files.ts";

  let { pane }: { pane: HTMLElement } = $props();
  let picker: HTMLInputElement | undefined = $state();
  let over = $state(false);
  const rules = $derived($agents[$nextAgent]?.files || null);
  const answering = $derived(!!$live.waitingRun);
  const usable = $derived(!!rules && !answering);

  function add(list: FileList | File[] | null | undefined) { if (usable && list?.length) attach([...list], $nextAgent); }
  const hasFiles = (ev: DragEvent) => !!ev.dataTransfer?.types.includes("Files");

  $effect(() => {
    const on: [string, (ev: any) => void][] = [
      ["dragover", (ev: DragEvent) => { if (usable && hasFiles(ev)) { ev.preventDefault(); over = true; } }],
      ["dragleave", (ev: DragEvent) => { if (!pane.contains(ev.relatedTarget as Node)) over = false; }],
      ["drop", (ev: DragEvent) => { over = false; if (usable && hasFiles(ev)) { ev.preventDefault(); add(ev.dataTransfer?.files); } }],
      ["paste", (ev: ClipboardEvent) => { if (usable && ev.clipboardData?.files.length) { ev.preventDefault(); add(ev.clipboardData.files); } }],
    ];
    on.forEach(([t, f]) => pane.addEventListener(t, f));
    return () => on.forEach(([t, f]) => pane.removeEventListener(t, f));
  });
  $effect(() => { pane.classList.toggle("dropping", over); });
</script>

{#if $attachments.length && !answering}
  <ul class="attached" aria-label={t("attach.list")}>
    {#each $attachments as a (a.key)}
      <li class={a.state} data-name={a.name}>
        <span class="nm" title={a.name}>{a.name}</span><small>{rules ? infoText(a) : t("attach.notHere")}</small>
        <button type="button" aria-label={t("attach.removeName", { name: a.name })} title={t("attach.remove")} onclick={() => detach(a.key)}>✕</button>
      </li>
    {/each}
  </ul>
{/if}
{#if usable}
  <button type="button" class="clipbtn" aria-label={t("attach.add")} title={t("attach.addTitle")} onclick={() => picker?.click()}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11.5l-7.6 7.6a5 5 0 0 1-7.1-7.1l8-8a3.4 3.4 0 0 1 4.8 4.8l-8 8a1.7 1.7 0 0 1-2.4-2.4l7.4-7.4"/></svg>
  </button>
  <input bind:this={picker} type="file" multiple hidden accept={rules?.accept.join(",")} data-attach
    onchange={(e) => { add(e.currentTarget.files); e.currentTarget.value = ""; }}>
{/if}
