# 参加のしかた

不具合の報告・提案・プルリクエストを歓迎します。

## Issue

- 不具合は「不具合の報告」、提案は「機能の提案」のテンプレートから
- **API キー・`.env`・調査の記録（`runs/`）をそのまま貼らない**。必要なところだけ、鍵や個人の情報を伏せて貼る
- 脆弱性は Issue ではなく [SECURITY.md](SECURITY.md) の方法で

## 開発の準備

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
uv sync
cd webui && npm ci && cd ../vendor/agent-hub/ui && npm ci && cd ../../..
```

Node.js は 22.22.2 以上の 22 系、24.15.0 以上の 24 系、または 26 以上（画面のテストに使う jsdom の条件）。
画面の型の確認は `cd webui && npm run check`（CI でも行います）。

Docker で全体を動かす方法は [docs/setup.md](docs/setup.md)。文書の一覧は [docs/README.md](docs/README.md)。

## 決まり

- **V1.0（`src/research_agent/agent/`）は凍結しています。** 調査の変更は V2.0（`src/research_agent/v2/`）に入れてください
- 画面・記録・モデルの窓口は [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub)（`vendor/agent-hub`。git submodule）です。
  そちらの変更は Agent Hub に PR を出し、マージされた後に、このリポジトリで `vendor/agent-hub` のコミットを進めます
- 既存のテストを消したり弱めたりしない。振る舞いを変えたときは、テストの期待を新しい振る舞いに合わせ、理由を PR に書く
- テストで有料の API を呼ばない（モデルと検索は偽物で置き換える）
- 鍵・研究室などの内部の住所・個人の情報をコミットしない

## テスト

```sh
uv run pytest -q                    # Python（画面の通しのテストも、Chrome があれば動く。Markdown の中のリンク切れも調べる）
cd webui
npx vitest run                      # 調査の画面の部品
npx tsc --noEmit -p .               # 型
npx playwright test                 # 画面を通しで（API はテストの中で決める）
```

## プルリクエスト

- 1 つの PR は 1 つの目的に
- 何を・なぜ変えたか、どう確かめたかを書く
- 画面を変えたときは、変える前と後の写しがあると助かります

参加した内容は [Apache License 2.0](LICENSE) で公開されます。
