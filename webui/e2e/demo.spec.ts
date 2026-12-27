// README のデモ動画（約 30 秒）を、実際の画面とテストの記録（e2e/fixtures/compare.json。偽物の LLM で作った再生用の記録）から撮る。
// 普段のテストでは撮らない: DEMO_VIDEO=<出力先のフォルダー> npx playwright test demo
// 撮った WebM は ffmpeg で MP4 にして、GitHub の Release に添付する（動画は git に入れない）。
import { copyFileSync } from "node:fs";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { mockApi, stage, v2Run } from "./mock.ts";

declare const process: { env: Record<string, string | undefined> };
const OUT = process.env.DEMO_VIDEO || "";
const SIZE = { width: 1600, height: 900 };

test.use({ viewport: SIZE, video: OUT ? { mode: "on", size: SIZE } : "off" });

// 字幕（図の欄の下の中央。操作するところと重ねない）と、押す場所を示す丸（動画にはマウスが映らないため）
async function overlay(page: Page) {
  await page.evaluate(() => {
    const cap = document.createElement("div");
    cap.id = "demoCaption";
    cap.style.cssText = "position:fixed;bottom:52px;left:67.5%;transform:translateX(-50%);z-index:99999;pointer-events:none;"
      + "background:rgba(20,20,24,.86);color:#fff;font:600 22px/1.4 system-ui,sans-serif;padding:8px 18px;border-radius:10px;"
      + "transition:opacity .25s;opacity:0;white-space:nowrap";
    const tag = document.createElement("div");
    tag.id = "demoTag";
    tag.textContent = "サンプル結果の再生（実際の検索・LLM は使っていません）";
    tag.style.cssText = "position:fixed;right:14px;bottom:12px;z-index:99999;pointer-events:none;background:rgba(20,20,24,.7);"
      + "color:#fff;font:13px/1.4 system-ui,sans-serif;padding:4px 10px;border-radius:6px";
    const dot = document.createElement("div");
    dot.id = "demoDot";
    dot.style.cssText = "position:fixed;left:-60px;top:-60px;width:28px;height:28px;margin:-14px 0 0 -14px;border-radius:50%;"
      + "z-index:99999;pointer-events:none;background:rgba(255,196,0,.45);border:2px solid rgba(255,160,0,.95);"
      + "transition:left .45s ease,top .45s ease,transform .15s";
    document.body.append(cap, tag, dot);
  });
}

async function caption(page: Page, text: string) {
  await page.evaluate((t) => {
    const cap = document.getElementById("demoCaption")!;
    cap.textContent = t;
    cap.style.opacity = t ? "1" : "0";
  }, text);
}

// 丸を動かしてから押し、押した後は少し止める（見る人が追えるように）
async function press(page: Page, target: Locator, pause = 1800) {
  const box = await target.boundingBox();
  if (box) {
    await page.evaluate(([x, y]) => {
      const d = document.getElementById("demoDot")!;
      d.style.left = `${x}px`; d.style.top = `${y}px`;
    }, [box.x + box.width / 2, box.y + box.height / 2]);
    await page.waitForTimeout(550);
    await page.evaluate(() => { document.getElementById("demoDot")!.style.transform = "scale(.7)"; });
  }
  await target.click();
  await page.evaluate(() => { document.getElementById("demoDot")!.style.transform = ""; });
  await page.waitForTimeout(pause);
}

test("README の動画: 比較表から出典まで", async ({ page }) => {
  test.skip(!OUT, "DEMO_VIDEO を付けたときだけ撮る");
  test.setTimeout(90_000);
  const run = v2Run("compare");
  await mockApi(page, [run]);
  await page.goto(`?run=${run.id}&speed=0`);
  const table = page.locator("#chat .a .body table");
  await expect(table).toContainText("2003年に打ち上げ");
  await expect(stage(page).locator("#graph .taskrows li")).toHaveCount(2);
  await table.scrollIntoViewIfNeeded();
  await overlay(page);

  // 0–5 秒: 比べた結果の表
  await caption(page, "2 つの探査機を比べた結果");
  await page.waitForTimeout(4500);

  // 5–11 秒: 片方の調査だけをたどる
  await caption(page, "片方の調査だけをたどる");
  await press(page, stage(page).locator("#graph .taskrows li").nth(1), 2600);
  await expect(page.locator("#crumbs .here")).toHaveText("2/2 はやぶさ2を調べる");
  await page.waitForTimeout(1200);

  // 11–17 秒: 全体に戻り、どの問いに答えられたかを見る
  await caption(page, "どの問いに答えられた？");
  await page.keyboard.press("Escape");
  await expect(stage(page).locator("#graph .covrow")).toHaveCount(4);
  await press(page, page.getByRole("button", { name: "問い", exact: true }), 3600);

  // 17–26 秒: 引用番号から根拠を開く
  await caption(page, "引用番号から根拠を開く");
  await press(page, page.getByRole("button", { name: "Tree" }), 1500);
  await press(page, page.locator("#chat .cite").first(), 1200);
  await expect(stage(page).locator("#dBody")).toContainText("原文に引用が見つかった記述");
  await page.waitForTimeout(3500);

  // 26–30 秒: 確かめられなかった点も報告に残る
  await caption(page, "確かめられなかった点も報告に残る");
  await page.waitForTimeout(4000);

  const video = page.video()!;
  await page.close();
  copyFileSync(await video.path(), `${OUT}/research-agent-demo.webm`);
});
