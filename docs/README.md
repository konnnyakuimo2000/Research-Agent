# 文書の目次

初めて使う人は上から順に。仕組みを知りたい人・直したい人は「開発する人へ」から。

## 使う人へ

| 文書 | 内容 |
|---|---|
| [codespaces.md](codespaces.md) | GitHub Codespaces で試す（PC に何も入れない）。モデルの設定、費用、記録の写し |
| [setup.md](setup.md) | 自分の PC で動かす（Docker）。よく使うコマンド、デスクトップ版のビルド |
| [usage.md](usage.md) | 画面の使い方。依頼の出し方、報告と出典の見方、設定 |
| [troubleshooting.md](troubleshooting.md) | 困ったとき |

## 開発する人へ

| 文書 | 内容 |
|---|---|
| [architecture.md](architecture.md) | 構成、設定の優先順位、データの置き場と消し方、安全のための決まり |
| [research_agent_v2_spec.md](research_agent_v2_spec.md) | 調査エージェント V2.0 の仕様 |
| [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub) | 画面と共通の部品（別のリポジトリ。`vendor/agent-hub` に入れている） |

### 設計の資料（design/）

今の設計の根拠。各文書の先頭に、実装済みの範囲と構想の範囲を書いている。

| 文書 | 内容 |
|---|---|
| [design/task_flow_design.md](design/task_flow_design.md) | V1.0 の調査の流れ（具体例から作った設計） |
| [design/telemetry_design.md](design/telemetry_design.md) | 調べている様子の画面（テレメトリー）の設計 |
| [design/telemetry_enhancement_plan.md](design/telemetry_enhancement_plan.md) | 画面とエージェントの分離、モデルの窓口、画面の部品化 |
| [design/oss_webui_design.md](design/oss_webui_design.md) | 画面を Agent Hub として切り出した設計 |

### 評価（evaluation/）

| 文書 | 内容 |
|---|---|
| [evaluation/hard_prompts.md](evaluation/hard_prompts.md) | モデルを試す難しい問題（正解は確認済み） |
| [evaluation/v2_competency_questions.md](evaluation/v2_competency_questions.md) | V2.0 が答えられなければならない問いの一覧（**下書き**。正解の列は未記入） |

### 過去の記録

- [reports/](reports/) — 日付付きの検証の記録（その時点の版での結果）
- [archive/](archive/) — 役目を終えた資料（最初の要件、V1.0 の実装計画）。今の構成とは違うところがある
