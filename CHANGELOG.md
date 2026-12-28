# 変更の記録

この記録は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/) の形に沿います。版の番号は、最初のリリースから付けます。

## 未リリース

### 修正
- 比べる調査で、報告の出典番号と結果の成果物（出典・事実・比較表）の番号がずれていた
- 費用の上限: 出力の上限を書かない呼び出しにも、見込みに使ったモデルの上限を付けて送る（Agent Hub を更新）
- Docker: Open WebUI の普通の会話が、`MODEL_MODE=external` でも研究室の LLM（`VL_BASE_URL`）へ直接つないでいた。既定でモデルの窓口を通す（`MODEL_GATEWAY_KEY` も渡す）。前に初期設定した Open WebUI は管理画面で直す（docs/setup.md）
- Docker: `MODEL_PRICE_LOOKUP=off` がモデルの窓口に届いていなかった
- `scripts/restore.sh`: 関係のない tar.gz も戻していた。`scripts/backup.sh` の写しに印と形式の版（`.research-agent-backup`）を入れ、印のない写しは一覧の SQLite があるもの（前の版の写し）だけを戻す。`docker compose ps` が失敗したときに「止まっている」として進めていたのを止める
- CLI（`research-agent "依頼"`）の調査に 1 回の費用の上限が効いていなかった。依頼ごとに一意の id を窓口に渡す（聞き返しに答えた続きも同じ id）。記録のファイル名も同じ秒に始めた依頼と重ならない
- 画面（webui）の型の確認（`npm run check`）が、`@types/node` がないため e2e と設定ファイルの `node:` の import で失敗していた。依存に足し、CI でも確かめる。Node.js の版の条件を package.json の engines に書いた
- 履歴の削除: モデルの窓口が LLM とのやり取りの記録を消せなかった（断った・待ちきれなかった・つながらない）ときも消した扱いにしていた。消す予定を残して起動のときと 30 秒ごとに消し直し、画面でも知らせる（Agent Hub を更新）
- 一時停止して再開した調査が、立ち上げ直すと一時停止のまま戻ることがあった（Agent Hub を更新）
- 保存を取り直して保存できたことが、開いている画面に届かなかった（Agent Hub を更新）
- デスクトップアプリ: 前の版で覚えた別の PC の `http://` の住所を、起動のときに確かめ直す（使わずに、つなぐ先の欄に戻す。Agent Hub を更新）
- 戻している途中の記録（`runs.restoring-*`）・戻す前の記録（`runs.before-restore-*`）・モデルの鍵（`.secrets/`）を、git とイメージ（`.dockerignore`）から外す

### 追加
- ページと画像を取る前に、各サイトの robots.txt を読んで守る（`RESPECT_ROBOTS_TXT=off` で止める）
- 30 秒のデモ動画（Release に添付）

### 変更
- 試験用の画像 `sample.png` を `scripts/fixtures/` に移した
- Agent Hub を更新: デスクトップアプリは別の PC に `https://` でしかつながない。`uv run agent-hub --examples` で例のエージェントが動く

## 0.1.0-beta.1 — 2026-12-27

最初の試験版（プレリリース）。Agent Hub は [v0.1.0-beta.1](https://github.com/konnnyakuimo2000/agent-hub/releases/tag/v0.1.0-beta.1)。

### 追加
- 調査エージェント V2.0（問いの分解・比べる調査・列挙・資料の添付）と V1.0、チャット
- 画面・記録・モデルの窓口を [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub) に分離（`vendor/agent-hub`）
- GitHub Codespaces で、合言葉なしで使える構成（ポートは Private のまま）
- 画面から API キーを貼ってモデルを選ぶだけの設定
- 作業の行をキーボードで選ぶ（Enter・Space）
- Apache License 2.0

### 変更
- 費用の上限を、送る前の見込みの予約で守る。上限の近くでは出力の上限を縮める
- 記録の写し（`scripts/backup.sh`）と戻し（`scripts/restore.sh`）を安全に: 失敗しても秘密の値を残さず、壊れた写しで今の記録を失わない
- 文書を目的ごとに整理（[docs/README.md](docs/README.md)）

### 直したもの
- 中止・失敗した調査の作業が「予定」と出ていた
