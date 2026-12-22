// 調査エージェントの画面を通しで動かす確認（Playwright）。`npm run e2e`。
// 画面は Agent Hub の画面（../vendor/agent-hub/ui。git submodule）を Vite の開発サーバーで動かし、図は調査のプラグイン
// （npm run build:plugin で作ったもの）が描く。ゲートウェイ・エージェント・LLM は使わない: /api の返事はテストの中で決める（e2e/mock.ts）。
// 共通の画面だけの確認（パネル・Hub・PWA）は Agent Hub の側にある（vendor/agent-hub/ui/e2e）。
// ブラウザは、この PC の Chrome を使う（channel: "chrome"）。Chrome のない環境では `npx playwright install chromium` の後、
// PW_BUNDLED=1 を付けて動かす
import { defineConfig } from "@playwright/test";

const DEV = 5174;    // Agent Hub の側の確認（5173）と同時に動かせるように

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  reporter: "list",
  workers: 1,
  use: {
    channel: process.env.PW_BUNDLED ? undefined : "chrome",
    viewport: { width: 1500, height: 900 },
    locale: "ja-JP",
    baseURL: `http://localhost:${DEV}/ui/`,
  },
  webServer: {
    command: `npx vite build -c vite.plugin.config.ts && cd ../vendor/agent-hub/ui && npx vite --port ${DEV} --strictPort`,
    url: `http://localhost:${DEV}/ui/`, reuseExistingServer: true, timeout: 90_000,
  },
});
