#!/usr/bin/env bash
# Codespace を開くたび。止まっていたサービスを戻す（設定・鍵・記録はそのまま）。イメージはないときだけ作る
# （コンテナを作り直して Docker の中身が空になったとき）。あれば作り直さない。
# 作ったばかり（post-create.sh がまだ終わっていない・失敗した）なら、何もしない
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f .env ] || ! [ -f vendor/agent-hub/hub/pyproject.toml ]; then
  echo "準備がまだです（post-create.sh の終わりを待つか、scripts/bootstrap.sh を実行してください）"
  exit 0
fi
bash scripts/start.sh || echo "起動できませんでした。scripts/doctor.sh で確かめてください（docs/troubleshooting.md）"
