#!/usr/bin/env bash
# 初めの準備（何度実行しても同じ結果になる）。Codespaces では作成時に自動で動く（.devcontainer/post-create.sh）。
#
#   scripts/bootstrap.sh              準備して、最小の構成を起動する
#   scripts/bootstrap.sh --no-start   準備とイメージの作成だけ
#   scripts/bootstrap.sh --env-only   設定（.env）と置き場だけ（Docker を使わない）
#
# すること
#   1. vendor/agent-hub（git submodule）がなければ取る（親リポジトリが決めたコミット）
#   2. Docker と docker compose（2.20 以上）を確かめる
#   3. .env がなければ .env.example から作る。秘密の値（SEARXNG_SECRET・研究室では AGENT_API_KEY）は空か例の値のときだけ
#      ランダムに作る。すでにある値は変えない（作り直しても鍵は変わらない）。Codespaces では APP_ENV=codespaces を書く
#   4. 記録の置き場（runs/ と鍵の置き場 runs/.secrets）を作る
#   5. イメージがなければ作る（あれば作り直さない。作り直すのは scripts/start.sh --build）
#   6. 起動して、画面が応答するまで待つ。画面の住所を出す（鍵そのものは出さない）
source "$(dirname "$0")/lib.sh"

START=1 ENV_ONLY=0
for a in "$@"; do
  case "$a" in
    --no-start) START=0 ;;
    --env-only) ENV_ONLY=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) die "知らない引数: $a" ;;
  esac
done

random_hex() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# .env の 1 項目を、空か例の値のときだけ埋める。なければ末尾に足す。ほかの行は変えない
fill_env() {
  local name="$1" value="$2" current
  current="$(sed -n "s/^[[:space:]]*${name}[[:space:]]*=//p" "$RA_ENV_FILE" | tail -n 1 | tr -d '\r')"
  case "$current" in
    ""|change-me|changeme|dummy) ;;
    *) return 0 ;;
  esac
  if grep -qE "^[[:space:]]*${name}[[:space:]]*=" "$RA_ENV_FILE"; then
    # 最後の 1 行だけを置き換える（sed -i の書き方は GNU と BSD で違うので、一時ファイルを使う）
    awk -v n="$name" -v v="$value" '
      { lines[NR] = $0; if ($0 ~ "^[[:space:]]*" n "[[:space:]]*=") last = NR }
      END { for (i = 1; i <= NR; i++) print (i == last ? n "=" v : lines[i]) }' "$RA_ENV_FILE" > "$RA_ENV_FILE.tmp"
    cat "$RA_ENV_FILE.tmp" > "$RA_ENV_FILE"; rm -f "$RA_ENV_FILE.tmp"
  else
    printf '%s=%s\n' "$name" "$value" >> "$RA_ENV_FILE"
  fi
  say "  ${RA_ENV_FILE}: ${name} を作りました"
}

if [ "$ENV_ONLY" = 0 ]; then
  step "Agent Hub（vendor/agent-hub）"
  ensure_submodule

  step "Docker"
  wait_docker
  check_compose
  say "  $(docker compose version)"
fi

step "設定（${RA_ENV_FILE}）"
umask 077
if [ ! -f "$RA_ENV_FILE" ]; then
  cp .env.example "$RA_ENV_FILE"
  say "  ${RA_ENV_FILE} を .env.example から作りました"
else
  say "  ${RA_ENV_FILE} はあります（書いてある値は変えません）"
fi
chmod 600 "$RA_ENV_FILE" 2>/dev/null || true
fill_env SEARXNG_SECRET "$(random_hex)"
app_env="$(env_value APP_ENV)"
if in_codespaces && [ -z "$app_env" ]; then fill_env APP_ENV codespaces; app_env=codespaces; fi
# 研究室の HTTPS の入口は誰でも届くので、鍵（AGENT_API_KEY）を作る。Codespaces は作らない: Private のポートは
# GitHub のログインで持ち主だけが開ける（画面の HUB_TRUST_PROXY_LOGIN。docker-compose.yml）ので、鍵の入力を求めない。
# Secret（環境変数）で鍵を渡したときは、それを使う（ファイルには写さない）
if [ -n "${AGENT_API_KEY:-}" ] && { [ "$app_env" = codespaces ] || [ "$app_env" = lab ]; }; then
  say "  AGENT_API_KEY は環境変数（Codespaces の Secret）を使います"
elif [ "$app_env" = lab ]; then
  fill_env AGENT_API_KEY "$(random_hex)"
elif [ "$app_env" = codespaces ]; then
  say "  鍵（AGENT_API_KEY）は作りません。ポートを Private のまま使えば、GitHub のログインで自分だけが開けます"
fi

step "記録の置き場（$(data_dir)）"
data="$(data_dir)"
mkdir -p "$data/agent-research" "$data/agent-research-v2" "$data/.secrets"
chmod 700 "$data/.secrets" 2>/dev/null || true
say "  $data（git 管理外。Codespace を止めても・作り直しても残る。Codespace を消すと消える: scripts/backup.sh）"

[ "$ENV_ONLY" = 1 ] && exit 0

step "イメージ"
if image_exists; then say "  $(image_name) はあります（作り直すときは scripts/start.sh --build）"
else build_image; fi

if [ "$START" = 1 ]; then
  exec "$(dirname "$0")/start.sh" --no-build
fi
print_access
