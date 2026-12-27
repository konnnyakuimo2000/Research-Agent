# Research-Agent

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1)

Web 検索と LLM を組み合わせて、出典を確かめながら調べて報告するエージェント。ブラウザの画面で、調べている様子
（判断・検索・読んだページ・網羅表）を見ながら依頼できる。

- **調査エージェント V1.0・V2.0**（LangGraph）と **チャット**。チャットの上のメニューでエージェントを選ぶ（エージェントは足せる）
- **画面・記録・モデルの窓口**は [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub)（`vendor/agent-hub`。git submodule）
- **モデル**は、外部の API（Anthropic・OpenAI・Google Gemini・OpenRouter）か、ローカルのサーバー（研究室の LLM・Ollama など）。
  画面の「モデルを設定する」で API キーを貼り、モデルを選ぶだけで使える（値段は自動で入る）。費用を数え、上限（既定: 1 日 $5・1 調査 $1）で止める
- **SearXNG**（Web 検索）と、任意で **Open WebUI**（チャットの画面）・**Caddy**（研究室で共有する HTTPS の入口）
- すべて Docker で動く

## はじめかた

### GitHub Codespaces（いちばん簡単。研究室のネットワーク・GPU は要らない）

1. 上の **Open in GitHub Codespaces** を押し、「Create codespace」
2. 自動の準備を待つ（初回は 5〜10 分。ターミナルに「Research-Agent の画面: https://…/ui/」と出たら完了）
3. 下の「ポート」タブの **8100** の地球儀のアイコンで画面を開く（GitHub の「development port」の注意が出たら **Continue**）
4. ポートは **Private** のまま使う（GitHub のログインで自分だけが開ける。合言葉の入力は要らない）
5. チャットの上の **「モデルを設定する」** を押し、外部の API の鍵を貼る。おすすめのモデルの「このモデルを使う」を押す
6. 依頼を書いて送る

シェルのコマンドは要らない。くわしくは [docs/codespaces.md](docs/codespaces.md)（止め方・費用・記録の写し・困ったとき）。

### この PC（Windows + Docker Desktop・Linux + Docker）

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
scripts/bootstrap.sh          # .env を作り（秘密の値も）、イメージを作って起動する。Windows は Git Bash か WSL で
```

PowerShell だけで使うときは `copy .env.example .env` で `.env` を作り、`SEARXNG_SECRET` を書いてから `docker compose up -d`。
http://localhost:8100/ui/ を開く。くわしくは [docs/setup.md](docs/setup.md)。

### 研究室（研究室の LLM・HTTPS の入口・Open WebUI）

前と同じ。`.env` に `VL_BASE_URL`（研究室の LLM）を書いて `docker compose up -d`。共有するときは
`docker compose --profile lab up -d caddy`。[docs/setup.md](docs/setup.md) の「研究室で共有する」。

## 実行の形

| `.env` / 環境変数 | 値 | 意味 |
|---|---|---|
| `APP_ENV` | `local`（既定）・`codespaces`（Codespaces では既定）・`lab` | どこで動かすか。`lab` では `AGENT_API_KEY` が必須（Codespaces は GitHub のログインが守るので要らない） |
| `MODEL_MODE` | `external`・`lab`・`hybrid` | 研究室の LLM を使うか。既定は Codespaces なら `external`、ほかは `VL_BASE_URL` があれば `hybrid`、なければ `external` |

研究室の LLM が使えないときに、外部の有料の API へ黙って回すことはない。確かめる: `scripts/doctor.sh`。

## ドキュメント

文書の一覧は [docs/README.md](docs/README.md)。よく使うもの:

- [docs/codespaces.md](docs/codespaces.md) — GitHub Codespaces で使う
- [docs/setup.md](docs/setup.md) — この PC・研究室での準備、よく使うコマンド
- [docs/usage.md](docs/usage.md) — 画面の使い方
- [docs/architecture.md](docs/architecture.md) — 構成・設定の優先順位・データの置き場と消し方・安全のための決まり
- [docs/troubleshooting.md](docs/troubleshooting.md) — 困ったとき
- [docs/research_agent_v2_spec.md](docs/research_agent_v2_spec.md) — V2.0 の仕様

## 注意

研究室の LLM の住所・鍵などは `.env`（git 管理外）か Codespaces の Secrets に書き、リポジトリには書かない（このリポジトリは public）。

## ライセンス

[Apache License 2.0](LICENSE)。画面と共通の部品は [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub)（同じく Apache-2.0）。
