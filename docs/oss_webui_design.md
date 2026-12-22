# WebUI を OSS にする設計（エージェントとモデルを差し込める、簡素な画面）

2026-12-22 作成。今の WebUI（`webui/`・`gateway/`・`modelgw/`・`agentkit/`）を土台に、誰でも自分のエージェントとモデルを差し込み、
そのエージェントに合ったテレメトリー（調べている様子の画面）を自由に足せる形に作り直す。

## 1. 目的と範囲

**目的**: 利用者が次の 3 つをするだけで使える、簡素なエージェント用の画面を配る。

1. 自分のエージェント（言語・フレームワークは問わない）を URL で登録する
2. モデルを選ぶ: **ローカル**（OpenAI 互換の URL）か **商用 API**（鍵）の 2 種類だけ
3. エージェントが出すイベントに応じて、様子の画面（パネル）が自動で増える。コードを書かずに足せ、必要ならコードでも足せる

**やらないこと**（簡素さを守るため）

- チャットの汎用クライアント（Open WebUI の代わり）にはしない。会話の分岐・プロンプト集・RAG の管理などは持たない
- モデルの提供元はローカルと商用 API の 2 種類だけ。クラウドの推論基盤（Bedrock・Vertex など）を個別には扱わない
  （OpenAI 互換の URL を出すものは「ローカル」と同じ形で入れられる）
- エージェントの実行基盤（キュー・分散実行）は持たない。エージェントは利用者が自分で動かし、画面はつなぐだけ

## 2. 今の作りの問題（OSS にするとき）

土台の考え（3 層・Agent Protocol v1・0〜2 段の契約・名乗りからの設定の画面）は良いので残す。問題は差し込みやすさと、調査エージェント専用の部分が混ざっていること。

| 問題 | 今の作り | 困ること |
|---|---|---|
| 画面の拡張がビルド時に入る | `webui/src/extensions/<名前>/index.ts` を `import()` で読む（`core/events.ts` の `loadExtensions`） | 自分のエージェントの画面を足すには、WebUI をフォークしてビルドし直すしかない |
| 拡張を書く量が多い | V2 の画面は `extensions/research-v2/` に 6 ファイル・約 530 行（テストを除く）。図の部品（`views/flow.ts`・`views/tree.ts`）に直接さわる | 表・一覧・木を出したいだけでも、図の部品の内部を学ぶ必要がある |
| 共通部分に調査の考えが混ざる | 出典番号の `cite`、Tier、`/api/favicon`・`/api/image`、カメラ（`core/camera.ts`）、判断を中心にした流れの図 | 調査以外のエージェントでは使わない部品が、共通の画面と API にある |
| エージェントの登録が設定ファイル | `config/agents.toml` ＋ 環境変数 | 画面から足せない。Docker の外の人には分かりにくい |
| 窓口が 2 つ | ゲートウェイ（:8100）とモデルの窓口（model-gateway）が別のサービス | 起動するものが多い。OSS の最初の 1 歩（`docker run` 1 回）にならない |
| 文言が日本語だけ | 画面の文字列が各ファイルに直書き | 海外の利用者・貢献者が使えない |
| 画面の部品が多い | Flow・Tree・3 つ目の図・チャット・履歴・設定・モデル・接続・鍵・更新の知らせ・Tauri | 初めての人が迷う。保守する面積が大きい |

## 3. 全体像

```
 ブラウザ（UI）
   │  /api/*（REST + SSE）
 ┌─┴──────────────────────────────┐
 │ Hub（1 つのプロセス）              │  ← 今のゲートウェイ + モデルの窓口をまとめる
 │  ・エージェントの登録と依頼の記録      │
 │  ・モデルの窓口 /v1（OpenAI 互換）    │
 └─┬───────────────────────┬──────┘
   │ Agent Protocol v1       │ OpenAI 互換 / Anthropic / Gemini
 エージェント（利用者のもの）      モデル（ローカル or 商用 API）
   └──── モデルを使うときは Hub の /v1 を呼ぶ（鍵を持たない）
```

- **Hub** は Python のサービス 1 つ。今の `gateway/` と `modelgw/` を 1 つのアプリにまとめる（中のモジュールは分けたまま）。
  `docker run -p 8100:8100 <image>` か `pip install <name>` ＋ `<name> serve` で起動できる
