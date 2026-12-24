#!/usr/bin/env bash
# 新しい版にする: コードを取り、Agent Hub（submodule）を親リポジトリが決めたコミットにそろえ、イメージを作り直して起動する。
# 記録・設定・鍵はそのまま。手元で変えたファイルがあれば git pull が止まるので、そのときは先に片付ける。
source "$(dirname "$0")/lib.sh"
step "コードを取ります"
git pull --ff-only
git submodule sync --recursive >/dev/null
git submodule update --init --recursive
exec "$(dirname "$0")/start.sh" --build "$@"
