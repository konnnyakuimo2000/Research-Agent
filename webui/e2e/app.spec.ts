// 画面を通しで動かす: 終わった調査の再生・設定を適用して送る・狭い画面
import { expect, test } from "@playwright/test";
import { DONE_RUN, mockApi } from "./mock.ts";

test("終わった調査を開くと、報告・流れの図・木・履歴の印が出る", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mockApi(page);
  await page.goto(`?run=${DONE_RUN.id}&speed=0`);
  const chat = page.locator("#chat");
  await expect(chat.locator(".u")).toHaveText("東京タワーの高さ");
  await expect(chat.locator(".a .body h4")).toHaveText("答え");
  await expect(chat.locator(".cite")).toBeEnabled();                     // 出典を見せる拡張がある
  await expect(page.locator("#runMeta")).toContainText("画像も探す: いいえ");
  await expect(page.locator("#runs .run.on")).toHaveAttribute("data-id", DONE_RUN.id);
  await expect(page.locator(".fnode")).not.toHaveCount(0);
  // 出典番号を押すと、そのページの詳細が出る
  await chat.locator(".cite").first().click();
  await expect(page.locator("#drawer")).toHaveClass(/open/);
  await expect(page.locator("#dBody")).toContainText("ja.wikipedia.org");
  // 木に切り替えても、ノードがある
  await page.getByRole("button", { name: "Tree" }).click();
  await expect(page.locator("#canvas .node")).not.toHaveCount(0);
  // 3 列の並び（部品の入れ物が列を取らない）
  const cols = await page.locator(".app").evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  expect(cols).toBe(3);
  expect(errors).toEqual([]);
});

test("Graph に切り替えると、分かったことが知識グラフ（実体 → 述語 → 主張）で出て、主張から引用を開ける", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mockApi(page);
  await page.goto(`?run=${DONE_RUN.id}&speed=0`);
  await expect(page.locator("#chat .a .body h4")).toHaveText("答え");          // 再生し終えた
  await page.getByRole("button", { name: "Graph" }).click();
  const kg = page.locator("#kg");
  await expect(kg).toBeVisible();
  await expect(page.locator("#graph")).toBeHidden();
  await expect(kg.locator(".fnode.kgent .t")).toHaveText("東京タワー");
  await expect(kg.locator(".fnode.kgpred .t")).toHaveText(["高さ", "所在地"]);
  await expect(kg.locator(".fnode.kgpred.weak")).toHaveCount(1);              // 網羅表の状態（出典不足）
  await expect(kg.locator(".fnode.kgpred.miss")).toHaveCount(1);              // 未発見
  const claim = kg.locator(".fnode.kgclaim");
  await expect(claim.locator(".t")).toHaveText("高さは 333 m");
  await claim.click();
  await expect(page.locator("#drawer")).toHaveClass(/open/);
  await expect(page.locator("#dBody")).toContainText("「333メートル」");
  // Flow に戻すと流れの図が出る
  await page.getByRole("button", { name: "Flow" }).click();
  await expect(page.locator("#graph")).toBeVisible();
  await expect(kg).toBeHidden();
  expect(errors).toEqual([]);
});

test("設定で「すばやく」を適用して送ると、その 1 件だけに設定が付く", async ({ page }) => {
  const posted = await mockApi(page, []);
  await page.goto("");
  await expect(page.locator("#headSummary")).toContainText("標準");
  await page.locator("#settingsBtn").click();
  await expect(page.locator("#setTitle")).toBeFocused();
  await page.getByRole("button", { name: "すばやく" }).click();
  await page.getByRole("button", { name: "この依頼に適用" }).click();
  await expect(page.locator("#setPanel")).toHaveCount(0);
  await expect(page.locator("#input")).toBeFocused();
  await expect(page.locator("#headSummary")).toContainText("すばやく");
  await expect(page.locator("#headSummary")).toContainText("この依頼だけ");
  await page.locator("#input").fill("富士山の高さ");
  await page.locator("#input").press("Enter");
  await expect.poll(() => posted.length).toBe(1);
  expect(posted[0]).toMatchObject({ request: "富士山の高さ", agent: "research", settings: { max_seconds: 420, max_pages: 6 } });
  await expect(page.locator("#headSummary")).not.toContainText("この依頼だけ");   // 次の依頼には持ち越さない
});

