// 画面の通し確認（Playwright）。先に手元サーバーを2つ起動しておく:
//   MOCK=1 PER_IP_DAILY=999 PORT=8788 node server/dev.mjs   （AIの代わりに決まった文を返す）
//   PORT=8789 node server/dev.mjs          （鍵なし = かんたん表示）
// 実行: node test/e2e.mjs [スクリーンショットの出力先]
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium, devices } = createRequire(import.meta.url)("playwright"); // 環境に入っている Playwright を使う
import { CATALOG } from "../public/catalog.js";

const shots = process.argv[2];
const browser = await chromium.launch();
const errors = [];
async function open(port) {
  const ctx = await browser.newContext({ ...devices["iPhone 13"] });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/favicon/.test(m.text())) errors.push(m.text()); });
  await page.goto(`http://localhost:${port}/`);
  await page.waitForSelector("#status:not([hidden])");
  return page;
}
const done = (page) => page.waitForFunction(() => !document.getElementById("rReading").classList.contains("wait"));
const close = (page) => page.click("dialog .close");

// ---- AIあり（モック）----
{
  const page = await open(8788);
  assert.match(await page.textContent("#status"), /使えます/);
  assert.equal(await page.locator(".item").count(), CATALOG.length);
  // 横スクロールが出ない
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  if (shots) await page.screenshot({ path: `${shots}/1-top.png` });

  // 生年月日が無いと知らせる
  await page.click(".item:has-text('12星座占い')");
  await page.click("dialog .btn.primary");
  assert.match(await page.textContent(".action .msg"), /生年月日/);
  await close(page);

  await page.fill("#birth", "1990-07-15"); await page.dispatchEvent("#birth", "change");
  await page.selectOption("#blood", "A");
  await page.fill("#question", "新しい仕事を始めるか迷っている");

  // 占えるものを全部ひととおり動かす（手相以外）
  for (const c of CATALOG.filter((c) => c.kind !== "info" && c.kind !== "photo")) {
    await page.click(`.item:has(.nm:text-is("${c.name}"))`);
    await page.click("dialog .action .btn.primary");
    await page.waitForSelector("#dResult:not([hidden])");
    await done(page);
    assert.ok((await page.textContent("#rTitle")).length > 0, c.id);
    assert.match(await page.textContent("#rReading"), /今日の一歩/, c.id);
    if (shots && c.id === "tarot") await page.screenshot({ path: `${shots}/2-tarot.png` });
    await close(page);
  }
  // 水曜生まれ（1990-07-18）は午前・午後を選ぶ
  await page.fill("#birth", "1990-07-18"); await page.dispatchEvent("#birth", "change");
  await page.click(".item:has-text('マハーボーテ')");
  await page.click("dialog .action .btn.primary");
  assert.match(await page.textContent(".action .msg"), /午前・午後/);
  await page.check("input[value=pm]"); await page.click("dialog .action .btn.primary");
  await page.waitForSelector("#dResult:not([hidden])"); assert.match(await page.textContent("#rTitle"), /牙のない象/);
  await done(page); await close(page);

  // 手相: 写真を選ぶと読み解きが出る
  await page.click(".item:has-text('手相')");
  const png = await page.screenshot(); // 写真の代わりに、画面の画像を使う（縮小とJPEG化の確認）
  await page.setInputFiles("dialog input[type=file]", { name: "hand.png", mimeType: "image/png", buffer: png });
  await page.waitForSelector("#dResult:not([hidden])"); await done(page);
  assert.match(await page.textContent("#rReading"), /今日の一歩/);
  await close(page);

  // 図鑑: 占うボタンは出ず、理由が出る
  await page.click(".item:has-text('イファ')");
  assert.equal(await page.locator("dialog .action .btn").count(), 0);
  assert.match(await page.textContent("#dWhy"), /信仰/);
  if (shots) await page.screenshot({ path: `${shots}/3-zukan.png` });
  await close(page);

  // 見比べ
  await page.click("#compare");
  await done(page);
  assert.match(await page.textContent("#rTitle"), /5つの占い/);
  assert.match(await page.textContent("#rReading"), /今日の一歩/);
  if (shots) await page.screenshot({ path: `${shots}/4-compare.png` });
  await close(page);

  // 地域の絞り込み・占えるものだけ
  await page.click(".chip:text-is('アフリカ')");
  assert.equal(await page.locator(".item").count(), CATALOG.filter((c) => c.region === "アフリカ").length);
  await page.click(".chip:text-is('すべて')"); await page.check("#onlyPlay");
  assert.equal(await page.locator(".item").count(), CATALOG.filter((c) => c.kind !== "info").length);

  // 生年月日は端末に残る
  await page.reload(); assert.equal(await page.inputValue("#birth"), "1990-07-18");
  await page.context().close();
}
// ---- AIなし（かんたん表示）----
{
  const page = await open(8789);
  assert.match(await page.textContent("#status"), /かんたん表示/);
  await page.click(".item:has-text('タロット')"); await page.click("dialog .action .btn.primary");
  await page.waitForSelector("#dResult:not([hidden])");
  assert.match(await page.textContent("#rReadHead"), /かんたん表示/);
  assert.equal(await page.locator("#rKeys li").count(), 3);
  if (shots) await page.screenshot({ path: `${shots}/5-noai.png` });
  await close(page);
  await page.click(".item:has-text('手相')");
  assert.ok(await page.locator("dialog .action .btn").isDisabled());
  await close(page);
  await page.click(".item:has-text('おみくじ')"); await page.click("dialog .action .btn.primary"); await close(page);
  assert.ok(await page.locator("#compare").isHidden());
  await page.context().close();
}
await browser.close();
assert.deepEqual(errors, []);
console.log("e2e: OK");
