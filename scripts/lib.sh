# scripts/*.sh が読み込む共通の部品（単独では実行しない）。Linux・macOS・WSL・GitHub Codespaces の bash 向け。
# Windows の PowerShell からは docker compose を直接使う（docs/setup.md）。
#
# 変えられる値（環境変数）
#   COMPOSE_PROJECT_NAME  compose のプロジェクト名（既定 research-agent。前からの名前）
#   RA_ENV_FILE           設定ファイル（既定 .env）
#   RA_DATA_DIR           記録の置き場（既定 ./runs）
#   HUB_PORT              画面のポート（既定 8100）

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-research-agent}"
# Windows の Git Bash が docker の引数の /app/... を C:/Program Files/Git/app/... に書き換えないように（ほかでは効かない）
export MSYS_NO_PATHCONV=1
RA_ENV_FILE="${RA_ENV_FILE:-.env}"
# 最小の構成（Codespaces の既定）。open-webui と caddy は頼んだときだけ
CORE_SERVICES=(webui model-gateway agent-research agent-research-v2 agent-chat searxng)

say()  { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
warn() { printf '注意: %s\n' "$*" >&2; }
die()  { printf '誤り: %s\n' "$*" >&2; exit 1; }

# .env の値を読む（source しない。引用符は外す）。環境変数があればそちらが優先（compose と同じ）
env_value() {
  local name="$1" v=""
  if [ -n "${!name:-}" ]; then printf '%s' "${!name}"; return; fi
  if [ -f "$RA_ENV_FILE" ]; then
    v="$(sed -n "s/^[[:space:]]*${name}[[:space:]]*=//p" "$RA_ENV_FILE" | tail -n 1 | tr -d '\r')"
    v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
  fi
  printf '%s' "$v"
}

dc() {
  if [ -f "$RA_ENV_FILE" ]; then docker compose --env-file "$RA_ENV_FILE" "$@"; else docker compose "$@"; fi
}

image_name() { local v; v="$(env_value RA_IMAGE)"; printf '%s' "${v:-research-agent:local}"; }
hub_port()   { local v; v="$(env_value HUB_PORT)"; printf '%s' "${v:-8100}"; }
data_dir()   { local v; v="$(env_value RA_DATA_DIR)"; printf '%s' "${v:-./runs}"; }

# フォルダーの絶対パス（docker の -v に渡す形。Windows の Git Bash では C:/... の形）
abs_dir() { (cd "$1" && { pwd -W 2>/dev/null || pwd; }); }

in_codespaces() { [ "${CODESPACES:-}" = "true" ]; }

# 画面の住所（Codespaces では転送の HTTPS の URL。ブラウザに localhost を決め打ちしない）
ui_url() {
  local port; port="$(hub_port)"
  if in_codespaces && [ -n "${CODESPACE_NAME:-}" ] && [ -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-}" ]; then
    printf 'https://%s-%s.%s/ui/' "$CODESPACE_NAME" "$port" "$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
  else
    printf 'http://localhost:%s/ui/' "$port"
  fi
}

# Docker のエンジンが応答するまで待つ（Codespaces の docker-in-docker は、起動の直後は少し遅れる）
wait_docker() {
  command -v docker >/dev/null 2>&1 || die "docker コマンドがありません（Docker Desktop か Docker Engine を入れてください）"
  local i
  for i in $(seq 1 60); do
    docker info >/dev/null 2>&1 && return 0
    [ "$i" = 1 ] && say "Docker のエンジンを待っています…"
    sleep 2
  done
  die "Docker のエンジンに接続できません（Docker Desktop が止まっていないか、docs/troubleshooting.md）"
}

check_compose() {
  local v major minor
  v="$(docker compose version --short 2>/dev/null)" || die "docker compose（v2）がありません"
  v="${v#v}"; major="${v%%.*}"; minor="${v#*.}"; minor="${minor%%.*}"
  if [ "$major" -lt 2 ] || { [ "$major" = 2 ] && [ "$minor" -lt 20 ]; }; then
    die "docker compose $v は古すぎます（2.20 以上が要ります）"
  fi
}

# vendor/agent-hub（git submodule）。なければ親リポジトリが決めたコミットで取る（最新には追従しない）
ensure_submodule() {
  if [ -f vendor/agent-hub/hub/pyproject.toml ]; then
    if command -v git >/dev/null 2>&1 && git rev-parse --git-dir >/dev/null 2>&1; then
      case "$(git submodule status vendor/agent-hub 2>/dev/null | cut -c1)" in
        +) warn "vendor/agent-hub が親リポジトリの決めたコミットと違います（git submodule update で戻せます）" ;;
      esac
    fi
    return 0
  fi
  command -v git >/dev/null 2>&1 || die "vendor/agent-hub がありません。git がないので取れません"
  git rev-parse --git-dir >/dev/null 2>&1 || die "vendor/agent-hub がありません（git clone --recurse-submodules で取り直してください）"
  say "vendor/agent-hub（Agent Hub）を取ります（親リポジトリが決めたコミット）"
  git submodule sync --recursive >/dev/null
  git submodule update --init --recursive
  [ -f vendor/agent-hub/hub/pyproject.toml ] || die "vendor/agent-hub を取れませんでした（ネットワークか、決めたコミットがまだ公開されていない）"
}

image_exists() { docker image inspect "$(image_name)" >/dev/null 2>&1; }

build_image() {
  step "イメージを作ります（$(image_name)。初回は数分かかります）"
  DOCKER_BUILDKIT=1 dc build webui
}

# 画面が応答するまで待つ（/health）
wait_hub() {
  local port i; port="$(hub_port)"
  for i in $(seq 1 90); do
    if curl -fsS "http://127.0.0.1:${port}/health" >/dev/null 2>/dev/null; then return 0; fi
    sleep 2
  done
  return 1
}

print_access() {
  local key_hint
  if [ -n "${AGENT_API_KEY:-}" ]; then key_hint="Codespaces の Secret（または環境変数）AGENT_API_KEY の値"
  else key_hint="${RA_ENV_FILE} の AGENT_API_KEY の値（エディタで ${RA_ENV_FILE} を開いてコピー）"; fi
  say ""
  say "Research-Agent の画面: $(ui_url)"
  if in_codespaces; then
    say "  Codespaces: 下の「ポート」タブの $(hub_port) の地球儀のアイコンでも開けます"
    if [ -z "$(env_value AGENT_API_KEY)" ]; then
      say "  鍵の入力は要りません。ポートは Private のまま使ってください（Public にすると、誰でもあなたの API キーで使えてしまいます）"
    fi
  fi
  if [ -n "$(env_value AGENT_API_KEY)" ]; then say "  鍵を聞かれたら: ${key_hint}"; fi
  say "  モデルは、画面のチャットの上の「モデルを設定する」で API キーを貼って選びます（docs/codespaces.md）"
}