test("頭の行で V2.0 に切り替えて送ると V2.0 に届き、履歴の札と「V2.0 で調べ直す」が使える", async ({ page }) => {
  const v2run = { ...DONE_RUN, id: "20261207-090000-bbbb", agent: "research-v2", request: "富士山の高さ" };
  const posted = await mockApi(page, [v2run, DONE_RUN]);
  await page.goto("");
  const sw = page.locator(".agentswitch");
  await expect(sw.getByRole("radio")).toHaveText(["V1.0", "V2.0"]);            // 裏処理のチャットは出さない
  await expect(sw.getByRole("radio", { name: "V1.0" })).toHaveAttribute("aria-checked", "true");
  await sw.getByRole("radio", { name: "V2.0" }).click();
  await expect(page.locator("#headSummary")).toContainText("Research-Agent V2.0");   // 設定の要約も同じエージェント
  await page.locator("#input").fill("東京タワーの高さ");
  await page.locator("#input").press("Enter");
  await expect.poll(() => posted.length).toBe(1);
  expect(posted[0]).toMatchObject({ request: "東京タワーの高さ", agent: "research-v2" });
  // 履歴: V2.0 の依頼には札が付く
  await expect(page.locator(`#runs .run[data-id="${v2run.id}"] .vtag`)).toHaveText("V2.0");
  await expect(page.locator(`#runs .run[data-id="${DONE_RUN.id}"] .vtag`)).toHaveText("V1.0");
  // V1.0 の依頼を V2.0 で調べ直す
  await page.locator(`#runs .more[data-id="${DONE_RUN.id}"]`).click();
  await page.getByRole("menuitem", { name: "Research-Agent V2.0 で調べ直す" }).click();
  await expect.poll(() => posted.length).toBe(2);
  expect(posted[1]).toMatchObject({ request: DONE_RUN.request, agent: "research-v2", settings: { images: false } });
});

test("狭い画面: 作業記録に切り替えられ、履歴の引き出しから詳細を開ける", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await mockApi(page);
  await page.goto(`?run=${DONE_RUN.id}&speed=0`);
  await expect(page.locator("#chat .a .body h4")).toHaveText("答え");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);   // 横にはみ出さない
  await page.getByRole("tab", { name: "作業記録" }).click();
  await expect(page.locator(".app")).toHaveClass(/show-tele/);
  await page.getByRole("tab", { name: "チャット" }).click();
  await page.locator("#runsBtn").click();
  await page.locator("#runs .more").first().click();
  await page.getByRole("menuitem", { name: "詳細を見る" }).click();
  await expect(page.locator("#setTitle")).toHaveText("履歴の詳細");
  await expect(page.locator("#setBody")).toContainText("東京タワーの高さ");
});

test("ゲートウェイが鍵を求めたら鍵の欄が出て、入れると開き直して使える", async ({ page }) => {
  await mockApi(page, [DONE_RUN], "lab-secret");
  await page.goto("");
  await expect(page.getByRole("dialog", { name: "ゲートウェイの鍵" })).toBeVisible();
  await expect(page.locator("#gatewayKey")).toBeFocused();
  await page.locator("#gatewayKey").fill("lab-secret");
  await page.getByRole("button", { name: "保存して開き直す" }).click();
  await expect(page.locator("#runs .run")).toHaveCount(1);
  await expect(page.getByRole("dialog", { name: "ゲートウェイの鍵" })).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("agentKey"))).toBe("lab-secret");
});
