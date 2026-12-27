# Research-Agent

日本語 | [English](README.en.md)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1)

> 「はやぶさ」と「はやぶさ2」の目的はどう違う？

Research-Agent は、Web や手元の資料から答えを探し、出典付きの報告にまとめる調査エージェントです。
報告の引用番号を押すと、根拠にしたページと該当箇所を確かめられます。確かめきれなかった点も、報告に分けて残します。

![比べる調査の報告（左）と、引用番号から開いた根拠（右）。中央は調べた流れの図](docs/media/comparison-sources.png)

▶ [30 秒の動画（MP4・2 MB）](https://github.com/konnnyakuimo2000/Research-Agent/releases/download/v0.1.0-beta.1/research-agent-demo.mp4): 比較表 → 片方の調査だけをたどる → 答えられた問い → 引用番号から根拠を開く。

*画像も動画も、テスト用の記録を再生したもの（実際の検索・モデルの結果ではない）。*

## 使い方を選ぶ

| 使い方 | こんな人に | 最初の手順 |
|---|---|---|
| ① GitHub Codespaces | PC に何も入れずに試したい | 上の **Open in GitHub Codespaces** を押す（[手順](docs/codespaces.md)） |
| ② この PC のブラウザ | 自分の PC で使いたい | Docker で起動し、http://localhost:8100/ui/ を開く（[手順](docs/setup.md)） |
| ③ デスクトップアプリ（Windows） | トレイに常駐させ、通知を受けたい | ②で起動したものに接続するアプリ。今はソースからビルドする（[手順](docs/setup.md) の「デスクトップアプリ」） |

どれも、モデルは自分で用意する: 外部の API の鍵（Anthropic・OpenAI・Google Gemini・OpenRouter）か、自前のモデルのサーバー（Ollama など）。

## 最初の依頼

画面でモデルを設定したら（チャットの上の「モデルを設定する」で API キーを貼って選ぶ）、たとえば次を送ります。

```
はやぶさとはやぶさ2の打ち上げ年と目的を表で比較し、出典を示してください。確認できない点は分けてください。
```

右に調べている流れ（判断・検索・読んだページ）が伸びていき、終わると左に報告が出ます。

## エージェントの使い分け

チャットの上のメニューで選びます。エージェントは足せます（[Agent Hub](https://github.com/konnnyakuimo2000/agent-hub) の仕組み）。

| エージェント | 向いている依頼 | 例 |
|---|---|---|
| Research-Agent V2.0 | 比べる・列挙する・資料を添付して調べる。問いに分けて、答えられた問いと答えられなかった問いを示す | 「A 社と B 社の設立年と主力製品を比べて」「この PDF の主張を裏付けて」 |
| Research-Agent V1.0 | 1 つの対象をひと通り調べる | 「東京タワーの高さと完成年」 |
| チャット | 調べずに答える（短い相談・言い換え） | 「この文を短くして」 |

## 試す前に知っておくこと

- **API キーが要る**: 外部の API のモデルを使うときは、その会社の API キー（各社の料金で、各社から請求される）。
  Codespaces の料金（GitHub の無料枠を超えた分）とは別
- **費用の上限**: 1 回の調査で数十〜数百回モデルを呼ぶ。上限（既定: 1 日 $5・1 調査 $1）を超えないように、送る前に見込みで止める。
  上限の近くでは、長い答えが途中で切れることがある。値段の分からないモデルは無料とみなさない（[くわしく](docs/codespaces.md)）
- **外部に送られるもの**: 依頼文、検索語、読んだページの本文、添付した資料から読み取った文と画像が、選んだモデルの会社に送られる。
  検索は SearXNG を通して検索エンジンへ、ページはそのサイトへ取りに行く（[データの置き場と消し方](docs/architecture.md)）
- **引用は原文で確かめる**: 原文に見つかった記述だけを引用として残すが、意味まで完全に確かめているわけではない。大事な判断の前は原文を読む

## 起動と終了

### ① GitHub Codespaces

1. **Open in GitHub Codespaces** → 「Create codespace」。準備を待つ（初回 5〜10 分。ターミナルに「Research-Agent の画面: https://…/ui/」と出たら完了）
2. 下の「ポート」タブの **8100** の地球儀のアイコンで画面を開く。ポートは **Private** のまま使う（GitHub のログインで自分だけが開ける。Public にすると誰でもあなたの API キーで使えてしまう）
3. 「モデルを設定する」で API キーを貼り、モデルを選んで、依頼を送る

止める: GitHub の Codespaces の一覧で「Stop codespace」（記録は残る）。Codespace を消す前に `scripts/backup.sh` で記録の写しを作ってダウンロードする。
くわしくは [docs/codespaces.md](docs/codespaces.md)。

### ② この PC のブラウザ（Windows + Docker Desktop・macOS・Linux）

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
scripts/bootstrap.sh          # .env を作り、イメージを作って起動する。Windows は Git Bash か WSL で
```

http://localhost:8100/ui/ を開く。止める: `scripts/stop.sh`（記録は残る）。記録の写し: `scripts/backup.sh`。
PowerShell だけで使うとき、自前のモデルのサーバーを使うとき、研究室などで共有するときは [docs/setup.md](docs/setup.md)。

**Open WebUI から依頼する（任意）**: `scripts/start.sh --with-openwebui` で http://localhost:3000 も起動する。モデルの一覧で
`research-agent`（V1.0）か `research-agent-v2`（V2.0）を選んで依頼する。調べた流れと出典は、上の画面の履歴から開く。
Open WebUI の会話は別の場所に保存され、`scripts/backup.sh` には入らない（[構成と保存場所](docs/architecture.md)）。

### ③ デスクトップアプリ（Windows）

②で起動した Research-Agent に接続するアプリ（調査そのものは②のほうで動く）。初回の接続先に `http://localhost:8100` を入れる。
窓を閉じてもトレイに残り、調査の完了や回答待ちを通知する。終了はトレイの「終了」（②は止まらない）。
今は配布用のインストーラーがなく、ソースからビルドする（[docs/setup.md](docs/setup.md) の「デスクトップアプリ（Windows）」）。

## 設定の要点

| `.env` / 環境変数 | 値 | 意味 |
|---|---|---|
| `APP_ENV` | `local`（既定）・`codespaces`（Codespaces では既定）・`lab` | どこで動かすか。`lab`（共有する入口）では画面の鍵 `AGENT_API_KEY` が必須 |
| `MODEL_MODE` | `external`・`lab`・`hybrid` | 自前のモデルのサーバー（`VL_BASE_URL`）を使うか。既定は Codespaces なら `external`、ほかは `VL_BASE_URL` があれば `hybrid` |

自前のモデルが使えないときに、外部の有料の API へ黙って回すことはない。確かめる: `scripts/doctor.sh`。

## ドキュメント

文書の一覧は [docs/README.md](docs/README.md)。よく使うもの:

- [docs/codespaces.md](docs/codespaces.md) — GitHub Codespaces で使う（費用・記録の写し）
- [docs/setup.md](docs/setup.md) — この PC で動かす、よく使うコマンド、デスクトップアプリ
- [docs/usage.md](docs/usage.md) — 画面の使い方
- [docs/architecture.md](docs/architecture.md) — 構成・設定の優先順位・データの置き場と消し方・安全のための決まり
- [docs/troubleshooting.md](docs/troubleshooting.md) — 困ったとき
- [PRIVACY.md](PRIVACY.md) — データの扱い ／ [SECURITY.md](SECURITY.md) — 脆弱性の報告 ／ [CONTRIBUTING.md](CONTRIBUTING.md) — 参加のしかた

鍵やサーバーの住所は `.env`（git の外）か Codespaces の Secrets に書き、リポジトリには書かない。

## ライセンス

[Apache License 2.0](LICENSE)。画面と共通の部品は [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub)（同じく Apache-2.0）。
