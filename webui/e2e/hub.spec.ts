// Hub（docs/oss_webui_design.md 4.1）: 設定の「エージェント」で、URL を入れてエージェントを足し、外せる
import { expect, test } from "@playwright/test";
import { AGENT, AGENT_V2, CHAT, mockApi } from "./mock.ts";

const ECHO = { ...AGENT, id: "echo", name: "Echo", default: false, extensions: [], graph: null, url: "http://localhost:8111", removable: true, ui: {},
  settings_schema: { type: "object", properties: {} }, presets: {} };

test("URL でエージェントを足すと一覧と選択肢に出て、外すと消える", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mockApi(page);
  const added: unknown[] = [], calls: string[] = [];
  await page.route("**/api/agents**", async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname;
    const body = (data: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });
    if (req.method() === "POST") {
      const { url } = req.postDataJSON(); calls.push(`add ${url}`);
      if (!url.includes("8111")) return body({ detail: "Could not read the manifest" }, 502);
      added.push(ECHO); return body(ECHO);
    }
    if (req.method() === "DELETE") { calls.push(`remove ${path.split("/").pop()}`); added.length = 0; return body({}); }
    return body({ agents: [AGENT, AGENT_V2, CHAT, ...added], default: "research" });
  });
  await page.goto("?panel=agent");
  const list = page.locator("#agentList tr");
  await expect(list).toHaveCount(2);
  await page.fill("#agentUrl", "http://localhost:9999");
  await page.click("#agentAdd");
  await expect(page.locator("[role=alert]")).toContainText("manifest");
  await page.fill("#agentUrl", "http://localhost:8111");
  await page.click("#agentAdd");
  await expect(list).toHaveCount(3);
  await expect(list.last()).toContainText("http://localhost:8111");
  page.once("dialog", (d) => d.accept());
  await page.locator("[data-remove-agent=echo]").click();
  await expect(list).toHaveCount(2);
  expect(calls).toEqual(["add http://localhost:9999", "add http://localhost:8111", "remove echo"]);
  expect(errors).toEqual([]);
});
