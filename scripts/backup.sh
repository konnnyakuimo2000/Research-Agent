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
#
# 途中で失敗しても、秘密の値の一時ファイルや作りかけの写しは残さない（作業用のフォルダーで作り、
# 中身を確かめてから正式な名前で置く）。
source "$(dirname "$0")/lib.sh"
umask 077
out="${1:-backups}"
mkdir -p "$out"; chmod 700 "$out" 2>/dev/null || true
data="$(abs_dir "$(data_dir)")"
outabs="$(abs_dir "$out")"
name="research-agent-$(date +%Y%m%d-%H%M%S).tar.gz"
wait_docker
image_exists || die "イメージ $(image_name) がありません（scripts/start.sh --build）"

work="$(mktemp -d "$outabs/.backup-XXXXXX")"
workabs="$(abs_dir "$work")"
# 終わり方によらず作業用のフォルダーを消す（コンテナが root で書いたものもあるので、消せなければイメージの中で消す）
cleanup() {
  rm -rf "$work" 2>/dev/null \
    || docker run --rm --network none -v "$outabs:/out" "$(image_name)" rm -rf "/out/$(basename "$work")" >/dev/null 2>&1 \
    || warn "作業用のフォルダー $work を消せませんでした（秘密の値を含みます。手で消してください）"
}
trap cleanup EXIT

# この写しの印と形式の版（restore.sh が、ほかの tar.gz を戻さないように確かめる）
printf 'format=1\ncreated=%s\n' "$(date +%Y-%m-%dT%H:%M:%S%z)" > "$work/.research-agent-backup"
with_env=""
if [ -f "$RA_ENV_FILE" ]; then
  cp "$RA_ENV_FILE" "$work/.env.for-backup" || die "設定 ${RA_ENV_FILE} を写せませんでした"
  with_env="-C /out .env.for-backup"
else
  warn "設定 ${RA_ENV_FILE} がないので、記録だけを写します"
fi
docker run --rm --network none -v "$data:/data:ro" -v "$workabs:/out" "$(image_name)" \
  sh -c "umask 077; tar czf /out/$name -C /data . -C /out .research-agent-backup $with_env && chown $(id -u):$(id -g) /out/$name" \
  || die "写しを作れませんでした（記録の置き場 $data を読めるか、空きがあるか）"

# 開けるか（gzip と tar が壊れていないか）と、.env が入ったかを確かめてから置く
list="$(docker run --rm --network none -v "$workabs:/out:ro" "$(image_name)" tar tzf "/out/$name")" \
  || die "作った写しを読めませんでした（壊れています）"
printf '%s\n' "$list" | grep -qx '\(\./\)\{0,1\}\.research-agent-backup' || die "写しに印が入っていません"
if [ -n "$with_env" ]; then
  printf '%s\n' "$list" | grep -qx '\(\./\)\{0,1\}\.env\.for-backup' || die "写しに設定 ${RA_ENV_FILE} が入っていません"
fi
chmod 600 "$work/$name" 2>/dev/null || true
mv "$work/$name" "$outabs/$name" || die "写しを $out に置けませんでした"
say "写しを作りました: $out/$name（$(du -h "$outabs/$name" | cut -f1)。秘密の値を含みます）"
say "Codespace の外に持ち出すには: エクスプローラーでファイルを右クリック →「ダウンロード」"
