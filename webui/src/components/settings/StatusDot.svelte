<!-- モデルの接続の印（窓口の一覧 API が答えたか） -->
<script lang="ts">
  import { t } from "../../i18n/index.ts";
  import { modelStatus } from "../../stores/state.ts";

  let { id }: { id: string } = $props();
  const s = $derived($modelStatus.data?.models?.[id]);
  const title = $derived(s?.ok ? t("status.listReplied", { s: s.seconds ?? "?" }) : s?.error || t("status.notCheckedShort"));
</script>

<i class="dot" class:ok={s?.ok} class:ng={s && s.ok === false} {title}></i>
