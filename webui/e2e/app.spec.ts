// 画面を通しで動かす: 終わった調査の再生・設定を適用して送る・狭い画面
import { expect, test } from "@playwright/test";
import { DONE_RUN, mockApi, stage, v2Run } from "./mock.ts";

test("終わった調査を開くと、報告・流れの図・木・履歴の印が出る", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mockApi(page);
  await page.goto(`?run=${DONE_RUN.id}&speed=0`);
  const chat = page.locator("#chat");
  await expect(chat.locator(".u")).toHaveText("東京タワーの高さ");
  await expect(chat.locator(".a .body h4")).toHaveText("答え");
  await expect(chat.locator(".cite")).toBeEnabled();                     // 出典を見せる拡張がある
  await expect(page.locator("#runMeta")).toHaveAttribute("title", /画像も探す: いいえ/);   // 行は短く、設定は title に
  await expect(page.locator("#runs .run.on")).toHaveAttribute("data-id", DONE_RUN.id);
  await expect(stage(page).locator(".fnode")).not.toHaveCount(0);
  // 図は調査のプラグインが sandbox の iframe（同じ出どころにしない）で描く。画面には図の部品がない
  await expect(page.locator("iframe.plugin:visible")).toHaveAttribute("sandbox", "allow-scripts allow-popups allow-popups-to-escape-sandbox");
  await expect(page.locator("#graph .fnode")).toHaveCount(0);
  // 出典番号を押すと、そのページの詳細が出る
  await chat.locator(".cite").first().click();
  await expect(stage(page).locator("#drawer")).toHaveClass(/open/);
  await expect(stage(page).locator("#dBody")).toContainText("ja.wikipedia.org");
  // 木に切り替えても、ノードがある
  await page.getByRole("button", { name: "Tree" }).click();
  await expect(stage(page).locator("#canvas .node")).not.toHaveCount(0);
  // 3 列の並び（部品の入れ物が列を取らない）
  const cols = await page.locator(".app").evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  expect(cols).toBe(3);
  expect(errors).toEqual([]);
});

test("設定で「すばやく」を選ぶとその場で保存され、送る依頼に設定が付き、次の依頼にも効く", async ({ page }) => {
  const posted = await mockApi(page, []);
  await page.goto("");
  await expect(page.locator("#headSummary")).toContainText("標準");
  await page.locator("#settingsBtn").click();
  await expect(page.locator("#setTitle")).toBeFocused();
  await page.getByRole("tab", { name: "エージェント" }).click();
  await page.getByRole("button", { name: "すばやく" }).click();
  await expect(page.locator("#headSummary")).toContainText("すばやく");          // 押した時点で効く（適用・保存のボタンはない）
  await expect(page.locator("#applyOnce")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.locator("#setPanel")).toHaveCount(0);
  await page.locator("#input").fill("富士山の高さ");
  await page.locator("#input").press("Enter");
  await expect.poll(() => posted.length).toBe(1);
  expect(posted[0]).toMatchObject({ request: "富士山の高さ", agent: "research", settings: { max_seconds: 420, max_pages: 6 } });
  await page.reload();
  await expect(page.locator("#headSummary")).toContainText("すばやく");          // このブラウザに覚えている
});

/** 頭の行のエージェントのメニューから選ぶ */
async function chooseAgent(page: import("@playwright/test").Page, id: string): Promise<void> {
  await page.locator("#agentBtn").click();
  await page.locator(`.agentmenu [data-agent="${id}"]`).click();
}