- **エージェント** は Agent Protocol v1 を話す HTTP サービス。モデルが要るときは Hub の `/v1/chat/completions` を
  `model="role:<役割>"` で呼ぶ。普通の OpenAI のクライアント（`base_url` を Hub に向けるだけ）で使え、鍵はエージェントに渡さない
- **UI** は Hub が配る静的なファイル。エージェントに合わせた画面の部品は、エージェントの名乗りとイベントから組み立てる（5 章）

## 4. エージェントを差し込む

### 4.1 登録

- 画面の **設定 › エージェント › 追加** で、URL と（任意で）鍵を入れる。Hub が `GET /agent/v1/manifest` を読んで確かめ、Hub のデータの置き場に保存する
- `config/agents.toml` は運用向け（Docker でまとめて起動するとき）に残す。画面で足したものと合わせて一覧にする

### 4.2 契約（今の Agent Protocol v1 のまま。必須を減らす）

| 段 | 必須の API | 画面でできること |
|---|---|---|
| 0 段 | `GET /agent/v1/manifest`・`POST /agent/v1/runs`・`GET /agent/v1/runs/{id}/events`（SSE） | 依頼・報告（流しながら）・履歴 |
| 1 段 | ＋ `input`（質問への答え）・`control`（止める・一時停止）・`result`（成果物） | 手順の時間の帯・質問・設定の欄・成果物 |

- 今の 0・1 段のイベント（`run.*`・`task.*`・`step.*`・`question`・`artifact`）はそのまま
- 新しく **パネルのイベント**（5.2）を 1 段に足す。2 段（`research/v1` などの拡張）は、コードのプラグイン（5.3）を持つエージェントだけが使う

### 4.3 エージェントを書く人のための部品

- **Python の SDK**（今の `agentkit/` を外に出す）: 契約の API を出すサーバー、イベントを出す関数（`emit.step()`・`emit.panel()`）、Hub のモデルを呼ぶ関数
- **例**: 最小のエージェント（エコー。約 40 行）、手順とパネルを出すエージェント、LangGraph のエージェント
- 他の言語は SDK なしで書ける（HTTP と SSE だけ）。契約の文書と JSON Schema を配る

## 5. 画面を差し込む（テレメトリーを自由に足す）

足し方を 3 つの段に分け、**ほとんどの場合は 2 つ目（宣言）で足りる**ようにする。

| 段 | 書くもの | できること |
|---|---|---|
| A. 何も書かない | なし | 共通の画面: 依頼と報告、手順の時間の帯（`task.*`・`step.*`）、質問、成果物（`media_type` ごとの表示） |
| B. 宣言（推奨） | パネルのイベントを出す（Python なら 1 行） | 表・一覧・木・図・数値・進み具合などのパネルを、エージェントが好きなだけ足す |
| C. コード | ES モジュールを 1 つ（エージェントが配る） | 独自の図やアニメーション（今の調査エージェントの流れの図など） |

### 5.1 共通の画面（A）

- **手順の時間の帯**: `task.*`・`step.*` から、作業ごとの段を横に並べる（今の汎用の Flow の代わり。動きはつけない）
- **成果物**: `artifact` の `media_type` で表示を選ぶ（`text/markdown`・`text/csv`（表）・`application/json`（折りたたみ）・`image/*`）
- **イベント**: すべてのイベントを時刻順に出す欄（開発者向け。知らない種類のイベントもここで見える）

### 5.2 パネルのイベント（B）

エージェントは、画面に出したいものをそのまま送る。画面はイベントの意味を知らなくてよい。

```json
{"type": "panel", "task_id": "t1", "data": {
  "id": "sources", "title": "出典", "widget": "table",
  "op": "upsert", "key": "url",
  "columns": [{"id": "title", "title": "題"}, {"id": "url", "title": "URL", "format": "link"}, {"id": "tier", "title": "信頼度"}],
  "rows": [{"url": "https://…", "title": "東京タワー - Wikipedia", "tier": 2, "status": "done",
            "details": {"markdown": "読み取った事実 3 件 …"}}]}}
```

- `op`: `set`（置き換え）・`append`（足す）・`upsert`（`key` が同じなら直す）・`remove`・`clear`
- `widget`（組み込みの部品。この 9 つで足りるようにし、増やすときは慎重に）

