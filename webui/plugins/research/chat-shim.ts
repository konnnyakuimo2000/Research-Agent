// プラグインのビルドでは @ui/panels/chat.ts をこれに置き換える（vite.plugin.config.ts）。
// チャットは画面（iframe の外）にあるので、状態の一行と読んだファイルの名前を postMessage で渡す
import { send } from "../../../vendor/agent-hub/plugin-api/index.ts";

export function now(text: string): void { send({ type: "status", text }); }
export function chatFile(name: string): void { send({ type: "file", name }); }
