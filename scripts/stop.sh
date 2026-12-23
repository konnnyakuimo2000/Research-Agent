#!/usr/bin/env bash
# 止める。記録（runs/）・設定（.env）・モデルの鍵はそのまま残る。
#
#   scripts/stop.sh          コンテナを止める（次の scripts/start.sh ですぐ戻る）
#   scripts/stop.sh --down   コンテナを消す（イメージと記録は残る。Open WebUI のボリュームも残る）
source "$(dirname "$0")/lib.sh"
wait_docker
case "${1:-}" in
  --down) dc --profile lab down ;;
  "") dc --profile lab stop ;;
  *) die "知らない引数: $1" ;;
esac
say "止めました（記録は $(data_dir) に残っています）"
