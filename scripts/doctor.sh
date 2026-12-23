#!/usr/bin/env bash
# 設定と環境を確かめる（何も変えない。外部の API・研究室の LLM には送らない）。誤りがあれば終了コード 1。
#   1. git submodule・Docker・docker compose
#   2. 設定（APP_ENV・MODEL_MODE と、その形に要る項目。src/research_agent/runtime.py）
#   3. compose の構成が展開できるか（docker compose config）
#   4. 動いていれば、各サービスの状態と画面の応答
source "$(dirname "$0")/lib.sh"
bad=0
ok()  { say "[OK] $*"; }
ng()  { say "[NG] $*"; bad=1; }

step "Agent Hub（vendor/agent-hub）"
if [ -f vendor/agent-hub/hub/pyproject.toml ]; then
  ok "あります（$(git submodule status vendor/agent-hub 2>/dev/null | awk '{print $1}' | cut -c1-12)）"
else ng "ありません（scripts/bootstrap.sh か git submodule update --init）"; fi

step "Docker"
if docker info >/dev/null 2>&1; then
  ok "エンジン $(docker version --format '{{.Server.Version}}' 2>/dev/null)・$(docker compose version --short 2>/dev/null)"
else ng "Docker のエンジンに接続できません"; fi

step "設定（${RA_ENV_FILE}）"
if [ -f "$RA_ENV_FILE" ]; then
  perm="$(stat -c '%a' "$RA_ENV_FILE" 2>/dev/null || true)"
  case "$perm" in ""|600|400) ok "${RA_ENV_FILE} があります" ;; *) say "[注意] ${RA_ENV_FILE} の権限が ${perm}（chmod 600 ${RA_ENV_FILE} を勧めます）" ;; esac
else ng "${RA_ENV_FILE} がありません（scripts/bootstrap.sh）"; fi
# runtime.py をイメージの中の Python で動かす（この PC に Python がなくてよい）。.env と、上書きする環境変数を渡す
if image_exists; then
  args=(--rm --network none)
  [ -f "$RA_ENV_FILE" ] && args+=(--env-file "$RA_ENV_FILE")
  for v in APP_ENV MODEL_MODE CODESPACES VL_BASE_URL AGENT_API_KEY SEARXNG_SECRET LAB_HOST HUB_PORT; do
    [ -n "${!v:-}" ] && args+=(-e "$v")
  done
  if docker run "${args[@]}" "$(image_name)" /app/.venv/bin/python -m research_agent.runtime; then ok "実行の形と必須の項目"
  else ng "設定に誤りがあります（上の「誤り」）"; fi
elif command -v uv >/dev/null 2>&1; then
  if uv run --quiet python -m research_agent.runtime; then ok "実行の形と必須の項目"; else ng "設定に誤りがあります"; fi
else say "[--] イメージも uv もないので、設定の中身は確かめていません（scripts/bootstrap.sh の後にもう一度）"; fi

step "compose の構成"
if dc config -q 2>/dev/null; then ok "docker compose config"; else ng "docker compose config が失敗しました"; dc config -q || true; fi

step "サービス"
if docker info >/dev/null 2>&1 && [ -n "$(dc ps -q 2>/dev/null)" ]; then
  dc ps --format '  {{.Service}}: {{.State}} {{.Health}}'
  unhealthy="$(dc ps --format '{{.Service}} {{.Health}}' | awk '$2=="unhealthy"{print $1}')"
  [ -z "$unhealthy" ] || ng "準備ができていないサービス: $unhealthy（docker compose logs $unhealthy）"
  if curl -fsS "http://127.0.0.1:$(hub_port)/health" >/dev/null 2>/dev/null; then ok "画面が応答します: $(ui_url)"
  else ng "画面が応答しません"; fi
else say "[--] 動いていません（scripts/start.sh）"; fi

[ "$bad" = 0 ] && say $'\n問題は見つかりませんでした' || say $'\n直すところがあります（docs/troubleshooting.md）'
exit "$bad"
