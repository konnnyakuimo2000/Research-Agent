#!/usr/bin/env bash
# 起動する（何度実行してもよい。動いているものはそのまま）。Codespaces では開くたびに自動で動く（.devcontainer/post-start.sh）。
#
#   scripts/start.sh                     最小の構成（webui・model-gateway・agent-*・searxng）
#   scripts/start.sh --with-openwebui    Open WebUI も（http://localhost:3000。大きなイメージを取るので初回は時間がかかる）
#   scripts/start.sh --build             イメージを作り直してから（コードを更新したとき。キャッシュが効くので差分だけ）
#   scripts/start.sh --no-build          イメージがなくても作らない（bootstrap.sh から）
source "$(dirname "$0")/lib.sh"

BUILD=auto
SERVICES=("${CORE_SERVICES[@]}")
for a in "$@"; do
  case "$a" in
    --build) BUILD=yes ;;
    --no-build) BUILD=no ;;
    --with-openwebui) SERVICES+=(open-webui) ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) die "知らない引数: $a" ;;
  esac
done

wait_docker
[ -f vendor/agent-hub/hub/pyproject.toml ] || die "vendor/agent-hub がありません（scripts/bootstrap.sh を先に）"
[ -f "$RA_ENV_FILE" ] || die "${RA_ENV_FILE} がありません（scripts/bootstrap.sh を先に）"
if [ -z "$(env_value SEARXNG_SECRET)" ]; then die "SEARXNG_SECRET がありません（scripts/bootstrap.sh が作ります）"; fi

if [ "$BUILD" = yes ] || { [ "$BUILD" = auto ] && ! image_exists; }; then build_image; fi
image_exists || die "イメージ $(image_name) がありません（scripts/start.sh --build）"

step "起動: ${SERVICES[*]}"
# --no-build: イメージは上で用意した（compose が同じイメージを何度も作らないように）
dc up -d --no-build "${SERVICES[@]}"

step "準備ができるのを待っています"
if wait_hub; then
  say "  画面が応答しました"
else
  warn "画面が 3 分たっても応答しません。scripts/status.sh と docker compose logs webui model-gateway を見てください"
  dc ps
  exit 1
fi
print_access