| widget | 中身 | 今の画面での例 |
|---|---|---|
| `markdown` | `text` | 状態の説明・途中のまとめ |
| `kv` | `items: [{label, value}]` | 設定・時間の使い方 |
| `metrics` | `items: [{label, value, unit, max}]` | 読んだページ数・費用・残り時間 |
| `progress` | `value`・`max`・`label` | 手順の進み具合 |
| `table` | `columns`・`rows` | 網羅表・比較表・出典 |
| `list` | `items: [{id, title, sub, status, badge}]` | 行動計画の手順・読んだページ |
| `tree` | `nodes: [{id, parent, label, sub, status, badge}]` | 問いの木 |
| `graph` | `nodes: [{id, label, status}]`・`edges: [[from, to]]` | 処理の流れ（層に並べる一般的な並べ方） |
| `images` | `items: [{src, caption, link}]` | 見つけた画像 |

- どの項目にも `status`（`planned`・`running`・`done`・`failed`・`skipped`）を付けられ、色と印は画面が決める（見た目がそろう）
- 項目に `details`（`markdown` か `kv`）を付けると、押したときに詳細の欄に出す
- `task_id` があれば、作業ごとに分けて出す（作業の切り替えは画面がする）
- パネルは右の「様子」の欄にタブとして並ぶ。名乗りの `panels: [{id, title, widget}]` で先に並びを決めてもよい（決めていなければ、来た順）
- 記録の再生でも、同じイベントを流せば同じ画面になる（今の記録の形のまま）

**今の V2 の画面との対応**: 問いの木 → `tree`、行動計画 → `list`、網羅表・比較表 → `table`、時間・費用 → `metrics`。
V2 の画面の 6 ファイルのうち、流れの図の動き（`flow.ts`）以外は、パネルのイベントで置き換えられる。

### 5.3 コードのプラグイン（C）

- 名乗りに `"ui": {"plugin": "/agent/v1/ui/plugin.js"}` を書くと、画面がそのファイルを Hub 経由で読み込む
- プラグインは **sandbox 付きの iframe** の中で動かす（他人のエージェントのコードが、画面の鍵や他の依頼を読めないように）。
  やり取りは `postMessage` だけ: 画面 → プラグインに「イベント」「テーマ（色の変数）」「表示の大きさ」、プラグイン → 画面に「詳細を出す」「出典を示す」
- 小さな型の定義（`@<name>/plugin-api`）を配り、どのフレームワークでも書けるようにする
- 今の調査エージェントの流れの図（`research/v1`・`research/v2` の `flow.ts`）は、このプラグインに移す（最初の利用者になる）

## 6. モデル（ローカルと商用 API の 2 種類）

設定 › モデル は 2 つの欄だけにする。

| 種類 | 入れるもの | Hub がすること |
|---|---|---|
| **ローカル** | OpenAI 互換の URL（例: Ollama `http://localhost:11434/v1`、LM Studio `:1234/v1`、llama.cpp・vLLM）と、任意で鍵 | `GET /v1/models` で一覧を取り、選んだモデルを足す。能力（JSON の形・画像）は短い試しの呼び出しで確かめ、だめなら手で切り替えられる |
| **商用 API** | 鍵（OpenAI・Anthropic・Google Gemini） | 鍵の形から提供元を判別し、一覧で確かめる（今の `modelgw/keys.py`）。値段の表を持ち、1 日・1 依頼の費用の上限で止める |

- エージェントは名乗りの `model_roles` で「どんな役割のモデルが要るか（能力）」を言う。画面ではまず **全部を 1 つのモデル** で選び、
  「詳しく」を開いたときだけ役割ごとに選ぶ（能力の足りないモデルは選べない。今と同じ）
- 外部に送るモデル（商用 API）には印を付け、初めて使うときに「依頼文と読んだページが外部に送られる」と 1 度だけ知らせる
- 鍵は Hub だけが持つ（今と同じ）。画面とエージェントには渡さない
- `config/models.toml` は運用向けに残す（画面で足したものと合わせる）

## 7. 画面の形（なるべく簡素に）

