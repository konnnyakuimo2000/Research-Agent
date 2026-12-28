#!/usr/bin/env bash
# backup.sh の写しから戻す。
#
#   scripts/restore.sh backups/research-agent-YYYYMMDD-HHMMSS.tar.gz
#
# 写しはまず別のフォルダーに展開して確かめる（backup.sh の写しの印と形式の版、tar が開けるか、SQLite が壊れていないか）。確かめられたときだけ
# 今の記録（runs/）を runs.before-restore-<日時>/ に移して入れ替える。壊れた写しなら、今の記録はそのまま残る。
# 写しの .env は .env と同じフォルダーの .env.restored として置く（今の .env は変えない。使うなら見比べて手で移す）。
source "$(dirname "$0")/lib.sh"
file="${1:-}"
[ -f "$file" ] || die "写しのファイルを指定してください（scripts/restore.sh backups/xxx.tar.gz）"
wait_docker
image_exists || die "イメージ $(image_name) がありません（scripts/start.sh --build）"
# 確かめられなければ止まっていると見なさない（前は docker compose が失敗しても「止まっている」として進めた）
running="$(dc ps -q)" || die "動いているかを確かめられませんでした（docker compose ps が失敗）。今の記録はそのままです"
[ -z "$running" ] || die "動いています。先に scripts/stop.sh で止めてください"

data="$(data_dir)"; data="${data%/}"
stamp="$(date +%Y%m%d-%H%M%S)"
parent="$(dirname "$data")"; mkdir -p "$parent"
parentabs="$(abs_dir "$parent")"
stage="$data.restoring-$stamp"; stagename="$(basename "$stage")"
fileabs="$(abs_dir "$(dirname "$file")")/$(basename "$file")"
umask 077; mkdir "$stage"; umask 022

# 失敗したら展開しかけたものを消す（コンテナが root で書いたので、イメージの中で消す）
drop_stage() {
  [ -d "$stage" ] || return 0
  docker run --rm --network none -v "$parentabs:/p" "$(image_name)" rm -rf "/p/$stagename" >/dev/null 2>&1 || rm -rf "$stage" 2>/dev/null \
    || warn "展開しかけたフォルダー $stage を消せませんでした（手で消してください）"
}
trap drop_stage EXIT

# 展開して確かめる: tar が最後まで読めること、backup.sh の写しであること（印と形式の版。印より前の写しは
# 一覧の SQLite があること）、SQLite がすべて integrity_check を通ること
docker run --rm --network none -v "$parentabs:/p" -v "$fileabs:/backup.tar.gz:ro" "$(image_name)" sh -c "
  set -e
  tar xzf /backup.tar.gz -C '/p/$stagename'
  [ -n \"\$(ls -A '/p/$stagename')\" ] || { echo '写しが空です' >&2; exit 1; }
  mark='/p/$stagename/.research-agent-backup'
  if [ -f \"\$mark\" ]; then
    grep -qx 'format=1' \"\$mark\" || { echo 'この版では読めない形式の写しです（scripts/update.sh で新しくしてから戻してください）' >&2; exit 1; }
    rm -f \"\$mark\"
  elif [ ! -f '/p/$stagename/gateway.sqlite' ]; then
    echo 'Research-Agent の写し（scripts/backup.sh で作ったもの）ではありません' >&2; exit 1
  fi
  find '/p/$stagename' -name '*.sqlite' -type f | while read -r db; do
    python3 -c 'import pathlib, sqlite3, sys
r = sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri() + \"?mode=ro\", uri=True).execute(\"pragma integrity_check\").fetchone()[0]
sys.exit(0 if r == \"ok\" else \"SQLite が壊れています: \" + sys.argv[1] + \" (\" + r + \")\")' \"\$db\"
  done
  if [ -f '/p/$stagename/.env.for-backup' ]; then chown $(id -u):$(id -g) '/p/$stagename/.env.for-backup'; chmod 600 '/p/$stagename/.env.for-backup'; fi
" || die "写しを確かめられませんでした（壊れているか、この写しではない）。今の記録はそのままです"

env_saved=""
if [ -f "$stage/.env.for-backup" ]; then
  env_saved="$(dirname "$RA_ENV_FILE")/.env.restored"
  mv "$stage/.env.for-backup" "$env_saved" || die "写しの .env を $env_saved に置けませんでした。今の記録はそのままです"
fi

# 入れ替え。途中で失敗したら元に戻す
keep=""
if [ -e "$data" ]; then
  keep="$data.before-restore-$stamp"
  mv "$data" "$keep" || die "今の記録を $keep に移せませんでした。今の記録はそのままです"
fi
if ! mv "$stage" "$data"; then
  [ -z "$keep" ] || mv "$keep" "$data" || warn "元の記録は $keep にあります（$data に戻してください）"
  die "戻せませんでした。今の記録はそのままです"
fi
[ -z "$keep" ] || say "今の記録は $keep に移しました"
[ -z "$env_saved" ] || say "写しの .env は $env_saved に置きました（今の ${RA_ENV_FILE} は変えていません）"
say "戻しました。scripts/start.sh で起動してください"
