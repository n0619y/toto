// 配布するブックマークレット（capture_bookmarklet.txt）を、本物のブラウザ（Chromium）の中で動かすテスト。
// psacard.com への通信はすべてこの中で作り物のページにすり替える。外へは出ない。
// 材料はすべて作り物（実在しない注文番号・cert・カード名）。
// 使い方: node browser_test.js 出力フォルダ
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const OUT = process.argv[2];
const ORIGIN = "https://www.psacard.com";
const LIST = `${ORIGIN}/myaccount/myorders`;
const bookmarklet = fs.readFileSync(path.join(__dirname, "..", "..", "pokeca", "psa", "capture_bookmarklet.txt"), "utf8").trim();
// ブックマークを押したときと同じく、javascript: の URL として実行する
const runBookmark = (page) => page.evaluate((u) => { location.href = u; }, bookmarklet);

const orderNo = (i) => 90000001 + i;
const listPage = (n) => `<!doctype html><html><head><title>My Orders (test)</title>
<script id="__NEXT_DATA__" type="application/json">${JSON.stringify({ props: { pageProps: {
  accessToken: "SECRET-TOKEN-VALUE", user: { email: "owner@example.com", phone: "000-0000", name: "Test User" },
  orders: Array.from({ length: n }, (_, i) => ({ orderNumber: String(orderNo(i)), submissionNumber: String(70000001 + i),
    status: { name: i % 2 ? "Complete" : "Grading" }, serviceLevel: "Value", itemCount: 3, orderDate: "2031-02-0" + (1 + (i % 9)) })) } } })}</script>
<script type="application/json">{broken json</script>
<style>.x{color:red}</style></head><body>
<h1>My Orders</h1><p>Signed in as owner@example.com</p>
<table><thead><tr><th>Order #</th><th>Submission #</th><th>Status</th><th>Service</th><th>Items</th><th>Order Date</th></tr></thead><tbody>
${Array.from({ length: n }, (_, i) => `<tr><td><a href="/myaccount/myorders/${orderNo(i)}">${orderNo(i)}</a></td><td>${70000001 + i}</td>
<td>${i % 2 ? "Complete" : "Grading"}</td><td>Value</td><td>3</td><td>02/0${1 + (i % 9)}/2031</td></tr>`).join("")}
</tbody></table>
<a href="/myaccount/myorders/${orderNo(0)}/checkout">Proceed to Checkout</a>
<a href="/logout?order=${orderNo(0)}">Log out</a>
<a href="https://other.example/orders/${orderNo(0)}">other site</a>
<form id="f" method="post" action="/orders/place"><input type="checkbox" id="terms"><button id="place" type="submit">Place Order</button></form>
<button id="review">Review Order</button>
<script>
window.__touched = [];
for (const id of ["place", "review", "terms", "f"]) for (const ev of ["click", "submit", "change", "input"])
  document.getElementById(id).addEventListener(ev, (e) => { window.__touched.push(id + ":" + ev); e.preventDefault(); });
</script></body></html>`;
const detailPage = (no, i) => `<!doctype html><html><head><title>Order ${no}</title>
<script type="application/json">{"csrfToken":"CSRF-VALUE","order":{"orderNumber":"${no}"}}</script></head><body>
<h1>Order # ${no}</h1><div>Status: ${i % 2 ? "Complete" : "Grading"}</div><div>Contact: owner@example.com</div>
<table><tr><th>Cert #</th><th>Description</th><th>Grade</th></tr>
<tr><td>${99000000 + i * 10 + 1}</td><td>2099 SAMPLE SET #001 TESTMON ALPHA</td><td>GEM MT 10</td></tr>
<tr><td>${99000000 + i * 10 + 2}</td><td>2099 SAMPLE SET #002 TESTMON BETA</td><td>MINT 9</td></tr>
<tr><td>${99000000 + i * 10 + 3}</td><td>2099 SAMPLE SET #003 TESTMON GAMMA</td><td>${i % 2 ? "NM-MT 8" : ""}</td></tr></table>
<div style="display:none">hidden text</div><script>var x = "script text must not be saved";</script></body></html>`;

// failAt: 何件目の詳細で、どの HTTP 状態を返すか
async function scenario(browser, { orders, failAt, failStatus, press }) {
  const ctx = await browser.newContext({ acceptDownloads: true });
  const page = await ctx.newPage();
  const requests = [];
  let detailHits = 0;
  await ctx.route("**/*", async (route) => {
    const req = route.request();
    const u = new URL(req.url());
    requests.push({ method: req.method(), host: u.hostname, path: u.pathname });
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === "/myaccount/myorders") return route.fulfill({ contentType: "text/html", body: listPage(orders) });
    const m = u.pathname.match(/^\/myaccount\/myorders\/(\d+)$/);
    if (m && req.method() === "GET") {
      detailHits++;
      if (failAt && detailHits === failAt) return route.fulfill({ status: failStatus, contentType: "text/html", body: "blocked" });
      return route.fulfill({ contentType: "text/html", body: detailPage(m[1], Number(m[1]) - orderNo(0)) });
    }
    return route.fulfill({ status: 404, contentType: "text/html", body: "not found" });
  });
  // 待ち時間を縮める（頼まれた長さは記録する）。クッキーと保存領域に触れたら記録する
  await page.addInitScript(() => {
    window.__delays = []; window.__storage = [];
    const st = window.setTimeout;
    window.setTimeout = (fn, ms, ...a) => { if (ms >= 1000 && ms < 30000) window.__delays.push(ms); return st(fn, ms >= 1000 ? 5 : ms, ...a); };
    const desc = Object.getOwnPropertyDescriptor(Document.prototype, "cookie");
    Object.defineProperty(Document.prototype, "cookie", { get() { window.__storage.push("cookie:get"); return desc.get.call(this); },
      set(v) { window.__storage.push("cookie:set"); desc.set.call(this, v); } });
    for (const k of ["getItem", "setItem", "removeItem", "key", "clear"]) {
      const orig = Storage.prototype[k];
      Storage.prototype[k] = function (...a) { window.__storage.push("storage:" + k); return orig.apply(this, a); };
    }
  });
  await page.goto(LIST);
  const before = requests.length;
  await runBookmark(page);
  const panel = page.locator("#psa-capture-panel");
  await panel.waitFor();
  const panelText = await panel.innerText();
  const [download] = await Promise.all([
    page.waitForEvent("download", { timeout: 60000 }),
    panel.getByRole("button", { name: press }).click(),
  ]);
  const name = download.suggestedFilename();
  const file = path.join(OUT, `${press === "このページだけ保存" ? "page" : failAt ? "stopped" : "full"}_${name}`);
  await download.saveAs(file);
  await page.waitForFunction(() => /保存しました/.test(document.querySelector("#psa-capture-panel").innerText));
  const state = await page.evaluate(() => ({ delays: window.__delays, storage: window.__storage, touched: window.__touched }));
  const after = requests.slice(before);
  await ctx.close();
  return { doc: JSON.parse(fs.readFileSync(file, "utf8")), raw: fs.readFileSync(file, "utf8"), name, file, after, state, panelText };
}