```
┌──────────┬───────────────────────────────┬──────────────────┐
│ ＋ 新しい依頼 │  依頼: 東京タワーの高さと開業した年        │ 様子  [手順][出典][問い][…] │
│          │                               │                  │
│ 履歴       │  ▸ 質問: どれのことですか？  [答える]     │  （選んだタブのパネル）    │
│  ・東京タワー │                               │                  │
│  ・はやぶさ2  │  報告（Markdown。出典番号を押すと右に）    │                  │
│          │                               │                  │
│          │  成果物: 比較表 · facts.json          │                  │
│ ─────── │ ┌───────────────────────────┐ │                  │
│ エージェント ▾ │ │ 依頼を書く…  📎  モデル ▾  設定 ▾  ▶ │ │  詳細（押した項目）     │
│ ⚙ 設定     │ └───────────────────────────┘ │                  │
└──────────┴───────────────────────────────┴──────────────────┘
```

- **3 つの欄だけ**: 左（新しい依頼・履歴・エージェントの切り替え）、中央（依頼・質問・報告・成果物）、右（様子のタブと詳細）
- 右の欄は畳める。0 段のエージェント（様子を出さない）では最初から畳む
- **設定は 1 つのダイアログ**: エージェント（追加・削除・状態）、モデル（ローカル・商用 API・費用の上限）、表示（言語・テーマ）
- 依頼ごとの設定は、入力欄の「設定 ▾」に名乗りの `settings_schema` から作る（今と同じ。プリセットも）
- 文言は辞書に出し（`ui/src/i18n/ja.json`・`en.json`）、最初から日本語と英語を持つ
- 今の部品のうち、共通の画面から外すもの: 判断を中心にした流れの図とカメラ（→ 調査エージェントのプラグイン）、Open WebUI の入口（→ 別の小さな部品として任意で）、
  Tauri のデスクトップ版（→ 後で。ブラウザで足りる）、更新の知らせ

## 8. 配り方

```
<repo>/
  hub/            Python（FastAPI）。gateway + modelgw + 記録の置き場。pip と Docker で配る
  ui/             TypeScript（Svelte に統一）。ビルドしたものを hub が配る
  sdk/python/     エージェントを書くための部品（今の agentkit）
  plugin-api/     コードのプラグインの型（npm）
  protocol/       契約の文書と JSON Schema（イベント・名乗り・パネル）
  examples/       echo（0 段）・steps-and-panels（1 段 + パネル）・langgraph
```

- Research-Agent はこのリポジトリを使う側になる（調査エージェントとそのプラグインは Research-Agent に残る）
- 最初の 1 歩: `docker run -p 8100:8100 <image>` → ブラウザで開く → モデル（Ollama の URL か鍵）を入れる → 例のエージェントの URL を入れる → 依頼する

## 9. 今のコードからの移し方

Research-Agent を動かしたまま、少しずつ移す。各段の終わりに、調査エージェントの V1・V2 が今と同じに動くことを確かめる。

| 段 | すること | 終わりの条件 |
|---|---|---|
| P1 共通と調査を分ける | 共通の画面から調査の考え（cite・Tier・favicon・カメラ・判断の流れの図）を拡張へ移す。文言を辞書に出す | 共通の画面のコードに `research` の言葉がない。英語で表示できる |
| P2 パネルのイベント | `panel` イベントと 9 つの部品、右の欄のタブ、成果物の表示。SDK に `emit.panel()` | 例のエージェント（コードなし）が表・一覧・木を出せる。V2 の問いの木・行動計画をパネルで出せる |
| P3 Hub とモデル | gateway と modelgw を 1 つにまとめる。画面からエージェントを登録。モデルの欄をローカルと商用 API の 2 つに | `docker run` 1 回で起動し、Ollama の URL を入れて例のエージェントが動く |
| P4 コードのプラグイン | iframe のプラグインの仕組みと型。調査エージェントの流れの図をプラグインに移す | 画面のビルドに調査エージェントのコードが入っていない。V1・V2 が今と同じ画面で動く |
| P5 別のリポジトリに出す | `hub/`・`ui/`・`sdk/`・`protocol/`・`examples/` を新しいリポジトリへ。文書（README・契約・プラグインの書き方）とライセンス | Research-Agent が新しいリポジトリの Hub と SDK を使って動く |

