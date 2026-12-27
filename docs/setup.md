# セットアップ手順

この PC（Windows + Docker Desktop・Linux + Docker）と研究室で動かす手順。GitHub Codespaces は [codespaces.md](codespaces.md)、
構成・設定の優先順位・データの置き場は [architecture.md](architecture.md)、困ったときは [troubleshooting.md](troubleshooting.md)。

## 0. いちばん短い手順

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
scripts/bootstrap.sh        # .env を作る（ないときだけ。秘密の値も作る）→ イメージを作る → 起動 → 画面の URL を出す
```

Windows は Git Bash（Git for Windows に入っている）か WSL で実行する。何度実行してもよい（`.env` の書いた値は変えない）。
研究室の LLM を使うときは、`.env` の `VL_BASE_URL` を書いてから `scripts/start.sh`。

| スクリプト | すること |
|---|---|
| `scripts/bootstrap.sh` | 初めの準備と起動（`--no-start`: 起動しない、`--env-only`: `.env` だけ） |
| `scripts/start.sh` | 起動（`--build`: イメージを作り直す、`--with-openwebui`: Open WebUI も） |
| `scripts/stop.sh` | 止める（`--down`: コンテナも消す。記録は残る） |
| `scripts/status.sh` | 状態・CPU とメモリ・記録の大きさ |
| `scripts/doctor.sh` | 設定・Docker・各サービスを確かめる（何も変えない） |
| `scripts/backup.sh`・`scripts/restore.sh <ファイル>` | 記録・鍵・`.env` の写しと戻し（`backups/`。git の外） |
| `scripts/update.sh` | `git pull`・submodule をそろえる・作り直して起動 |

`scripts/start.sh` が起動するのは画面・モデルの窓口・エージェント 3 つ・SearXNG。`docker compose up -d` は前と同じく Open WebUI も起動する。

## 必要なもの

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)（起動しておく）
- git
- 使うモデル: 外部の AI の API の鍵（Anthropic・OpenAI・Google Gemini・OpenRouter）か、ローカルのサーバー（Ollama など）か、研究室の LLM
- 研究室の LLM を使うときだけ: その接続先（IP・ポート。リポジトリには書いていないので、メンバーに聞く）と研究室ネットワーク（学外は VPN）

Python のスクリプト（`scripts/`）も使う場合は [uv](https://docs.astral.sh/uv/) も入れる。

## 1. リポジトリを取得する

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
```

ゲートウェイ・モデルの窓口・画面は [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub)（`vendor/agent-hub`。git submodule）。
`--recurse-submodules` を付けずに取ったときと、Agent Hub の新しい版を取るときは `git submodule update --init` を実行する。

## 2. .env を作る

`.env.example` をコピーして `.env` を作り、値を書き換える。`.env` は git 管理外なので、コミットされない。

```sh
cp .env.example .env
```

| 変数 | 書く値 |
|---|---|
| `APP_ENV` | 任意。`local`（既定）・`lab`（研究室で共有する。`AGENT_API_KEY` が必須）・`codespaces` |
| `MODEL_MODE` | 任意。`external`（研究室の LLM を使わない）・`lab`（`VL_BASE_URL` が必須）・`hybrid`（`VL_BASE_URL` があれば使う）。空なら `VL_BASE_URL` があれば `hybrid`、なければ `external` |
| `VL_BASE_URL` | 研究室の LLM を使うときだけ。接続先（例: `http://<server-ip>:<port>/v1`）。空なら研究室の LLM は一覧に出ない |
| `VL_MODEL` | `qwen3.8-27b`（そのままでよい） |
| `VL_API_KEY` | `dummy`（そのままでよい） |
| `SEARXNG_SECRET` | ランダムな文字列。下のコマンドで作る |
| `CINII_APPID` | 任意。CiNii Research の API の appid（CiNii の API 利用登録で取得）。空でも動く（その場合 CiNii は site: 検索で探す） |
| `ESTAT_APPID` | 任意。e-Stat の API の appId（人口を尋ねたとき）。`config/databases.toml` の `stats_data_id` も要る |
| `OPENALEX_API_KEY` | 任意。論文の OpenAlex の API キー。空なら論文は Crossref と arXiv だけで探す |
| `YAHOO_CLIENT_ID` | 任意。Yahoo!ショッピングの商品検索の Client ID。空なら Yahoo! の価格は引かない |
| `RAKUTEN_APP_ID`・`RAKUTEN_ACCESS_KEY`・`RAKUTEN_REFERER` | 任意。楽天市場の商品検索のアプリ ID・アクセスキー・アプリに登録したサイトの URL。3 つそろわなければ楽天は引かない |