test("頭の行のメニューで V2.0 を選んで送ると V2.0 に届き、履歴の札と「V2.0 で調べ直す」が使える", async ({ page }) => {
  const v2run = { ...DONE_RUN, id: "20261207-090000-bbbb", agent: "research-v2", request: "富士山の高さ" };
  const posted = await mockApi(page, [v2run, DONE_RUN]);
  await page.goto("");
  await expect(page.locator("#agentBtn")).toHaveText("Research-Agent V1.0");
  await page.locator("#agentBtn").click();
  const items = page.locator(".agentmenu [role=menuitemradio]");
  await expect(items.locator(".nm")).toHaveText(["Research-Agent V1.0", "Research-Agent V2.0"]);   // 裏処理のチャットは出さない
  await expect(items.first()).toHaveAttribute("aria-checked", "true");
  await items.nth(1).click();
  await expect(page.locator("#agentBtn")).toHaveText("Research-Agent V2.0");
  await expect(page.locator("#headSummary")).toHaveAttribute("title", /Research-Agent V2\.0/);   // 設定の要約も同じエージェント（名前は title だけ）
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

// ---- V2.0（docs/research_agent_v2_spec.md 8.2）。記録は scripts/ui_fixtures.py がグラフを動かして作ったもの ----
async function openV2(page: import("@playwright/test").Page, name: string) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const run = v2Run(name);
  await mockApi(page, [run]);
  await page.goto(`?run=${run.id}&speed=0`);
  await expect(page.locator("#chat .a .body h4").first()).toBeVisible();        // 再生し終えた
  return errors;
}

test("V2.0 の 1 つの対象の調査: V1.0 と同じ Flow・Tree に行動計画が付き、「問い」に答えが出る", async ({ page }) => {
  const errors = await openV2(page, "single");
  // 開いた依頼のエージェントが、頭の切り替えと調査の頭に出る
  await expect(page.locator("#agentBtn")).toHaveText("Research-Agent V2.0");
  await expect(page.locator("#runMeta")).toHaveAttribute("title", /Research-Agent V2\.0/);   // 調査の頭はモデルと費用。名前は title に
  await expect(page.locator("#crumbs")).toBeHidden();                            // 作業に分かれない依頼に、範囲の切り替えは出さない
  const plan = stage(page).locator("#graph .fnode", { hasText: "行動計画" });
  await expect(plan.locator(".steps2 li")).not.toHaveCount(0);
  await expect(stage(page).locator("#graph .pchip")).not.toHaveCount(0);                // 読んだページのアイコン（V1.0 の部品）
  await expect(stage(page).locator("#graph .fnode", { hasText: "検索" }).first().locator(".icons span")).not.toHaveCount(0);
  await plan.click();
  await expect(stage(page).locator("#dBody .plantable")).toContainText("高さ");
  await stage(page).locator("#dClose").click();
  await page.getByRole("button", { name: "Tree" }).click();
  await expect(stage(page).locator("#canvas .node .ico").first()).toBeVisible();        // 判断ごとの木に、サイトのアイコン
  await page.getByRole("button", { name: "問い", exact: true }).click();
  const height = stage(page).locator("#qtree .fnode.leaf", { hasText: "高さは？" });
  await expect(height.locator(".best")).toContainText("高さは 333 m 根拠 2");
  await height.click();
  await expect(stage(page).locator("#dBody")).toContainText("「高さは333メートル」");
  expect(errors).toEqual([]);
});

test("V2.0 の比べる調査: 全体も V1.0 と同じ図で、観点と判断に対象の名前が付く。1 つの対象だけにも絞れる", async ({ page }) => {
  const errors = await openV2(page, "compare");
  await expect(page.locator("#chat .a .body table")).toContainText("2003年に打ち上げ");
  await expect(stage(page).locator("#graph .covrow .nm")).toHaveText(["はやぶさ・打ち上げ年", "はやぶさ・目的", "はやぶさ2・打ち上げ年", "はやぶさ2・目的"]);
  await expect(stage(page).locator("#graph .covrow.ok .nm")).toHaveText(["はやぶさ・打ち上げ年"]);
  await expect(stage(page).locator("#graph .covrow .sq i")).not.toHaveCount(0);          // 後の作業の観点が届いても、前の四角は残る
  await expect(stage(page).locator("#graph .pchip")).toHaveCount(4);
  await expect(stage(page).locator("#graph .taskrows li")).toHaveCount(2);
  // Tree: 判断の札・網羅表の観点・ページ
  await page.getByRole("button", { name: "Tree" }).click();
  await expect(stage(page).locator("#canvas .round .tag.task").first()).toHaveText("はやぶさ");
  await expect(stage(page).locator("#canvas .aspect")).toHaveCount(4);
  // 出典番号: V1.0 と同じく、木の中のそのページを示す
  await page.locator("#chat .cite").first().click();
  await expect(stage(page).locator("#canvas .node.sel")).toHaveCount(1);
  await expect(stage(page).locator("#dBody")).toContainText("原文に引用が見つかった記述");
  await stage(page).locator("#dClose").click();
  // 対象ごとの行を押すと、その対象だけになる
  await page.getByRole("button", { name: "Flow" }).click();
  await stage(page).locator("#graph .taskrows li").nth(1).click();
  await expect(page.locator("#crumbs .here")).toHaveText("2/2 はやぶさ2を調べる");
  await expect(stage(page).locator("#graph .covrow .nm")).toHaveText(["打ち上げ年", "目的"]);
  await page.keyboard.press("Escape");
  await expect(stage(page).locator("#graph .covrow")).toHaveCount(4);
  // キーボードでも: 行にフォーカスして Enter で選び、Esc で全体へ（全体レビュー P2-4）
  await stage(page).locator("#graph .taskrows li").nth(1).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#crumbs .here")).toHaveText("2/2 はやぶさ2を調べる");
  await expect(stage(page).locator("#graph .covrow")).toHaveCount(2);                    // 図が絞られてから Esc を押す
  await page.keyboard.press("Escape");
  await expect(stage(page).locator("#graph .covrow")).toHaveCount(4);
  await stage(page).locator("#graph .taskrows li").first().focus();
  await page.keyboard.press(" ");
  await expect(page.locator("#crumbs .here")).toHaveText(/^1\/2 /);
  await expect(stage(page).locator("#graph .covrow")).toHaveCount(2);
  await page.keyboard.press("Escape");
  await expect(stage(page).locator("#graph .covrow")).toHaveCount(4);
  await page.getByRole("button", { name: "問い", exact: true }).click();
  await expect(stage(page).locator("#qtree .fnode")).toHaveCount(7);                     // 依頼 + 作業 2 + 観点 4
  expect(errors).toEqual([]);
});

test("V2.0 の列挙: 条件に合わない対象は、行動計画と問いの木に薄く残る", async ({ page }) => {
  const errors = await openV2(page, "enumerate");
  await expect(stage(page).locator("#graph .taskrows li")).toHaveCount(4);
  await expect(stage(page).locator("#graph .taskrows li.out")).toHaveText([/ベータ社/, /ガンマ社/]);
  await page.getByRole("button", { name: "問い", exact: true }).click();
  await expect(stage(page).locator("#qtree .fnode.leaf", { hasText: "該当する対象" }).first()).toContainText("3 件");
  await expect(stage(page).locator("#qtree .fnode.gone").first()).toContainText("設立年（2020年以降）を満たさない");
  expect(errors).toEqual([]);
});

test("V2.0 の段をたどる調査: 前の段で決まった名前が、次の段の問いと観点に入る", async ({ page }) => {
  const errors = await openV2(page, "chain");
  await expect(stage(page).locator("#graph .covrow .nm")).toHaveText(["iPS細胞・発見者", "山中伸弥・所属する研究所"]);
  await page.getByRole("button", { name: "問い", exact: true }).click();
  const second = stage(page).locator("#qtree .fnode.leaf", { hasText: "所属する研究所" });
  await expect(second.locator(".t")).toHaveText("山中伸弥 の 所属する研究所 は？");
  await second.click();
  await expect(stage(page).locator("#dBody")).toContainText("?x = 山中伸弥");
  expect(errors).toEqual([]);
});

test("V2.0 の調査の途中: いま読んでいるサイトと、引いているデータベースがアイコン付きで出る", async ({ page }) => {
  await mockApi(page, [{ ...v2Run("working"), status: "running" }]);
  await page.goto(`?run=${v2Run("working").id}`);
  const now = stage(page).locator("#graph .nowlist li");
  await expect(now).toHaveCount(2);
  await expect(now.first()).toContainText("jaxa.jp");
  await expect(now.first()).toContainText("モデルが読んでいる");
  await expect(now.locator(".ico")).toHaveCount(2);
  await expect(stage(page).locator("#graph .dbchip")).toHaveText([/ジャパンサーチ\s*2 件/, /Crossref（論文）\s*該当なし/]);
  await expect(page.locator("#chat .status .txt")).toContainText("作業 1/2 はやぶさ: ");
  // ライブの依頼でも、プラグインが毎フレーム描いている（動きの止まった図にならない）
  const plugin = page.frames().find((f) => f.url().includes("plugin-frame.html#agent=research-v2"))!;
  await expect.poll(() => plugin.evaluate(() => (window as any).agentUiFrames.drawn)).toBeGreaterThan(10);
});

test("ファイルの添付: V2.0 のときだけ選べて、読み取りの結果が出てから、id を付けて送る", async ({ page }) => {
  const posted = await mockApi(page, []);
  await page.goto("");
  await expect(page.locator("#headSummary")).toHaveAttribute("title", /Research-Agent V1\.0/);
  await expect(page.locator(".clipbtn")).toHaveCount(0);                          // V1.0 は名乗っていない
  await chooseAgent(page, "research-v2");
  const pick = (name: string, size = 10) => page.locator("input[data-attach]").setInputFiles({ name, mimeType: "application/pdf", buffer: (globalThis as any).Buffer.alloc(size, "a") });
  await pick("報告.pdf");
  await expect(page.locator(".attached li")).toContainText("3 ページ · 1 ページは文字を取り出せませんでした");
  await pick("大きい.pdf", 2000);
  await expect(page.locator('.attached li[data-name="大きい.pdf"]')).toContainText("1 ファイルは 1 KB までです");
  await page.locator("#input").fill("この報告を要約して");
  await page.locator("#input").press("Enter");
  await expect(page.locator("#chat")).toContainText("使えないファイルがあります");  // 使えないものが残っていたら送らない
  expect(posted).toEqual([]);
  await page.getByRole("button", { name: "大きい.pdf を外す" }).click();
  // V1.0 に替えると、添付したままでは送れない
  await chooseAgent(page, "research");
  await page.locator("#input").press("Enter");
  await expect(page.locator("#chat")).toContainText("Research-Agent V1.0 はファイルを受け付けません");
  await chooseAgent(page, "research-v2");
  await page.locator("#input").press("Enter");
  await expect.poll(() => posted.length).toBe(1);
  expect(posted[0]).toMatchObject({ request: "この報告を要約して", agent: "research-v2", files: ["f".repeat(32)] });
  await expect(page.locator(".attached")).toHaveCount(0);
});
