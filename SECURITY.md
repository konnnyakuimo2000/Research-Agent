# セキュリティの報告

## 報告のしかた

脆弱性は **公開の Issue に書かず**、GitHub の **Security › Report a vulnerability**（非公開の報告）から送ってください。
次があると早く確かめられます。

- 対象の版（コミットのハッシュか、`vendor/agent-hub` のコミット）と、動かし方（Codespaces・Docker・デスクトップアプリ）
- 再現の手順と、起きたこと・起きるはずだったこと
- 影響（鍵が読める、他人が使える、など）

**API キー・`.env`・調査の記録（`runs/`）をそのまま貼らないでください。** 鍵を誤って貼ったときは、その鍵を提供元で無効にして作り直してください。

## 対象

- 対象は最新のリリース（今は試験版の `v0.1.0-beta.1`）と `main` です
- 画面・記録・モデルの窓口の不具合は [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub/security) が対象のことがあります。どちらか分からないときは、こちらに送ってください

## 使う人へ

- Codespaces のポート 8100 は **Private のまま** 使ってください。Public にすると、URL を知った誰もがあなたの API キーで調べられます
- 他の PC から使えるようにするときは、`AGENT_API_KEY` を設定し、HTTPS の入口を通してください（[docs/setup.md](docs/setup.md)）
- データの置き場と外部に送られるものは [PRIVACY.md](PRIVACY.md) にまとめています