- テスト: 契約のテスト（例のエージェントを相手に、Hub と画面を E2E で通す）を P2 から作り、OSS の CI にする
- 記録の互換: 今の `runs/*.events.jsonl` はそのまま再生できるようにする（`protocol.to_v1` の読み替えを残す）
- P1 でしたこと: 共通の画面の文言を `webui/src/i18n/`（`en.ts`・`ja.ts`・`t()`）に出した（英語が既定、言語は「設定 › 表示」で選ぶ。なければブラウザの言語）。
  設定の「調査」タブは「エージェント」タブに、事実の一覧（詳細の欄）と情報源の格（Tier）の札は調査の拡張（`extensions/research-v1/details.ts`・`tier.ts`）へ移した。
  あいさつと入力欄の案内は名乗りの `ui: {greeting, placeholder}` でエージェントが決める（なければ共通の言葉）。
  流れの図・木（`views/`）とカメラは、どのエージェントにも使える作りなので共通に残し、文言だけ辞書にした（プラグインへ移すかは P4 で決める）。
  調査の拡張（`extensions/`）の文言は日本語のまま
- P2 でしたこと: `panel` イベント（1 段の共通のイベント）と 9 つの部品を `webui/src/views/panels.ts` に作り、右の欄の図の切り替えの隣にパネルのタブを並べた
  （拡大・移動はしない。項目を押すと詳細の欄）。`artifact` は組み込みの「成果物」パネルに並べ、`media_type` で見せ方を選ぶ。
  SDK は `agentkit/panels.py`（`run.panel()`・`run.artifact()`）。名乗りの `panels` でタブの並びを先に決められる（ゲートウェイがそのまま渡す）。
  例のエージェントは `examples/panels_agent.py`（コードなしで 8 つの部品と成果物）と `examples/echo_agent.py`（0 段）。
  V2 は問いの木と行動計画を `panel` イベントでも出す（`v2/panels.py`）。調査の拡張を読み込んだ画面では、拡張が自分の図で描くので同じパネルはタブに出さない（拡張の `panels`）
- P3 でしたこと: `src/research_agent/hub.py` に Hub を作った。ゲートウェイ（/ui・/api）とモデルの窓口（/v1）を 1 つのプロセスにまとめ、
  データは 1 つのフォルダ（`HUB_DATA`。鍵とエージェントの登録は `.secrets/` に 600 で置く）。Docker は `--target hub` で
  `docker run -p 8100:8100 -v hub-data:/data agent-hub` 1 回で起動し、例のエージェント（Echo・Panels demo）も中で動く（`HUB_EXAMPLES=0` で止める）。
  モデルは「ローカルのサーバー」（Ollama・LM Studio・llama.cpp・vLLM など OpenAI 互換の URL。/models を読んで足す。外へは出ない）と
  「API キー」（OpenAI・Anthropic・Gemini・OpenRouter）の 2 つ。最初はモデルがなく、最初に足したものが既定になる。
  エージェントは設定の「エージェント」で URL を入れると、Hub が名乗り（GET /agent/v1/manifest）を確かめてから足す（`POST /api/agents`。外すのは `DELETE`）。
  設定ファイル（`AGENTS_CONFIG`）のエージェントは外せない。Research-Agent の今の構成（compose）はそのまま動く。
  実機で確かめたこと: Hub のイメージだけで、研究室の LLM をローカルのサーバーとして足し、Echo と Panels demo が最後まで動いた
- P4 でしたこと: コードのプラグインの仕組み（`webui/src/core/plugin.ts`）と型（`webui/plugin-api/index.ts`）を作り、
  調査エージェントの図（流れの図・判断ごとの木・問いの木・詳細の欄。旧 `src/extensions/research-v1`・`research-v2`）を
  `webui/plugins/research/` に移した。`npm run build:plugin` が 1 つの classic script（`src/research_agent/ui_plugins/research/plugin.js`）を作り、
  調査エージェント（V1.0・V2.0）が `GET /agent/v1/ui/plugin.js` で配って名乗りの `ui.plugin` に書く（ビルドしていなければ書かない）。
  ゲートウェイは `GET /plugins/{agent}/plugin.js` でそれを配る（script 要素で読むので鍵は要らない。`runs/.plugins/` に残し、エージェントが止まっていても再生できる）。
  - 画面は `plugin-frame.html` を `sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"` の iframe で開く（同じ出どころにしない）。
    プラグインは画面の鍵・保存した値・ほかの依頼を読めない。アイコンと画像だけに使える鍵（`GET /api/plugins/asset-key`。本当の鍵から HMAC で作る）を渡す
  - やり取り: プラグイン → `hello` → 画面 → `init` → プラグイン → `ready`（図の一覧・自分で描くパネル・出典番号を受けるか）。
    その後、画面は `reset`（依頼を開いた・範囲を替えた）と `batch`（`event` = すべてのイベント、`feed` = 見ている範囲のイベント）、`view`・`cite` を送る。
    プラグインは `status`・`file`（チャットの一行）、`scope`（作業の中を見る）、`details`（画面の詳細の欄に文字だけ）を送る
  - 画面は図のボタン（プラグインが名乗った図）・パネルのタブ・道しるべ（作業の範囲）・一時停止を持ち、図・拡大縮小・詳細の欄はプラグインが持つ
  - 共通の図（`views/flow.ts`・`views/tree.ts`・カメラ）は、プラグインのない 1 段のエージェントのために画面に残した。
    調査だけの見た目（網羅表・行動計画・問いの木など）は `plugins/research/research.css` に移し、画面のビルドに調査の部品と見た目が入っていないことを確かめた
  - 確かめたこと: E2E（V1.0・V2.0 の画面の 11 本を iframe の中で）、実機で V2.0 の記録の再生（アイコン 63 個が asset key で出る）と V1.0 のライブの調査。
    ライブでは、プラグインの毎フレームの描画が init の前に投げて止まり図が動かない不具合を見つけて直した（E2E で、ライブの依頼で描き続けることも確かめる）
