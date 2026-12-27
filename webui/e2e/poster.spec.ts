// README の画像（docs/media/）を、実際の画面とテストの記録（e2e/fixtures。偽物の LLM で作った再生用の記録）から撮る。
// 普段のテストでは撮らない: POSTER_SHOTS=../docs/media npx playwright test poster
import { expect, test } from "@playwright/test";
import { mockApi, stage, v2Run } from "./mock.ts";

declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.POSTER_SHOTS || "";

test("README の画像: 比べる調査の報告と、引用番号から開いた根拠", async ({ page }) => {
  test.skip(!SHOTS, "POSTER_SHOTS を付けたときだけ撮る");
  await page.setViewportSize({ width: 1600, height: 900 });
  const run = v2Run("compare");
  await mockApi(page, [run]);
  await page.goto(`?run=${run.id}&speed=0`);
  await expect(page.locator("#chat .a .body table")).toContainText("2003年に打ち上げ");
  await page.locator("#chat .a .body table").scrollIntoViewIfNeeded();
  await page.locator("#chat .cite").first().click();
  await expect(stage(page).locator("#dBody")).toContainText("原文に引用が見つかった記述");
  await page.waitForTimeout(800);                                   // 図の動きが落ち着くまで
  await page.screenshot({ path: `${SHOTS}/comparison-sources.png` });
});