```sh
# どちらか一方で、ランダムな文字列を作る
python -c "import secrets; print(secrets.token_hex(32))"
openssl rand -hex 32
```

設定は、環境変数 ＞ `.env` ＞ 設定ファイル（`config/`）＞ 既定値 の順で効く。確かめる: `scripts/doctor.sh`
（または `uv run python -m research_agent.runtime`）。誤りがあると、モデルの窓口は理由を出して起動しない。

## 3. 起動する

```sh
docker compose up -d      # または scripts/start.sh --build（Open WebUI なし）
```

初回はイメージのダウンロード、エージェントのイメージ作成、初期化に数分かかる。起動の確認:

```sh
docker compose ps
```

`open-webui`・`searxng`・`webui`（ゲートウェイ）・`agent-research`・`agent-research-v2`（調査エージェント V1.0・V2.0）・`agent-chat`（チャット）・`model-gateway`（モデルの窓口）が `healthy` になっていれば OK（`open-webui` は数分かかる）。
エージェントと画面は、モデルの窓口の準備ができてから起動する。

画面・エージェント・モデルの窓口の三層に分かれている（2026-11-21 から）。

| サービス | 内容 |
|---|---|
| `webui`（ゲートウェイ） | テレメトリー画面（http://localhost:8100/ui/）、依頼の記録（`runs/`）、Open WebUI 向けの OpenAI 互換の入口。エージェントとは契約（`/agent/v1/*`）だけで話す |
| `agent-research` | 調査エージェント。外には出さず、ゲートウェイからだけ呼ぶ |
| `agent-chat` | モデルとそのまま話すだけのエージェント。Open WebUI の裏処理も受け持つ |
| `model-gateway` | モデルの窓口。エージェントはモデルを直接呼ばず、ここに頼む。どのモデルに送るか（`config/models.toml`）、やり直し、モデルごとの同時実行の上限（研究室のモデルは全エージェント合わせて 2 件まで）、使用量を受け持つ。LLM の接続先と鍵を持つのはここだけ |

つなぐエージェントは `config/agents.toml`、使うモデルは `config/models.toml` に書く。
`models.toml` の `[roles]` で、役割（判断 `decide`・読み取り `extract`・画像の確認 `vision`・報告 `report`・チャット `chat`）ごとに使うモデルを決める。
依頼ごとに選び直すこともできる。画面では入力欄のモデルのボタン（「既定のモデル」）から選ぶ（全部まとめて 1 つ、または「役割ごとに選ぶ」）。
同じ窓に、モデルごとの接続の状態・使用量・今日の費用と上限が出る。API から選ぶときは:

```sh
curl -X POST http://localhost:8100/api/runs -H "Content-Type: application/json"   -d '{"request": "...", "agent": "research", "models": {"report": "<モデルの id>"}}'
```

選べるモデルは `GET /api/models` で見られる。役割に要る能力（画像の確認なら `vision`）がないモデルは、始める前に断る。
どの依頼でどのモデルを使ったかは、一覧（`GET /api/runs` の `models`）に残る。エージェントを足すときはサービスを足して `agents.toml` に 1 項目、モデルを足すときは `models.toml` に 1 項目足す。

### 論文と商品の価格（任意の登録）

