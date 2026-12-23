#!/usr/bin/env bash
# Codespace を作ったとき（1 回）。何度実行しても同じ結果になる（scripts/bootstrap.sh）
set -euo pipefail
cd "$(dirname "$0")/.."
log="${TMPDIR:-/tmp}/research-agent-setup.log"
echo "Research-Agent の準備を始めます（初回は 5〜10 分。記録: $log）"
bash scripts/bootstrap.sh 2>&1 | tee "$log"
