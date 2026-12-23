#!/usr/bin/env bash
# backup.sh の写しから戻す。
#
#   scripts/restore.sh backups/research-agent-YYYYMMDD-HHMMSS.tar.gz
#
# 今の記録（runs/）は消さずに、runs.before-restore-<日時>/ に移してから戻す。
# 写しの .env は .env と同じフォルダーの .env.restored として置く（今の .env は変えない。使うなら見比べて手で移す）。
source "$(dirname "$0")/lib.sh"
file="${1:-}"
[ -f "$file" ] || die "写しのファイルを指定してください（scripts/restore.sh backups/xxx.tar.gz）"
wait_docker
image_exists || die "イメージ $(image_name) がありません（scripts/start.sh --build）"
running="$(dc ps -q 2>/dev/null || true)"
[ -z "$running" ] || die "動いています。先に scripts/stop.sh で止めてください"
data="$(data_dir)"
if [ -d "$data" ]; then
  keep="${data%/}.before-restore-$(date +%Y%m%d-%H%M%S)"
  mv "$data" "$keep"; say "今の記録は $keep に移しました"
fi
mkdir -p "$data"
dataabs="$(abs_dir "$data")"; fileabs="$(abs_dir "$(dirname "$file")")/$(basename "$file")"
docker run --rm --network none -v "$dataabs:/data" -v "$fileabs:/backup.tar.gz:ro" "$(image_name)" \
  sh -c 'tar xzf /backup.tar.gz -C /data && if [ -f /data/.env.for-backup ]; then mv /data/.env.for-backup /data/.env.restored; fi'
if [ -f "$data/.env.restored" ]; then
  docker run --rm -v "$dataabs:/data" "$(image_name)" sh -c "chown $(id -u):$(id -g) /data/.env.restored && chmod 600 /data/.env.restored"
  dest="$(dirname "$RA_ENV_FILE")/.env.restored"
  mv "$data/.env.restored" "$dest"
  say "写しの .env は $dest に置きました（今の ${RA_ENV_FILE} は変えていません）"
fi
say "戻しました。scripts/start.sh で起動してください"