依頼に「論文」「研究」「文献」などがあると論文のデータベースを、「価格」「値段」「最安」「在庫」などがあると EC の商品検索を引く（それ以外の依頼では引かない）。どれも無料。登録したら `.env` に書き、調査エージェントを作り直す（`docker compose -p research-agent up -d --no-deps --force-recreate agent-research`。動いている調査がないときに）。

| 何を | 登録しなくても | 登録すると |
|---|---|---|
| 論文 | Crossref（世界の論文の書誌。よく引用されている順）・arXiv（プレプリント）・J-STAGE（日本の論文。ページを検索して読む） | OpenAlex（被引用数・要旨がそろい、題目に合う論文を探しやすい） |
| 商品の価格 | Web 検索だけ（価格はページから読めたときだけ） | Yahoo!ショッピング・楽天市場の在庫のある商品の価格・店・レビュー（価格は取得日時付き） |

- **OpenAlex**: https://openalex.org/ でアカウントを作り、設定の API の画面でキーを作る → `OPENALEX_API_KEY`
- **Yahoo!ショッピング**: https://developer.yahoo.co.jp/ でアプリケーションを登録（Yahoo! JAPAN ID が要る）→ Client ID を `YAHOO_CLIENT_ID`。1 秒に 1 回まで。報告に使ったときは「Webサービス by Yahoo! JAPAN」を出典の下に出す（規約のクレジット表示）
- **楽天市場**: https://webservice.rakuten.co.jp/ でアプリを登録（楽天会員が要る。2026 年の新しい API）→ アプリ ID（UUID の形）を `RAKUTEN_APP_ID`、アクセスキー（`pk_` で始まる）を `RAKUTEN_ACCESS_KEY`、アプリに登録したサイトの URL を `RAKUTEN_REFERER`（呼ぶときに Referer として送る）。楽天の公式の説明は 2026-11-28 に読めなかったため、移行の報告に合わせて作った。最初に使うとき、調査の作業記録の「分野別データベース」で楽天が「失敗」になっていないか確かめる
- **J-STAGE の API は使わない**: API の規約で、結果を 24 時間以上機械で読める形で残せない（調査の記録に残るため）

### Web API のモデル（Claude・OpenAI・Google Gemini・OpenRouter）

画面（http://localhost:8100/ui/）のチャットの上の **「モデルを設定する」**（または 設定 › モデル の「＋ API キー」）を押し、鍵を貼る。

1. 窓口が鍵の形から提供元を判別する（`sk-ant-` = Anthropic、`sk-or-` = OpenRouter、`AIza` = Google Gemini、`sk-` = OpenAI）
2. その提供元のモデル一覧 API に鍵を送り、受け付けられるか確かめる（受け付けられなければ理由を出し、何も残さない）
3. おすすめのモデル（新しく、値段が分かり、JSON スキーマに対応するもの）が大きく出る。ほかは下の一覧から検索して選ぶ。
   能力（画像・JSON スキーマ）と値段（100 万トークンあたりのドル）は、既知の値（Claude）・提供元の一覧（OpenRouter）・
   OpenRouter の公開のモデル一覧（鍵は送らない。`MODEL_PRICE_LOOKUP=off` で止める）の順に入る。どこにもないものは
   自分で入れる（無料なら 0）か、「値段なしで使う」にチェックする（費用を数えられず、上限で止まらない）
4. 「このモデルを使う」を押すと、窓口の既定になり、このブラウザのすべての役割で使われる。鍵は 設定 › モデル の「外す」で
   外せる（そのモデルを選んでいた役割は窓口の既定に戻る）

- **鍵の置き場**: モデルの窓口だけが持つ（`runs/.secrets/model_keys.json`。git の外）。画面には末尾 4 文字だけを返す
- **外部に送られる**: 足したモデルを選ぶと、依頼文と読んだページの本文がその会社に送られる（一覧の `external: true`）
- **費用**: 呼び出しごとに費用を数える。上限は `models.toml` の `[limits]`（既定は 1 日 $5・1 つの調査 $1）。
  上限に達すると、値段のあるモデルへは送らずに断る（研究室のモデルは止めない）。送る前に確かめるので、同時に送っている分だけ少し超えることがある
