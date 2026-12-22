// 調査エージェントの画面のプラグイン（plugins/research。Agent Hub の docs/plugins.md）のビルド。
//   npm run build:plugin → ../src/research_agent/ui_plugins/research/plugin.js（git の外。調査エージェントが /agent/v1/ui/ で配る）
// 1 つの classic script（IIFE）にする: sandbox の iframe（出どころなし）からは module script を CORS なしで読めないため。
// CSS は JS の中に入れる（dom.ts が style 要素にする）。チャットの部品は画面にあるので、postMessage で渡す版に置き換える。
// 共通の画面の部品（@ui/…）は Agent Hub の画面のソース（../vendor/agent-hub/ui/src。git submodule）から読む
import { defineConfig } from "vite";
import { fileURLToPath } from "node:url";

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));

export default defineConfig({
  resolve: {
    alias: [
      { find: "@ui/panels/chat.ts", replacement: here("./plugins/research/chat-shim.ts") },
      { find: /^@ui\//, replacement: here("../vendor/agent-hub/ui/src/") + "/" },
    ],
  },
  build: {
    outDir: "../src/research_agent/ui_plugins/research",
    emptyOutDir: true,
    target: "es2022",
    copyPublicDir: false,
    lib: { entry: here("./plugins/research/main.ts"), formats: ["iife"], name: "ResearchPlugin", fileName: () => "plugin.js" },
  },
});
