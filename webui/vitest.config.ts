// 調査のプラグインの部品のテスト（plugins/**/*.test.ts）。共通の画面の部品は Agent Hub の画面のソースから読む
import { defineConfig } from "vitest/config";
import { fileURLToPath } from "node:url";

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));

export default defineConfig({
  resolve: { alias: [{ find: /^@ui\//, replacement: here("../vendor/agent-hub/ui/src/") + "/" }] },
  server: { fs: { allow: [".."] } },
  test: { environment: "jsdom", include: ["plugins/**/*.test.ts"], setupFiles: ["plugins/test-setup.ts"] },
});
