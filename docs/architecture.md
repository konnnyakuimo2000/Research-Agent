# 構成

## 1. 部品と受け持ち

```
ブラウザ ──(8100 /ui/・/api)──▶ webui（Agent Hub のゲートウェイ: 画面・記録・OpenAI 互換の入口）
                                   │  契約 /agent/v1/*（Agent Protocol v1）
                ┌──────────────────┼──────────────────┐
         agent-research      agent-research-v2      agent-chat        ← Research-Agent（調べ方）
                └───────┬──────────┴──────────────────┘
                        │ OpenAI 互換 /v1（model = "role:<役割>"）
                  model-gateway（Agent Hub のモデルの窓口。Research-Agent の起動の部品が MODEL_MODE を見る）
                        │
        外部の API（Anthropic・OpenAI・Gemini・OpenRouter）／ローカルのサーバー（研究室の LLM・Ollama など）
  agent-* ──▶ searxng（Web 検索） ・ 任意: open-webui（3000）・caddy（研究室の HTTPS の入口）
```

| 部品 | どこ | 受け持ち |
|---|---|---|
| Agent Hub（ゲートウェイ・画面・SDK・モデルの窓口） | `vendor/agent-hub`（別のリポジトリ。git submodule） | どのエージェントにも使える汎用の部分: 画面、依頼の記録、イベントの配信（SSE）、鍵、モデルの一覧・選び直し・費用、プラグインの枠（sandbox の iframe） |
| 調査エージェント V1.0・V2.0、チャット | `src/research_agent/agents/`・`agent/`（V1）・`v2/` | 調べ方。モデルは役割（`decide`・`extract`・`vision`・`report`・`chat`）で窓口に頼む |
| 調査の図のプラグイン | `webui/plugins/research` → イメージの `src/research_agent/ui_plugins/` | 流れの図・木・問い。調査エージェントが配り、画面が sandbox の iframe で動かす |
| 実行の形 | `src/research_agent/runtime.py`・`model_gateway.py` | `APP_ENV`・`MODEL_MODE` の判断と確かめ。研究室に固有の判断なので Research-Agent に置く |
| 設定 | `config/`（`agents.toml`・`models.toml` ほか） | つなぐエージェント、モデルと役割・費用の上限。接続先と鍵は `*_env` で環境変数から読む |

決まり:
- Agent Hub には Research-Agent に固有のもの（研究室の LLM・調査の図など）を入れない。Agent Hub に足したのは汎用の
  仕組みだけ（`models.toml` の `requires_env`、モデルが 0 のときの起動、鍵を URL に載せない cookie）
- 画面とエージェントは契約（`/agent/v1/*`）だけで話す。エージェントを足すときはサービスを足して `config/agents.toml` に 1 項目
- V1.0 のファイル（`src/research_agent/agent/`）は変えない。V2.0 の変更は `src/research_agent/v2/`

## 2. 実行の形と、研究室の LLM

`src/research_agent/runtime.py`。モデルの窓口は起動のときにこれを見る（誤りがあれば日本語の理由を出して起動しない）。

| `MODEL_MODE` | 研究室の LLM（`config/models.toml` の `lab-qwen`） | 画面から足す外部の API・ローカルのサーバー |
|---|---|---|
| `external` | 読み込まない。通信もしない。`VL_BASE_URL` は要らない（あっても使わない） | 使う |
| `lab` | 使う。`VL_BASE_URL` が必須 | 使う |
| `hybrid` | `VL_BASE_URL` があれば使う | 使う |

既定: `APP_ENV=codespaces`（`CODESPACES=true`）なら `external`。それ以外は `VL_BASE_URL` があれば `hybrid`（前からの研究室の動き）、
なければ `external`。

- `lab-qwen` は `requires_env = ["VL_BASE_URL"]`。`VL_BASE_URL` が空なら一覧に入らず、`[roles]` の `lab-qwen` は既定のモデルに戻る
- 既定のモデルは、使えるモデル（鍵があり、外部のモデルなら値段がある）の中から決める。なければ空で、頼まれたら 503 と足し方を返す
- **黙って別のモデルに回さない**: 研究室の LLM がつながらないとき、窓口はやり直した後に失敗を返す（外部の API には送らない）
- タイトル生成・要約・画像の確認・チャット・V2.0 の計画など、モデルの呼び出しはすべて窓口を通る（エージェントは `role:<役割>` で頼む）。
  Open WebUI の普通の会話とタスクモデルも窓口に送る（`MODEL_MODE` と費用の上限が効く。`OPENWEBUI_LLM_URL` で別の LLM へ直接つなげる）

## 3. 設定の優先順位

1. 実行時の環境変数（GitHub Codespaces の Secrets も、Codespace の中では環境変数）
2. `.env`（`docker compose` が読む。Python は `load_dotenv` で読み、すでにある環境変数は上書きしない）
3. 設定ファイル（`config/*.toml`。接続先・鍵は `*_env` で環境変数を指す）
4. 既定値（`docker-compose.yml` の `${VAR:-既定}`・`runtime.py`）

