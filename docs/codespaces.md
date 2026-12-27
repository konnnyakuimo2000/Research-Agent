# GitHub Codespaces で使う

研究室のネットワーク・研究室の LLM・GPU なしで、外部の AI の API（Anthropic・OpenAI・Google Gemini・OpenRouter）だけで使う。
シェルのコマンドは入れなくてよい（困ったときの確かめ方だけコマンドを書いている）。

## 1. 始める

1. GitHub のこのリポジトリの **Code › Codespaces › Create codespace on main**（README の「Open in GitHub Codespaces」でもよい）。
   マシンは 2 コアで動く。4 コアだと初めの準備と V2.0 の調査が速い
2. 準備を待つ。作ったときに `.devcontainer/post-create.sh` が自動で次をする（初回 5〜10 分）
   - Agent Hub（`vendor/agent-hub`。git submodule）を、このリポジトリが決めたコミットで取る
   - `.env` を作り、秘密の値（`SEARXNG_SECRET`）をランダムに作る。`APP_ENV=codespaces` を書く
   - イメージを作り、画面・モデルの窓口・エージェント（V1.0・V2.0・チャット）・SearXNG を起動する（Open WebUI は起動しない）
   - 終わるとターミナルに `Research-Agent の画面: https://<名前>-8100.app.github.dev/ui/` と出る
3. 画面を開く: 下の **ポート** タブの 8100 の行の地球儀のアイコン（または上の URL）。ポートは **Private** のまま使う。
   最初に GitHub の「You are about to access a development port」という注意が出たら **Continue** を押す
   （GitHub のログインが要る。Public にすると誰でも開けてしまうので変えない）
4. 画面の鍵（合言葉）の入力は要らない。Private のポートは GitHub のログインで自分だけが開けるため。
   **ポートを Public に変えない**（変えると、URL を知った誰もがあなたの API キーで調べられてしまう）
5. **モデルを設定する**: チャットの上の「モデルを設定する」（または 設定 › モデル の「＋ API キー」）を押し、鍵を貼る。
   貼ると自動で確かめ、鍵の形から提供元が分かる（`sk-ant-` Anthropic・`sk-or-` OpenRouter・`AIza` Gemini・`sk-` OpenAI）。
   おすすめのモデルが値段（100 万トークンあたりのドル）と一緒に出るので、「このモデルを使う」を押すだけでよい。
   選んだモデルが窓口の既定になり、このブラウザのすべての役割で使われる。ほかのモデルは下の一覧から検索して選べる
6. （任意）**モデルを替える**: チャットの上のモデルの表示を押すと 設定 › モデル が開く。行を押すだけで替わる。
   役割（判断・読み取り・画像・報告）ごとに分けたいときは、その下の「役割ごとに選ぶ」
7. **調べる**: 依頼を書いて送る。右に作業の流れが伸びていく。エージェント（V1.0・V2.0 など）はチャットの上のメニューで選ぶ。
   調査の費用は、チャットの上の丸の印（その調査の上限に対する割合。8 割で黄、上限で赤。指を置くと金額）

モデルをまだ設定していないと、チャットの上に「使えるモデルがまだありません。…」と「モデルを設定する」のボタンが出る。

値段は、Claude は既知の表、OpenRouter は提供元の一覧、それ以外（OpenAI・Gemini）は OpenRouter の公開のモデル一覧
（openrouter.ai。鍵は送らない。`MODEL_PRICE_LOOKUP=off` で止める）から入る。どこにも値段がないモデルは、自分で値段を
入れるか、「値段なしで使う」にチェックしたときだけ使える（費用を数えられず、上限で止まらない）。

## 2. 止める・再開する・作り直す

| したいこと | すること | 記録・設定・鍵 |
|---|---|---|
| 止める | GitHub の Codespaces の一覧で「Stop codespace」（しばらく使わないと自動で止まる） | 残る |
| 再開する | 一覧から開く。`.devcontainer/post-start.sh` がサービスを戻す（イメージは作り直さない） | 残る |
| コンテナを作り直す | コマンドパレット「Codespaces: Rebuild Container」。イメージがなければ作る | 残る（`/workspaces` の中にある） |
| Codespace を消す | 一覧で「Delete」 | **消える**。先に下の「記録の写し」 |

止めている間は CPU の時間は数えられない（保存の容量は数えられる。GitHub の Codespaces の料金を確かめる）。

## 3. 新しい版にする

ターミナルで `scripts/update.sh`（`git pull`・submodule を決めたコミットにそろえる・イメージを作り直して起動）。
記録・設定・鍵はそのまま。

## 4. API キーと費用

- **鍵の置き場**: 画面から入れた鍵は、モデルの窓口だけが `runs/.secrets/model_keys.json`（持ち主だけが読める。git の外）に置く。
  画面には末尾 4 文字しか返さない。外すときは 設定 › モデル の一覧の「外す」
