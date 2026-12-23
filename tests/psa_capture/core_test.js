// capture.js の、画面を使わない部分のテスト。Node だけで動く（追加の道具は要らない）。
// 材料はすべて作り物（実在しない注文番号・cert・カード名）。
const assert = require("node:assert/strict");
const path = require("node:path");
const core = require(path.join(__dirname, "..", "..", "pokeca", "psa", "capture.js"));

const ORIGIN = "https://www.psacard.com";
const links = (n) => Array.from({ length: n }, (_, i) => ({ href: `${ORIGIN}/myaccount/myorders/${90000001 + i}`, text: `Order ${i}` }));
const okRes = (body = "<html><body><p>ok</p></body></html>") => ({ status: 200, ok: true, type: "basic", text: async () => body });
const run = async (n, respond, extra = {}) => {
  const calls = [], sleeps = [];
  const result = await core.crawl({
    links: links(n),
    fetchFn: async (url, opt) => { calls.push({ url, opt }); return respond(calls.length, url); },
    parseFn: (html) => ({ title: "t", text: html, tables: [], json: [] }),
    sleep: async (ms) => { sleeps.push(ms); },
    ...extra,
  });
  return { calls, sleeps, result };
};

(async () => {
  // --- トークンらしい項目の値を落とす ---
  const red = core.redact({
    props: { accessToken: "abc", user: { Email: "a@example.com", phoneNumber: "000", shippingAddress: { line1: "x" }, name: "n" },
      sessionId: "s", Authorization: "Bearer zzzzzzzzzzzzzzzz", password: "p", clientSecret: "c", cookies: ["a"],
      orders: [{ orderNumber: "90000001", note: "contact me at someone@example.com", blob: "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc" }] },
  });
  const flat = JSON.stringify(red);
  for (const leaked of ["abc\"", "a@example.com", "\"000\"", "line1", "Bearer", "\"p\"", "\"c\"", "someone@example.com", "eyJhbGci"])
    assert.ok(!flat.includes(leaked), `値が残っている: ${leaked}`);
  assert.equal(red.props.orders[0].orderNumber, "90000001");
  assert.equal(red.props.user.name, "n");
  assert.equal(red.props.accessToken, "[削除]");

  // --- URL の問い合わせ部分 ---
  assert.equal(core.cleanUrl(`${ORIGIN}/orders/90000001?token=abc&page=2#x`), `${ORIGIN}/orders/90000001?token=%5B%E5%89%8A%E9%99%A4%5D&page=2`);

  // --- リンクの選び方 ---
  const picked = core.pickLinks([
    { href: "/myaccount/myorders/90000001", text: " Order  1 " },
    { href: "/myaccount/myorders/90000001#items", text: "dup" },
    { href: `${ORIGIN}/myaccount/myorders/90000002?tab=items`, text: "2" },
    { href: "https://evil.example/myaccount/myorders/90000003", text: "他のサイト" },
    { href: "https://psacard.com.evil.example/orders/90000004", text: "似た名前の他のサイト" },
    { href: "/myaccount/myorders/90000005/checkout", text: "Checkout" },
    { href: "/myaccount/myorders/90000006/cancel", text: "Cancel" },
    { href: "/logout?order=90000007", text: "Log out" },
    { href: "/myaccount/myorders/90000008/payment", text: "Pay" },
    { href: "/myaccount/myorders", text: "番号なし" },
    { href: "/cert/99990001", text: "cert" },
    { href: "javascript:void(0)", text: "js" },
    { href: "mailto:a@example.com", text: "mail" },
  ], ORIGIN, `${ORIGIN}/myaccount/myorders`);
  assert.deepEqual(picked.map((l) => l.href), [`${ORIGIN}/myaccount/myorders/90000001`, `${ORIGIN}/myaccount/myorders/90000002?tab=items`]);
  assert.equal(picked[0].text, "Order 1");
  // 「order」を含むリンクが 1 つも無いときは、数字のあるリンクを使う
  assert.deepEqual(core.pickLinks([{ href: "/cert/99990001", text: "" }], ORIGIN, ORIGIN + "/x").map((l) => l.href), [`${ORIGIN}/cert/99990001`]);

  // --- 40 件で止まる。GET だけ。2〜3 秒あける ---
  let r = await run(45, () => okRes());
  assert.equal(core.MAX_DETAILS, 40);
  assert.equal(r.calls.length, 40);
  assert.equal(r.result.details.length, 40);
  assert.equal(r.result.skipped_over_limit, 5);
  assert.equal(r.result.stopped, null);
  for (const c of r.calls) {
    assert.equal(c.opt.method, "GET");
    assert.equal(c.opt.credentials, "same-origin");
    assert.equal(c.opt.redirect, "manual");
    assert.equal(c.opt.body, undefined);
    assert.ok(c.url.startsWith(ORIGIN + "/"));
  }
  assert.equal(r.sleeps.length, 39);
  assert.ok(r.sleeps.every((ms) => ms >= 2000 && ms <= 3000), "間隔は 2〜3 秒");

  // --- 401 / 403 / 429 / 5xx で止まる ---
  for (const status of [401, 403, 429, 500, 503]) {
    r = await run(10, (n) => (n === 3 ? { status, ok: false, type: "basic", text: async () => "" } : okRes()));
    assert.equal(r.calls.length, 3, `HTTP ${status} のあとは読まない`);
    assert.equal(r.result.details.length, 3);
    assert.match(r.result.stopped, new RegExp(String(status)));
    assert.equal(r.result.details[2].error, `HTTP ${status}`);
  }
  // 404 は 1 件だけの問題なので、記録して続ける
  r = await run(5, (n) => (n === 2 ? { status: 404, ok: false, type: "basic", text: async () => "" } : okRes()));
  assert.equal(r.calls.length, 5);
  assert.equal(r.result.details[1].error, "HTTP 404");
  assert.equal(r.result.stopped, null);
  // 通信の失敗で止まる
  r = await run(5, (n) => { if (n === 2) throw new Error("net down"); return okRes(); });
  assert.equal(r.calls.length, 2);
  assert.match(r.result.stopped, /通信/);
  // 転送（ログイン切れなど）が 2 回続いたら止まる。転送先は読まない
  r = await run(6, () => ({ status: 0, ok: false, type: "opaqueredirect", text: async () => "" }));
  assert.equal(r.calls.length, 2);
  assert.match(r.result.stopped, /転送/);
  // 途中でやめる
  let n = 0;
  r = await run(10, () => okRes(), { shouldStop: () => ++n > 5 });
  assert.ok(r.calls.length < 10 && r.calls.length >= 1);
  assert.equal(r.result.stopped, "途中でやめた");

  // --- ファイル名 ---
  assert.equal(core.fileName(new Date(2031, 0, 5, 7, 9)), "psa_orders_20310105_0709.json");

  // --- 書き込みや保存領域に触れる書き方が、もとの文に無いこと ---
  const src = require("node:fs").readFileSync(path.join(__dirname, "..", "..", "pokeca", "psa", "capture.js"), "utf8")
    .split("\n").filter((l) => !l.trim().startsWith("//")).join("\n");
  for (const bad of [/localStorage/, /sessionStorage/, /document\.cookie/, /indexedDB/, /XMLHttpRequest/, /sendBeacon/, /WebSocket/,
    /method:\s*"(POST|PUT|PATCH|DELETE)"/i, /\.submit\(/, /requestSubmit/, /https?:\/\/(?!\S*psacard)/])
    assert.ok(!bad.test(src), `使ってはいけない書き方: ${bad}`);
  assert.equal((src.match(/\.click\(\)/g) || []).length, 1, "click() は、保存用に自分で作ったリンクの 1 か所だけ");
  assert.equal((src.match(/fetch\(/g) || []).length, 1, "fetch は 1 か所だけ");

  console.log("core ok");
})().catch((e) => { console.error(e); process.exit(1); });