- 今日の費用とモデルごとの使用量は 設定 › 使用量と接続（窓口の `GET /v1/usage`）、1 つの調査の費用はゲートウェイの `GET /api/runs/{id}/usage`
- 記録は `runs/model_spend.json`（立ち上げ直しても今日の分を覚えている）
- 決まった Web API のモデルを `models.toml` に書く使い方も残している（書き方は `models.toml` の末尾のコメント）

## 4. 初期設定

1. ブラウザで **http://localhost:3000** を開く
2. アカウントを作る（最初に作ったアカウントが管理者になる）
3. 左上のモデル選択で `qwen3.8-27b` を選ぶ

研究室サーバーへの接続と Web 検索の設定は、初回起動時に `.env` と `docker-compose.yml` から自動で入る。

## 5. 使い方

- 普通に入力して送ると、LLM が答える
- **Web 検索を使う**: 入力欄の左下、「＋」ボタンの右にある「統合」ボタン（ブロックを組み合わせたアイコン）を押し、
  「ウェブ検索」をオンにしてから送る。回答に出典（URL）が付く
- **画像を使う**: 「＋」から画像を添付して質問する

### 調査エージェント（research-agent）

左上のモデル選択で **`research-agent`** を選ぶと、調査エージェントに依頼できる（例:「マーキュリーについて調べて」）。

- 調べている途中の様子は、回答の上の開閉できる欄（「考え中」の表示）に出る。開くと、何を検索し、何ページ読み、どの観点が確認できたかが見える
- 依頼があいまいなときは、エージェントが選択肢付きで質問してくる。**同じ会話の中で**番号か内容を答えると、続きから調べる
- 1 回の調査に 5〜10 分ほどかかる（研究室サーバーの生成速度のため）。その間は画面を閉じずに待つ
- 報告には、出典（信頼度の Tier 付き）、出典どうしの食い違い、調べきれなかった観点、画像（求めた場合）が付く
- タイトル生成などの裏処理は、会話中のモデルが行う（`OPENWEBUI_TASK_MODEL` で決められる。research-agent を選んでいるときは、調査を始めずに短く答える）
- 普通の会話の LLM は、モデルの窓口を通る（モデル名 `lab-qwen` など）。`MODEL_MODE=external` なら研究室の LLM には送らない

> 2026-11 より前に Open WebUI を初期設定した場合、エージェントは接続先に入っていない。
> 管理者パネル →「設定」→「接続」→ OpenAI API に `http://webui:8000/v1`（キーは任意の文字列）を追加し、
> 「設定」→「インターフェース」→ タスクモデル（外部）を `lab-qwen` にする（空なら会話中のモデル）。
> 前に追加した `http://agent:8000/v1` は、そのままでも届く（ゲートウェイに `agent` という別名を付けている）。

> 2026-12 より前に Open WebUI を初期設定した場合、普通の会話は研究室の LLM（`VL_BASE_URL`）へ直接つないだままになっている
> （`MODEL_MODE=external` にしても研究室へ送る）。管理者パネル →「設定」→「接続」で、その接続の URL を
> `http://model-gateway:8000/v1`、キーを `MODEL_GATEWAY_KEY`（空なら任意の文字列）に変える。
> 「設定」→「インターフェース」のタスクモデル（外部）が `qwen3.8-27b` なら `lab-qwen` にするか、空にする。

### テレメトリー画面（調査の様子を見る）

画面の操作の詳しい説明は [usage.md](usage.md)（調べ方・報告の読み方・作業記録・履歴・設定・困ったとき）。

ブラウザで http://localhost:8100/ui/ を開く。依頼を送ると、エージェントが調べている様子（判断・検索・読んでいるページ・画像の確認・網羅表）が木の形で伸びていく。左の一覧から、これまでの調査を再生できる。