- **画面の鍵（合言葉）**: Codespaces では作らない（GitHub のログインが守る）。それでも合言葉を付けたいときは、GitHub の
  Settings › Codespaces › Secrets に `AGENT_API_KEY`（16 文字以上）を作り、このリポジトリを選ぶ。画面を開くと鍵の欄が出る。
  `.env` には書かれない（環境変数で渡した鍵を、Research-Agent がファイルに写すことはない）
- **費用がかかるとき**: 外部の API のモデルを選んで調べたときだけ（各社の料金で、各社から請求される）。
  1 回の調査で数十〜数百回モデルを呼ぶ。上限は `config/models.toml` の `[limits]`（既定: 1 日 $5・1 調査 $1）。
  送る前にその呼び出しの最大の費用を見込み（入力の文字数と出力の上限から多めに）、使用済みと合わせて上限を超えるおそれが
  あれば、その呼び出しの出力の上限を残りに収まる量まで縮めて送る（縮めても 1,024 トークンに届かなければ断る）。
  見込みに使った出力の上限は、モデルに送る依頼にも必ず書く。同時に動く調査があっても、この見込みの範囲では上限を超えない。
  上限の近くでは、長い答えが途中で切れることがある。
  ただし見込みは目安で、会社の数えた入力のトークン数が文字数より多いとき（画像・記号の多い文など）や、出力の上限を
  受け付けないモデル（`drop_params` に上限の項目を書いたもの）では、上限を少し超えることがある。余裕を持って決める。
  値段の分からない外部のモデルは無料とみなさない。
  「値段なしで使う」にチェックしたときだけ使え、その費用は数えられず、上限でも止まらない
- **外部に送られるもの**: 依頼文、検索結果と読んだページの本文、添付したファイルから読み取った文、画像（画像の確認の役割）。
  選んだモデルの会社にだけ送る。外部のモデルを選んでいると、チャットの上のモデルの名前の前に地球の印が出る（指を置くと「外部のモデルに依頼文と読んだページを送ります」）
- 研究室の LLM には、このモード（`MODEL_MODE=external`）では一切送らない

## 5. 記録の写し（Codespace を消す前に）

```sh
scripts/backup.sh                     # backups/research-agent-<日時>.tar.gz（秘密の値を含む。持ち主だけが読める）
```

エクスプローラーで `backups/` のファイルを右クリック →「ダウンロード」で手元に保存する。GitHub には上げない
（`backups/` は git の外）。新しい Codespace に戻すときは、ファイルをエクスプローラーにドラッグして入れ、

```sh
scripts/stop.sh
scripts/restore.sh backups/research-agent-<日時>.tar.gz   # 今の記録は runs.before-restore-<日時>/ に移す
scripts/start.sh
```

写しはまず別のフォルダーに展開して確かめ（開けるか、SQLite が壊れていないか）、確かめられたときだけ入れ替える。
壊れた写しなら「今の記録はそのままです」と出て、何も変わらない。写しの作成も、途中で失敗したときは一時ファイルを残さない。

写しの `.env` は `.env.restored` に置かれる（今の `.env` は変えない。前の鍵を使うなら中身を移す）。

## 6. Agent Hub（submodule）を更新する

このリポジトリは `vendor/agent-hub` のコミットを決めている。勝手に最新には追従しない。新しい Agent Hub を取り込むときは:

```sh
git -C vendor/agent-hub fetch origin
git -C vendor/agent-hub checkout <コミット>     # 確かめた版
git add vendor/agent-hub && git commit -m "Update Agent Hub"
scripts/start.sh --build
```

## 7. 困ったとき

まず `scripts/doctor.sh`（設定・Docker・各サービスを確かめる。何も変えない）と `scripts/status.sh`。
よくあることは [troubleshooting.md](troubleshooting.md)。

| 症状 | 対処 |
|---|---|
| 準備が途中で止まった | ターミナルで `scripts/bootstrap.sh`（何度実行してもよい）。記録は `/tmp/research-agent-setup.log` |
| 画面が開かない | ポートタブに 8100 がなければ `scripts/start.sh`。開いても 502 なら 1 分ほど待つ |
| 鍵の欄が出る | Secrets の `AGENT_API_KEY` を使っているならその値を貼る。前の版で作った Codespace は `.env` に `AGENT_API_KEY` がある。その値を貼るか、`AGENT_API_KEY=` を空にして `scripts/start.sh` |
| 「使えるモデルがまだありません」 | チャットの上の「モデルを設定する」で鍵を貼り、モデルを選ぶ |
| 調査が「上限」で止まった | 今日の費用が上限に達した。設定 › 使用量と接続 で確かめる |

## 動作の前提（確かめたこと・まだのこと）

- この PC（Windows + Docker Desktop）で、Codespaces と同じ形（`CODESPACES=true`・`.env` なし・研究室の LLM なし）の
  準備・起動・止める・作り直す・記録の写しと戻しを確かめた
- 本物の Codespaces の上での動き（ポートの転送・docker-in-docker・作成時間）は、まだ確かめていない