`docker-compose.yml` には必須の印（`${VAR:?}`）を置かない。compose は変数をファイルを合わせる前に展開するので、
override のファイルでは外せないため。モードごとの必須の項目は `runtime.py`（窓口の起動時）と `scripts/doctor.sh` が確かめる。

## 4. サービスと起動の順番

| サービス | 既定で起動 | 準備の確かめ（healthcheck） | ポート |
|---|---|---|---|
| `model-gateway` | ○ | ポートが開いたか | 出さない |
| `agent-research`・`agent-research-v2`・`agent-chat` | ○（窓口の準備の後） | ポートが開いたか | 出さない |
| `webui` | ○（窓口の準備の後） | `/health` | `127.0.0.1:8100`（`HUB_PORT`・`HUB_BIND`） |
| `searxng` | ○ | `/healthz` | `127.0.0.1:8888`（この PC の CLI 用） |
| `open-webui` | `docker compose up -d` では○、`scripts/start.sh` では `--with-openwebui` のときだけ | — | `127.0.0.1:3000` |
| `caddy` | `--profile lab` のときだけ | — | 443・80 |

- イメージを作るのは `webui` だけ（`build: .`）。ほかの 4 つは同じイメージを使い、レジストリに取りに行かない（`pull_policy: never`）
- ログは 1 サービス 10 MB × 3 まで。どのサービスも `restart: unless-stopped`
- 最小の構成（Codespaces）の実測（この PC・待っている状態）: メモリ 合計 約 510 MB（webui 50・model-gateway 100・
  agent-research 90・v2 90・chat 55・searxng 120 MB）。Open WebUI を足すと約 750 MB 増える

## 5. データの置き場・残る期間・消し方

置き場は `RA_DATA_DIR`（既定 `./runs`。git の外。Codespaces では `/workspaces/Research-Agent/runs`）。

| もの | 場所 | 残る期間 | 消し方 |
|---|---|---|---|
| 依頼の一覧 | `runs/gateway.sqlite` | 消すまで | 画面の履歴の「…」→「削除」 |
| 作業のイベント・報告 | `runs/<ID>.events.jsonl`・`.result.json` ほか | 消すまで | 同上（一緒に消える） |
| LLM とのやり取りの全文（送った依頼文・ページの本文と応答） | `runs/llm_logs/` | 消すまで | 同上（窓口の記録も消える） |
| 添付したファイル | `runs/.files/`（V2.0 の読み取り結果は `runs/agent-research-v2/files/`） | 使う依頼がなくなるまで | 依頼を消すと、ほかで使っていないものは消える |
| 調べた途中の状態（調べ直すため） | `runs/agent-research/`・`runs/agent-research-v2/` | 消すまで | 依頼を消しても残る。要らなければフォルダーごと消す（止めてから） |
| 画像・アイコンの写し | `runs/.assets/` | 消すまで | フォルダーごと消してよい（また取る） |
| モデルの鍵・画面から足したエージェント | `runs/.secrets/`（持ち主だけが読める） | 外すまで | 設定 › モデル・エージェントの「外す」 |
| 費用の記録 | `runs/model_spend.json` | 日ごと | 消すと今日の費用が 0 から数え直しになる |
| 画面の選び（モデル・色・幅） | ブラウザ（localStorage） | ブラウザを消すまで | ブラウザのサイトのデータを消す |
| Open WebUI のアカウント・会話 | Docker のボリューム `open-webui` | 消すまで | Open WebUI の画面 |

- Codespaces: 止める・再開する・コンテナを作り直すでは残る（`/workspaces` の中）。Codespace を消すと消える → `scripts/backup.sh`
- Docker のボリュームだけにあるもの（Open WebUI・Caddy の認証局）は `scripts/backup.sh` に入らない

## 6. 安全のための決まり

- **秘密の値**: `.env`（持ち主だけが読める・git の外）、Codespaces の Secrets、`runs/.secrets/`。イメージには入れない
  （`.dockerignore`）。`scripts/*.sh` は鍵を画面に出さない。環境変数で渡した鍵をファイルに写さない
- **鍵と URL**: ブラウザは鍵を `Authorization` だけで送る。イベントの流れ・画像・ファイル（GET）は、鍵から作った
  HttpOnly・SameSite=Strict の cookie（`POST /api/session`）で通す。`?key=` で開いたときは、読んだ後にアドレス欄から消し、
  アクセスの記録では伏せる（デスクトップアプリとプラグインはまだ URL で渡すため）
- **転送・入口を通る API**: Codespaces のポートの転送と Caddy は `X-Forwarded-For` を付けるので、`AGENT_API_KEY` がないと断る（403）
- **CORS**: 同じ出どころだけ。足すのはデスクトップアプリ（`tauri.localhost`）と `AGENT_UI_ORIGINS`
- **ポート**: 既定は `127.0.0.1` だけ。Codespaces では 8100 だけ転送し、Private のまま（Public には自動で変えない）
- **プラグイン**: sandbox の iframe。本当の鍵は渡さず、アイコンと画像だけに使える鍵を渡す
- **公開ページの取得**: 内部のアドレス（研究室の LLM・SearXNG・窓口を含む）は取りに行かない
- **外部に送るもの**: 外部のモデルを選んだときだけ、依頼文・ページの本文・ファイルの文・画像をその会社に送る