- 入力欄の下で、依頼を渡すエージェントを選べる（調査エージェント / チャット）。チャットは作業の段階を持たないので、流れの図を出さずにチャットだけになる
- Open WebUI から `research-agent` に依頼した調査も、この一覧に出る（同じゲートウェイを通るため）

- 依頼の記録は `runs/` に保存される（一覧は `runs/gateway.sqlite`、イベントは `runs/<ID>.events.jsonl`、結果は `runs/<ID>.result.json`。git 管理外）。分ける前の記録と、CLI（`scripts/agent.py`）で実行した調査も一覧に出る
- `?run=<ID>&speed=0&at=110` のように開くと、その調査の 110 秒時点の状態をすぐに出す
- `.env` に `AGENT_API_KEY` を設定している場合は、初めに出る鍵の欄に入れる（ブラウザに保存される）。鍵を URL に付けて開くと、途中の中継のログに残ることがあるので使わない

共通の画面は Agent Hub のもの（`vendor/agent-hub/ui`。Svelte 5 + Vite + TypeScript）、調査エージェントの図（流れの図・木・問い）は
そのプラグイン（`webui/plugins/research`。調査エージェントが配り、画面が sandbox の iframe で動かす）。Docker のイメージでは両方とも自動でビルドされる。
Docker を使わずにゲートウェイを動かすときと、画面を直すときは Node（22 以上）で次を実行する:

```powershell
cd vendor/agent-hub/ui; npm ci; cd ../../..   # 共通の画面の部品（プラグインもここから読む）
cd webui
npm ci
npm run build          # 共通の画面を vendor/agent-hub/hub/src/agenthub/ui_dist/ に出す（ゲートウェイが /ui で配る。git の外）
npm run build:plugin   # 調査の図のプラグインを src/research_agent/ui_plugins/research/ に出す（git の外）
npm run dev            # 開発用: http://localhost:5173/ui/ （/api は http://localhost:8100 のゲートウェイへ渡す）
npm run check          # 型の検査
npm test               # プラグインの部品のテスト（Vitest）
npm run e2e            # 画面を通しで動かす（Playwright。この PC の Chrome を使い、/api の返事はテストの中で決める）
```

共通の画面そのものを直すときは Agent Hub のリポジトリで直し、ここでは `git submodule update --remote` で取り込む。
`pytest` も、Node と `webui/node_modules`・`vendor/agent-hub/ui/node_modules` があれば部品のテストと通しの確認を一緒に回す（なければ飛ばす）。

### 安全のための制限（2026-11-21 から）

- **公開ページ・画像の取得**: エージェントは、検索結果やページから得た URL を、インターネットの公開アドレスにあるものだけ取りに行く。研究室の内部のアドレス（10.x、192.168.x、127.0.0.1、169.254.x など）や、HTTP(S) 以外の URL は取りに行かない。転送（リダイレクト）の先も、つなぐ瞬間の IP アドレスも確かめる。設定は要らない。設定した LLM サーバーと SearXNG には、これまでどおりつながる
- **大きさの上限**: ページは 3 MB、画像は 8 MB を超えた時点で読むのをやめる
- **会話の再開**: Open WebUI は `ENABLE_FORWARD_USER_INFO_HEADERS=true`（`docker-compose.yml` に設定済み）で、利用者 ID とチャット ID をエージェントに渡す。エージェントはこの組で、質問への答えをどの調査に戻すかを決める（同じ文面で始めた別の会話を取り違えない）。この設定を変えたときは `docker compose up -d open-webui` で作り直す。ID が届かない使い方（API を直接呼ぶなど）では、質問の末尾に表示されない会話トークンを入れて見分ける
- ゲートウェイのポート（127.0.0.1:8100）はこの PC からだけ使える。エージェントのサービスはポートを出さない（Docker の中からだけ呼べる）。研究室の外に出す場合は、`AGENT_API_KEY`（ゲートウェイ）と `AGENT_SERVICE_KEY`（ゲートウェイ → エージェント）を設定し、Open WebUI 以外から利用者 ID のヘッダーを送れないようにする