(async () => {
  const browser = await chromium.launch();
  try {
    // --- 1. 注文 45 件の一覧: 40 件で止まる ---
    let r = await scenario(browser, { orders: 45, press: /詳細も読む/ });
    assert.match(r.name, /^psa_orders_\d{8}_\d{4}\.json$/);
    assert.match(r.panelText, /40 件/);
    assert.equal(r.doc.details.length, 40);
    assert.equal(r.doc.skipped_over_limit, 5);
    assert.equal(r.doc.stopped, null);
    assert.equal(r.after.length, 40, "通信は詳細の 40 件だけ");
    assert.ok(r.after.every((q) => q.method === "GET"), "GET だけ");
    assert.ok(r.after.every((q) => q.host === "www.psacard.com"), "psacard.com だけ");
    assert.ok(r.after.every((q) => /^\/myaccount\/myorders\/\d+$/.test(q.path)), "Checkout やログアウトのリンクは読まない");
    assert.equal(r.state.delays.length, 39);
    assert.ok(r.state.delays.every((ms) => ms >= 2000 && ms <= 3000), "2〜3 秒あける");
    assert.deepEqual(r.state.storage, [], "クッキーと保存領域に触れない");
    assert.deepEqual(r.state.touched, [], "PSA 側のボタン・フォーム・チェックに触れない");
    for (const leaked of ["SECRET-TOKEN-VALUE", "CSRF-VALUE", "owner@example.com", "000-0000", "script text must not be saved"])
      assert.ok(!r.raw.includes(leaked), `保存したファイルに残っている: ${leaked}`);
    assert.equal(r.doc.page.url, LIST);
    assert.equal(r.doc.page.links.length, 45);
    assert.equal(r.doc.page.tables[0].length, 46);
    assert.deepEqual(r.doc.page.tables[0][1].slice(0, 3), ["90000001", "70000001", "Grading"]);
    assert.equal(r.doc.page.json[0].data.props.pageProps.orders[0].orderNumber, "90000001");
    assert.equal(r.doc.page.json[0].data.props.pageProps.accessToken, "[削除]");
    assert.equal(r.doc.page.json_skipped, 1);
    assert.match(r.doc.page.text, /My Orders/);
    const d0 = r.doc.details[0];
    assert.equal(d0.status, 200);
    assert.deepEqual(d0.tables[0][1], ["99000001", "2099 SAMPLE SET #001 TESTMON ALPHA", "GEM MT 10"]);
    assert.match(d0.text, /Order # 90000001/);
    assert.match(d0.text, /99000001\t2099 SAMPLE SET #001 TESTMON ALPHA\tGEM MT 10/);
    assert.equal(d0.json[0].data.csrfToken, "[削除]");
    const full = r.file;

    // --- 2. 3 件目で 429: そこで止まり、読めた分を保存する ---
    r = await scenario(browser, { orders: 10, failAt: 3, failStatus: 429, press: /詳細も読む/ });
    assert.equal(r.after.length, 3);
    assert.equal(r.doc.details.length, 3);
    assert.match(r.doc.stopped, /429/);
    assert.equal(r.doc.details[2].error, "HTTP 429");
    const stopped = r.file;

    // --- 3. このページだけ保存: 通信しない ---
    r = await scenario(browser, { orders: 3, press: "このページだけ保存" });
    assert.equal(r.after.length, 0);
    assert.equal(r.doc.details.length, 0);
    assert.equal(r.doc.page.links.length, 3);
    assert.deepEqual(r.state.touched, []);
    const pageOnly = r.file;

    // --- 4. psacard.com 以外では動かない ---
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    let other = 0;
    await ctx.route("**/*", (route) => { other++; return route.fulfill({ contentType: "text/html", body: "<html><body><a href='/orders/90000001'>x</a></body></html>" }); });
    await page.goto("https://psacard.com.other.example/orders");
    const dialogs = [];
    page.on("dialog", (d) => { dialogs.push(d.message()); d.dismiss(); });
    await runBookmark(page);
    await page.waitForTimeout(500);
    assert.equal(dialogs.length, 1);
    assert.equal(await page.locator("#psa-capture-panel").count(), 0);
    assert.equal(other, 1, "最初のページの読み込みだけ");
    await ctx.close();

    console.log(JSON.stringify({ full, stopped, pageOnly }));
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