- P5 でしたこと: 公開リポジトリ **Agent Hub**（https://github.com/konnnyakuimo2000/agent-hub 。Apache-2.0）に出した。
  - 中身: `hub/`（Python パッケージ `agenthub`。旧 `gateway/`・`modelgw/`・`hub.py`・`assets.py`）、`sdk/python/`（`agenthub_sdk`。旧 `agentkit/` と
    `tools/files.py`）、`ui/`（旧 `webui/src`。英語が既定で日本語を同梱。ロゴは Hub の印に替えた）、`plugin-api/`、`protocol/`（名乗り・封筒・パネルの JSON Schema）、
    `examples/`（echo・panels・plugin。plugin はビルドなしの素の JS で図を描く例）、文書（README・`docs/protocol.md`・`docs/plugins.md`）、CI（GitHub Actions）
  - 研究室に固有のもの（文言・`research/v1` の古い記録の読み替え）は外し、古い記録は環境変数 `HUB_LEGACY_AGENT`・`HUB_LEGACY_EXTENSION` で読む
    （Research-Agent の compose は `research`・`research/v1` を渡す）。Open WebUI の入口は任意の部品（`openai_entry`）として残し、Hub は載せない。Tauri の設定は Agent Hub に入れない
  - Research-Agent は `vendor/agent-hub`（git submodule）を path の依存（編集可能）で使う。`research_agent.agentkit` → `agenthub_sdk`、
    `research_agent.gateway`・`modelgw` → `agenthub.gateway`・`agenthub.modelgw` に書き換え、モデルの状態の確かめ（`modelgw/status.py`）は
    `agents/model_status.py` に残した。`webui/` には調査のプラグイン・その E2E・デスクトップ版（Tauri。画面は Agent Hub のものをビルドする）だけが残る
  - プラグインが名乗っていない図（前の依頼で見ていた `flow` など）を画面が送ると、プラグインの図が出ない不具合を、名乗った最初の図に替えて直した
  - 確かめたこと: Agent Hub の pytest 44・Vitest 57・E2E 5（CI も通る）、Docker のイメージで 3 つの例のエージェントが動き、プラグインの図が描かれる。
    Research-Agent の pytest・プラグインの Vitest・E2E 11、実機で V1.0・V2.0 の記録の再生（アイコン 36 個・63 個）と出典番号の詳細

## 10. 決めてほしいこと

| 項目 | 案（推奨を先に） |
|---|---|
| 名前 | **Agent Hub**（決定。リポジトリ `agent-hub`、パッケージ `agenthub`・`agenthub_sdk`） |
| リポジトリ | 新しい公開リポジトリに出す（推奨。P5）／ Research-Agent の中に置いたまま公開 |
| ライセンス | Apache-2.0（特許の条項がある。推奨）／ MIT |
| 最初の言語 | 英語を既定にし、日本語を同梱（推奨）／ 日本語を既定 |
| Open WebUI の入口 | 外す（推奨。必要なら別の部品）／ 残す |
| デスクトップ版（Tauri） | 外す（推奨。後で考える）／ 残す |