### アプリとして使う（PWA）

テレメトリー画面は、ブラウザのメニューの「アプリをインストール」（Chrome・Edge）か「ホーム画面に追加」（スマホ）で、単独のウィンドウのアプリになる。

- 画面のファイルはアプリが覚えるので、ゲートウェイにつながらなくても画面は開く（調査の一覧と記録は、つながっているときだけ出る。古いものは出さない）
- 画面が新しくなったら、右下に「画面の新しい版があります」と出る。調査の途中で勝手に読み直すことはない
- 設定 › 一般 の「答え待ち・完了・失敗を通知する」を入れると、画面が後ろにあるときに、開いている調査が答えを待つ・終わる・止まると OS の通知で知らせる
- アプリと通知は HTTPS か `localhost` でしか使えない。この PC の http://localhost:8100/ui/ ではそのまま使える。研究室のほかの PC からは、次の HTTPS の入口を通す

### デスクトップアプリ（Windows）

画面だけのアプリ（Tauri。`webui/src-tauri/`）。調査はゲートウェイ（この PC の Docker か、研究室の HTTPS の入口）がする。

- 入れる: `Research-Agent_<版>_x64_ja-JP.msi` を開く（作り方は下）。スタートメニューに「Research-Agent」が入る
- 初めて開くと「つなぐ先」が出る。ゲートウェイの住所（この PC なら `http://localhost:8100`、研究室なら `https://<LAB_HOST>`）と鍵（`AGENT_API_KEY`）を入れ、「確かめてつなぐ」。後から変えるときは 設定 › 使用量と接続 の「つなぐ先を変える」
- 別の PC には `https://` でしかつながない（`http://` はこの PC の `localhost` だけ。鍵が平文で流れないように）。`http://` を付けずに住所だけ入れると、この PC なら `http://`、ほかは `https://` になる
- 鍵は Windows の資格情報マネージャーに、つなぐ先ごとに置く（「Research-Agent」の項目。アプリを消しても残るので、要らなければ資格情報マネージャーから消す）
- 窓を閉じてもトレイに残り、開いている調査の知らせを続ける。終わるときはトレイのアイコンの右クリック →「終了」。もう一度起動すると、開いている窓が前に出る
- 研究室の入口につなぐときは、その PC に研究室の証明書を入れておく（ブラウザと同じ。下の「研究室で共有する」の 5）
- 調査の図（プラグイン）は、つなぐ先のゲートウェイが配るページ（`/ui/plugin-frame.html`）を窓の中の枠で開いて描く（アプリの CSP は、枠だけ http・https を許す）
- ゲートウェイは、アプリの出どころ（`http://tauri.localhost`）からの API を受け付ける（CORS）。ほかの出どころを足すときは `.env` の `AGENT_UI_ORIGINS`（カンマ区切り）

作り方（初回だけ Rust が要る: `winget install Rustlang.Rustup`。Visual Studio の C++ のビルドツールも要る）:

```powershell
cd vendor/agent-hub/ui; npm ci; cd ../../..   # 画面は Agent Hub のものをビルドする（初回だけ）
cd webui
npm ci
npm run desktop:build   # src-tauri/target/release/bundle/msi/ に .msi ができる（初回は 10 分ほど）
npm run desktop         # 開発用: 画面を直すとすぐ反映される窓で開く
```

### 研究室で共有する（HTTPS の入口）

Caddy（`docker-compose.yml` の `caddy`。既定では起動しない）が、この PC の 443 番で HTTPS を受けてゲートウェイへ渡す。証明書は Caddy の中の認証局が作る。

