# Research-Agent

日本語 | [English](README.en.md) · [使い方を選ぶ](#使い方を選ぶ) · [最初の依頼](#最初の依頼) · [ドキュメント](docs/README.md)

**Webや手元の資料を調べて、出典をたどれるレポートを作ります。**

「はやぶさ」と「はやぶさ2」の目的はどう違う？　デモでは、2つの探査機を比較した表から、引用番号をクリックして根拠となる原文を開きます。確認できなかった点もレポートに残ります。

<a href="https://github.com/konnnyakuimo2000/Research-Agent/releases/download/v0.1.0-beta.1/research-agent-demo.mp4">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/comparison-sources.png">
    <img src="docs/media/research-agent-demo.webp" alt="はやぶさ2の調査過程をたどり、比較表の引用番号から出典の該当箇所を開くデモ。クリックでMP4をダウンロード">
  </picture>
</a>

[デモをダウンロード（MP4・27秒・2.2 MB）](https://github.com/konnnyakuimo2000/Research-Agent/releases/download/v0.1.0-beta.1/research-agent-demo.mp4) · テスト用の調査記録を再生しています。検索やモデルの応答はサンプルです。

## 使い方を選ぶ

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1)

| 起動方法 | こんなときに | 必要なもの |
|---|---|---|
| [GitHub Codespaces](#github-codespaces) | インストールせずに試したい | GitHubアカウントと外部モデルのAPIキー |
| [ローカルWeb](#ローカルweb) | 自分のPCで使いたい。ローカルモデルも試したい | Git、Docker、Docker Compose |
| [デスクトップアプリ](#デスクトップアプリ) | Windowsでトレイに常駐させ、完了通知を受けたい | ローカルWebの起動とアプリのビルド |

調査にはモデルが必要です。Anthropic、OpenAI、Google Gemini、OpenRouterのAPIキーを使えます。ローカルではOllamaなどのモデルサーバーも選べます。

> **費用について**　1回の調査でモデルを数十〜数百回呼び出すことがあります。既定の予算は1調査あたり1米ドル、1日あたり5米ドルです。見積もりに基づくため、実際の請求額が予算を超えることがあります。「値段なしで使う」を選んだモデルには予算が適用されません。Codespacesの利用料は別です。[費用の詳細](docs/codespaces.md)

### GitHub Codespaces

1. [Open in GitHub Codespaces](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1) から **Create codespace** を選びます。初回の準備には5〜10分ほどかかります。
2. ターミナルに「Research-Agent の画面」と表示されたら、**ポート** タブで **8100** の地球儀アイコンを押します。
3. ポートは **Private** のまま使います。Publicにすると、URLを知る人があなたのAPIキーで調査できてしまいます。

終了時は [Codespaces一覧](https://github.com/codespaces) で **Stop codespace** を選びます。削除する前に `scripts/backup.sh` でバックアップを作り、PCにダウンロードしてください。[再開とバックアップの手順](docs/codespaces.md)

### ローカルWeb

Dockerを起動し、以下をターミナルで実行します。Docker Compose 2.20以降が必要です。WindowsではGit BashかWSLを使います。[手動でセットアップする場合](docs/setup.md)

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
scripts/bootstrap.sh
```

起動したら [http://localhost:8100/ui/](http://localhost:8100/ui/) を開きます。停止は `scripts/stop.sh`、再開は `scripts/start.sh`、バックアップは `scripts/backup.sh` です。

<details>
<summary>Open WebUIから依頼する（任意）</summary>

`scripts/start.sh --with-openwebui` を実行し、[Open WebUI](http://localhost:3000) を開きます。
モデル一覧で `research-agent`（V1.0）か `research-agent-v2`（V2.0）を選んで依頼します。
調査の流れと出典は [Research-Agent](http://localhost:8100/ui/) の履歴で確認できます。

Open WebUIの会話は別に保存され、`scripts/backup.sh` の対象外です。[データの保存場所](docs/architecture.md)

</details>

### デスクトップアプリ

Windows向けのアプリです。現在はソースからビルドしてインストールします。[ビルド手順](docs/setup.md#デスクトップアプリwindows)

[ローカルWeb](#ローカルweb) を起動し、アプリの「つなぐ先」に `http://localhost:8100` を入力します。
ウィンドウを閉じてもトレイに残り、調査の完了や回答待ちを通知します。トレイの「終了」でアプリを閉じても、Docker側のサービスは動き続けます。

## 最初の依頼

1. チャット上部の **モデルを設定する** でAPIキーを入力し、候補から **このモデルを使う** を選びます。ローカルモデルは **設定 → モデル → ＋ ローカルのサーバー** から追加します。
2. 上部のエージェント選択メニューで **Research-Agent V2.0** に切り替えます。初期選択はV1.0です。
3. 次の依頼を送ります。

```text
「はやぶさ」と「はやぶさ2」の打ち上げ年と目的を表で比較してください。
項目ごとに出典を示し、確認できなかった点は分けてください。
```

右側の「問い」で、どの項目に答えが見つかったかを確認できます。調査が終わったら、レポートの引用番号を押して、原文が表の内容を裏付けているか確かめてください。

## エージェントの使い分け

| エージェント | 得意なこと | 依頼の例 |
|---|---|---|
| Research-Agent V2.0（開発中） | 複数の対象を比較する、条件に合う候補を探す、添付資料を調べる | 「このPDFの主張を裏付ける論文を探して」 |
| Research-Agent V1.0 | 1つの対象を調べる | 「東京タワーの高さと完成年を調べて」 |
| チャット | Web検索を使わずに回答する | 「この文を短くして」 |

[画面の使い方と添付できるファイル](docs/usage.md) · [独自のエージェントを追加する](https://github.com/konnnyakuimo2000/agent-hub#write-an-agent)

## データと設定

- **外部への送信**　外部モデルを選ぶと、依頼文、検索語、閲覧ページの本文、添付資料から抽出した文章や画像が提供元に送られることがあります。ローカルモデルでもWeb検索ではSearXNGを通して検索エンジンに問い合わせ、各サイトからページを取得します。[プライバシー](PRIVACY.md)
- **APIキーの管理**　画面で登録するか、環境変数を使う場合は `.env` またはCodespaces Secretsに保存します。キーはGitにコミットしないでください。
- **モデルの接続**　`APP_ENV` は通常 `local`、Codespacesでは `codespaces` です。`MODEL_MODE` は既定で `external`、ローカルで `VL_BASE_URL` が設定されている場合は `hybrid` です。自前のサーバーへの接続に失敗しても、有料APIに自動で切り替わりません。`scripts/doctor.sh` で接続を確認できます。

## ドキュメント

[ドキュメント一覧](docs/README.md) · [セットアップ](docs/setup.md) · [構成とデータの削除](docs/architecture.md) · [トラブルシューティング](docs/troubleshooting.md)

[変更履歴](CHANGELOG.md) · [脆弱性の報告](SECURITY.md) · [開発への参加](CONTRIBUTING.md)

## ライセンス

[Apache License 2.0](LICENSE)。画面と共通機能には [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub)（Apache-2.0）を使っています。
