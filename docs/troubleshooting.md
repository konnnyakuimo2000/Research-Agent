# 困ったとき

まず次の 2 つ（何も変えない）:

```sh
scripts/doctor.sh     # submodule・Docker・設定（APP_ENV・MODEL_MODE と必須の項目）・compose・各サービス
scripts/status.sh     # 各サービスの状態・CPU とメモリ・記録の大きさ
```

Windows の PowerShell では `docker compose ps` と `docker compose logs --tail 100 webui model-gateway`。

## 起動・準備

| 症状 | 原因と対処 |
|---|---|
| `vendor/agent-hub がありません` | submodule を取っていない。`git submodule update --init --recursive`（`scripts/bootstrap.sh` もする） |
| submodule を取るときに `not our ref` などで失敗する | このリポジトリが決めた Agent Hub のコミットが、まだ GitHub にない（Agent Hub を先に push する） |
| `Docker のエンジンに接続できません` | Docker Desktop を起動する。Codespaces では数十秒待ってもう一度 |
| `docker compose ... は古すぎます` | Docker Desktop・Compose を 2.20 以上にする |
| `SEARXNG_SECRET がありません`・SearXNG がすぐ止まる | `scripts/bootstrap.sh` が作る（手で作るなら `.env` にランダムな文字列） |
| モデルの窓口が起動しない（ログに「モデルの設定に誤りがあります」） | `MODEL_MODE=lab` なのに `VL_BASE_URL` がない、URL の形が違う、例の値（`<server-ip>`）のまま。`.env` を直して `docker compose up -d model-gateway` |
| 前は動いた `docker compose up` が `VL_BASE_URL` のエラーで止まる | 古い `docker-compose.yml`。新しい版では `VL_BASE_URL` は任意 |
| `イメージ research-agent:local がありません` | `scripts/start.sh --build`（または `docker compose build webui`） |
| 画面が 3 分たっても応答しない | `docker compose logs webui model-gateway`。メモリが足りないとき（2 コアの Codespaces で Open WebUI も動かしている）は Open WebUI を止める |

## 画面・鍵

| 症状 | 原因と対処 |
|---|---|
| `This hub is reached through a proxy, so it needs a key…`（403） | 入口を通ったのに `AGENT_API_KEY` がない。`scripts/bootstrap.sh`（`APP_ENV=lab` では作る）か `.env` に書いて `docker compose up -d webui`。Codespaces の中では出ない（GitHub のログインが守るので鍵なしで通す） |
| 鍵の欄が何度も出る（401） | 鍵が違う。`.env` の `AGENT_API_KEY`（Codespaces の Secret を使っているならその値）を貼る。鍵を変えたら各ブラウザで入れ直す。前の版で作った Codespace なら、`.env` の `AGENT_API_KEY=` を空にして `scripts/start.sh` でも鍵の欄は消える |
| 作業の流れが止まって見える | 通信が切れても画面はつなぎ直す（最後に受け取った時刻が出る）。長く続くなら再読み込み |
| 調査の図が出ない（デスクトップアプリ） | つなぐ先のゲートウェイが新しい版か確かめる（`/ui/plugin-frame.html` を配る版） |

## モデル・費用

| 症状 | 原因と対処 |
|---|---|
| 「使えるモデルがまだありません」 | チャットの上の「モデルを設定する」で鍵を貼ってモデルを選ぶ。ローカルのサーバーは 設定 › モデル の「＋ ローカルのサーバー」 |
| 鍵を入れても「受け付けられない」 | 鍵の打ち間違い・提供元の側で無効・お金の設定がない。提供元の画面で確かめる |
| 「値段を入れてください」 | 値段が自動で見つからなかった外部のモデル。値段（100 万トークンあたりのドル）を入れる（無料なら 0）か、「値段なしで使う」にチェックする（費用を数えられず、上限で止まらない） |
| 調査が途中で「上限」で止まる（402） | 費用の上限（`config/models.toml` の `[limits]`。既定 1 日 $5・1 調査 $1）。上げるなら自分で書き換えて `docker compose up -d model-gateway` |
| 「LLM の出力が JSON になりませんでした」 | モデルが JSON スキーマに沿えない。JSON スキーマに対応したモデルを選ぶ（足すときに「JSON スキーマに沿える」にチェック） |
| 研究室の LLM が `timed out`（`scripts/check_env.py`） | 学外なら VPN につなぐ。研究室の LLM が使えなくても、外部の API には回さない（失敗として返る） |
| 画像の確認の役割が選べない | そのモデルが画像を読めない（`vision`）。読めるモデルを選ぶ |

## データ

| 症状 | 原因と対処 |
|---|---|
| Codespace を消したら記録がない | 消す前に `scripts/backup.sh` で写しを作り、ダウンロードしておく（[codespaces.md](codespaces.md) の 5） |
| `scripts/restore.sh` が「動いています」で止まる | 先に `scripts/stop.sh` |
| `scripts/restore.sh` が「写しを確かめられませんでした」で止まる | 写しが壊れているか、途中までしかダウンロードできていないか、`scripts/backup.sh` で作った写しではない（上の行に理由が出る）。今の記録は変わっていないので、別の写しで試す。新しい版で作った写しなら、先に `scripts/update.sh` |
| `scripts/restore.sh` が「動いているかを確かめられませんでした」で止まる | Docker が動いているかを確かめる（`docker compose ps`）。確かめられないまま入れ替えはしない |
| `runs/` のファイルを消せない（Linux・Codespaces） | コンテナが root で書いたもの。`scripts/stop.sh` の後 `sudo rm`、または画面の「削除」を使う |