1. `.env` に 2 つ書く
   - `AGENT_API_KEY`: 長いランダムな文字列（`python -c "import secrets;print(secrets.token_urlsafe(32))"`）。**必須**。空のままだと、入口から来た API はすべて断る（403）
   - `LAB_HOST`: ほかの PC からこの PC を呼ぶ名前か IP アドレス（例: `192.0.2.10`）。VPN の IP は、つなぎ直すと変わることがある。変わったら `LAB_HOST` を直して `docker compose -p research-agent --profile lab up -d --force-recreate caddy`（証明書は作り直され、認証局は同じなので各 PC はそのまま）
2. ゲートウェイを鍵付きで起動し直し、入口を起動する

   ```powershell
   docker compose -p research-agent up -d --no-deps --force-recreate webui
   docker compose -p research-agent --profile lab up -d caddy
   ```

3. Open WebUI の接続の鍵を合わせる: 管理者パネル →「設定」→「接続」→ `http://webui:8000/v1` の鍵を `AGENT_API_KEY` と同じ文字列にする（Open WebUI は初回起動時の値を覚えているため、`.env` を変えても変わらない）
4. Windows のファイアウォールで、受信の TCP 443 と 80 を許可する。管理者の PowerShell で:

   ```powershell
   New-NetFirewallRule -DisplayName "Research-Agent HTTPS（研究室）" -Direction Inbound -Protocol TCP -LocalPort 443,80 -Profile Private -Action Allow
   ```

   VPN（Cisco Secure Client）の接続はネットワークの種類が「プライベート」になる。Docker Desktop が入れた規則は「パブリック」だけを許可しているので、この規則が要る
5. 認証局の証明書を取り出し、使う PC に 1 回入れる（入れないと、ブラウザが警告を出し、アプリと通知が動かない）

   ```powershell
   docker compose -p research-agent cp caddy:/data/caddy/pki/authorities/local/root.crt ./runs/research-agent-root.crt
   ```

   - Windows: `root.crt` をダブルクリック →「証明書のインストール」→「現在のユーザー」→「証明書をすべて次のストアに配置する」→「信頼されたルート証明機関」
   - macOS: キーチェーンアクセスに入れ、「常に信頼」にする
   - Android: 設定 →「セキュリティ」→「暗号化と認証情報」→「証明書のインストール」→「CA 証明書」
   - iPhone: ファイルを開いてプロファイルを入れ、設定 →「一般」→「情報」→「証明書信頼設定」で有効にする
6. 使う PC で `https://<LAB_HOST>/ui/` を開く。鍵の欄が出るので `AGENT_API_KEY` を入れる（そのブラウザに覚える）。その後、アプリとしてインストールできる

- 鍵を変えたら、各 PC で鍵の欄に入れ直す（古い鍵では鍵の欄が出る）
- 認証局は `caddy-data` のボリュームにある。ボリュームを消すと認証局が作り直され、各 PC に証明書を入れ直すことになる
- 入口を止める: `docker compose -p research-agent --profile lab stop caddy`

## 6. よく使うコマンド

| コマンド | 内容 |
|---|---|
| `scripts/start.sh` ／ `scripts/stop.sh` ／ `scripts/status.sh` | 起動 ／ 止める ／ 状態（Git Bash・WSL・Linux） |
| `docker compose up -d` | 起動 |
| `docker compose down` | 停止（アカウント・会話履歴は残る） |
| `docker compose ps` | 状態を確認 |
| `docker compose logs -f open-webui` | ログを表示（Ctrl+C で終了） |
| `docker compose restart open-webui` | Open WebUI だけ再起動 |
| `docker compose build webui` → `docker compose up -d` | コードを変えた後に作り直して再起動（エージェント・窓口も同じイメージを使う）。`scripts/start.sh --build` でもよい |
| `docker compose logs -f agent-research` | 調査エージェントのログを表示（ゲートウェイは `webui`） |

**注意**: `docker compose down -v` は、アカウントと会話履歴もすべて削除する。最初からやり直したいとき以外は使わない。

## 7. 更新するとき

このリポジトリの新しい版を取るときは `scripts/update.sh`（`git pull --ff-only`・submodule を決めたコミットにそろえる・作り直して起動）。
記録（`runs/`）・`.env`・鍵はそのまま。前に `scripts/backup.sh` で写しを取っておくと安心。

