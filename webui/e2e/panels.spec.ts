// パネル（docs/oss_webui_design.md 5.2）: コードを書かないエージェントの表・一覧・木・成果物が、右の欄のタブに出る
import { expect, test } from "@playwright/test";
import { PANELS_AGENT, PANELS_RUN, mockApi } from "./mock.ts";

test("パネルのイベントだけで、タブ・一覧・表・木・成果物が出て、項目を押すと詳細が出る", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mockApi(page, [PANELS_RUN], "", [PANELS_AGENT]);
  await page.goto(`?run=${PANELS_RUN.id}&speed=0`);
  await expect(page.locator("#chat .a .body")).toContainText("Done.");
  const tabs = page.locator("#panelTabs button");
  await expect(tabs).toHaveText(["Plan", "Sources", "Topics", "成果物"]);
  await tabs.filter({ hasText: "Plan" }).click();
  await expect(page.locator("#panels .plist li")).toHaveCount(2);
  await expect(page.locator("#panels .plist li").first().locator(".pst")).toHaveClass(/done/);
  await expect(page.locator(".hud-right")).toBeHidden();                 // パネルは拡大・縮小しない
  await tabs.filter({ hasText: "Sources" }).click();
  await expect(page.locator("#panels table a")).toHaveAttribute("href", "https://example.org/");
  await page.locator("#panels tr[data-pi]").click();
  await expect(page.locator("#drawer")).toHaveClass(/open/);
  await expect(page.locator("#dBody strong")).toHaveText("Example");
  await tabs.filter({ hasText: "Topics" }).click();
  await expect(page.locator("#panels .ptree li li")).toContainText("green tea");
  await tabs.filter({ hasText: "成果物" }).click();
  await page.locator("#panels [data-pi]").click();
  await expect(page.locator("#dBody table td").first()).toHaveText("Example");
  await page.getByRole("button", { name: "Flow" }).click();               // 図に戻れる
  await expect(page.locator("#panels")).toBeHidden();
  expect(errors).toEqual([]);
});
