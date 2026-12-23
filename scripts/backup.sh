#!/usr/bin/env bash
# 記録の写しを作る（Codespace を消すと /workspaces の中身も消えるので、その前に）。
#
#   scripts/backup.sh [保存先のフォルダー]      既定は backups/（git 管理外）
#
# 入るもの: 記録の置き場（runs/: 依頼の一覧の SQLite・イベント・報告・添付ファイル・LLM とのやり取り・費用・
#           画面から入れたモデルの鍵 runs/.secrets）と .env（秘密の値を含む）。
# 写しは秘密の値を含むので、持ち主だけが読める権限で作る。GitHub などに上げないこと。
# 動いている調査の途中の状態は、止めてからのほうが確か（scripts/stop.sh）。
# コンテナが root で書いたファイルも読めるように、tar はイメージの中で動かす。
source "$(dirname "$0")/lib.sh"
out="${1:-backups}"
mkdir -p "$out"; chmod 700 "$out" 2>/dev/null || true
data="$(abs_dir "$(data_dir)")"
outabs="$(abs_dir "$out")"
name="research-agent-$(date +%Y%m%d-%H%M%S).tar.gz"
wait_docker
image_exists || die "イメージ $(image_name) がありません（scripts/start.sh --build）"
cp "$RA_ENV_FILE" "$outabs/.env.for-backup" 2>/dev/null || true
docker run --rm --network none -v "$data:/data:ro" -v "$outabs:/out" "$(image_name)" \
  sh -c "umask 077; tar czf /out/$name -C /data . \$( [ -f /out/.env.for-backup ] && echo '-C /out .env.for-backup' ) && chown $(id -u):$(id -g) /out/$name"
rm -f "$outabs/.env.for-backup"
[ -s "$outabs/$name" ] || die "写しを作れませんでした（$outabs）"
chmod 600 "$outabs/$name" 2>/dev/null || true
say "写しを作りました: $out/$name（$(du -h "$outabs/$name" | cut -f1)。秘密の値を含みます）"
say "Codespace の外に持ち出すには: エクスプローラーでファイルを右クリック →「ダウンロード」"