Agent Hub（submodule）は、このリポジトリが決めたコミットを使う（`git submodule update --init`）。勝手に最新には追従しない。
新しい Agent Hub を試すときは `git -C vendor/agent-hub checkout <コミット>` → テスト → `git add vendor/agent-hub` でコミットする。

Open WebUI・SearXNG・Caddy の版を上げるときは、`docker-compose.yml` のイメージのバージョンを書き換えてから:

```sh
docker compose pull
docker compose up -d
```

バージョンは固定している（`latest` は使わない）。更新後は、会話と Web 検索ができることを確認する。

## 8. うまくいかないとき

まず `scripts/doctor.sh`。ほかは [troubleshooting.md](troubleshooting.md) にもまとめた。

| 症状 | 原因と対処 |
|---|---|
| SearXNG がすぐ止まる・モデルの窓口が起動しない | `.env` がない、`SEARXNG_SECRET` が空、`MODEL_MODE=lab` なのに `VL_BASE_URL` が空。`scripts/doctor.sh` で確かめる |
| モデル選択に `qwen3.8-27b` が出ない | 研究室サーバーにつながっていない。研究室ネットワークにいるか確認し、`docker compose restart open-webui` 後にページを再読み込みする |
| 返事が返ってこない・途中で止まる | 研究室サーバーが混んでいるか、一時的に止まっている（共有サーバーのため）。時間をおいて再度試す |
| 「ウェブ検索」が見つからない | 「＋」の中ではなく、その右の「統合」ボタンの中にある。それでも出なければ `Ctrl+F5` で再読み込み |
| http://localhost:3000 が開けない | `docker compose ps` で起動しているか確認。Docker Desktop が起動しているかも確認する |
| モデル選択に `research-agent` が出ない | `docker compose ps` で `webui` と `agent-research` が `Up` か確認。古い設定のままなら手順 5 の注意のとおり接続先を追加する |
| `research-agent` が途中で止まる | `docker compose logs agent-research`（と `webui`）でエラーを確認する。答えを待っている状態は 6 時間で消えるので、それより後に答えた場合は最初から調べ直す |
| `.env` を変えたのに反映されない | 接続先などの設定は初回起動時に保存され、以後は管理画面（管理者パネル →「設定」）の値が優先される。管理画面で変更する |

## 9. Python スクリプト（任意）

LLM サーバーを直接試すスクリプト。uv が必要。

```sh
uv sync
uv run scripts/vl_test.py   # 接続テスト（モデル一覧・テキスト・画像）
uv run scripts/chat.py      # ターミナルで会話
```

難しい問題でモデルを試すときは [hard_prompts.md](evaluation/hard_prompts.md) のプロンプトを使う。

Docker を使わずにこの PC で画面とエージェントを動かすとき（開発用。SearXNG は Docker のものを使う）:

```sh
uv run uvicorn --factory research_agent.model_gateway:create_app --port 8103      # モデルの窓口
uv run uvicorn --factory research_agent.agents.research:create_app --port 8101   # 調査エージェント（V1.0）
uv run uvicorn --factory research_agent.agents.research_v2:create_app --port 8104   # 調査エージェント V2.0（開発中。画面で V1.0 と切り替える）
uv run uvicorn --factory research_agent.agents.chat:create_app --port 8102       # チャット
uv run uvicorn --factory agenthub.gateway.app:create_app --port 8110             # ゲートウェイ → http://localhost:8110/ui/
```

接続先は `config/agents.toml` の `url`（環境変数 `AGENT_RESEARCH_URL`・`AGENT_CHAT_URL` があればそちら）。
エージェントは、環境変数 `MODEL_GATEWAY_URL=http://localhost:8103/v1` を付けて起動すると窓口を通してモデルを呼ぶ。付けなければ、これまでどおり `VL_BASE_URL` の LLM を直接呼ぶ。
