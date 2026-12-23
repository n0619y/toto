// PSA の会員サイトの「注文一覧」を、いま開いているブラウザの中で読み取り、1 つの JSON ファイルに保存するブックマークレット本体。
//
// 始める場所: psacard.com にログインして、注文一覧（または注文の詳細）を開いた画面。
// やること: 画面の文字・表・埋め込みの JSON・注文の詳細へのリンクを集める。
//           「詳細も読む」を選ぶと、同じサイトの詳細ページを GET だけで 1 件ずつ（2〜3 秒あけて、最大 40 件）読む。
//           結果を psa_orders_YYYYMMDD_HHMM.json としてダウンロードさせる。
// やらないこと: POST などの書き込み、PSA の画面のボタンを押すこと、フォームの送信、
//           Checkout / Review Order / Place Order / 支払い / 規約のチェックに関わる操作、
//           psacard.com 以外への通信、クッキー・localStorage・sessionStorage の読み出し。
//           埋め込みの JSON のうち、名前に token / auth / session / password / secret / cookie / email / phone / address を
//           含む項目は、値を落として保存する。本文のメールアドレスも伏せる。
//
// PSA の画面の作りはこちらから見えないので、特定のクラス名には頼らず、汎用に集めている。
(function () {
  var MAX_DETAILS = 40;
  var WAIT_MIN_MS = 2000;
  var WAIT_EXTRA_MS = 1000;
  var REDACTED = "[削除]";
  var SENSITIVE_KEY = /token|auth|session|password|passwd|secret|cookie|email|e-mail|phone|address|credential|jwt|csrf|apikey|api_key/i;
  var EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
  // GET でも副作用がありうる行き先は読まない
  var UNSAFE_PATH = /checkout|payment|pay\b|billing|cancel|delete|remove|logout|log-out|signout|sign-out|review-order|place-order|confirm|submit|download|export|\.pdf|\.zip|\.csv/i;
  var ORDERISH = /order|submission/i;
  var STOP_STATUS = function (s) { return s === 401 || s === 403 || s === 429 || s >= 500; };

  var scrubText = function (s) { return String(s == null ? "" : s).replace(EMAIL, "[メール]"); };

  // 埋め込み JSON から、トークンらしい項目の値を落とす
  var redact = function (v, depth) {
    depth = depth || 0;
    if (depth > 60) return REDACTED;
    if (Array.isArray(v)) return v.map(function (x) { return redact(x, depth + 1); });
    if (v && typeof v === "object") {
      var out = {};
      Object.keys(v).forEach(function (k) {
        out[k] = SENSITIVE_KEY.test(k) ? REDACTED : redact(v[k], depth + 1);
      });
      return out;
    }
    if (typeof v === "string") {
      // JWT や長い不透明な文字列は、項目名にかかわらず落とす
      if (/^eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\./.test(v)) return REDACTED;
      if (/^(Bearer|Basic)\s+\S{12,}/i.test(v)) return REDACTED;
      return scrubText(v);
    }
    return v;
  };

  // URL の問い合わせ部分のうち、トークンらしい名前の値を落とす
  var cleanUrl = function (href) {
    try {
      var u = new URL(href);
      var names = [];
      u.searchParams.forEach(function (_, k) { names.push(k); });
      names.forEach(function (k) { if (SENSITIVE_KEY.test(k) || /code|key|sig/i.test(k)) u.searchParams.set(k, REDACTED); });
      u.hash = "";
      return scrubText(u.toString());
    } catch (e) { return ""; }
  };

  // 注文の詳細へのリンクを選ぶ: 同じオリジン、数字 5 桁以上を含む、危ない行き先でない
  var pickLinks = function (anchors, origin, currentUrl) {
    var here = String(currentUrl || "").split("#")[0];
    var seen = {};
    var all = [];
    anchors.forEach(function (a) {
      var u;
      try { u = new URL(a.href, here || origin); } catch (e) { return; }
      if (u.protocol !== "https:" && u.protocol !== "http:") return;
      if (u.origin !== origin) return;
      u.hash = "";
      var href = u.toString();
      var target = u.pathname + u.search;
      if (href === here || seen[href]) return;
      if (!/\d{5,}/.test(target)) return;
      if (UNSAFE_PATH.test(target)) return;
      seen[href] = true;
      all.push({ href: href, text: scrubText(String(a.text || "").replace(/\s+/g, " ").trim()).slice(0, 200) });
    });
    var orderish = all.filter(function (l) { return ORDERISH.test(l.href); });
    return orderish.length ? orderish : all;
  };

  var BLOCK = /^(ADDRESS|ARTICLE|ASIDE|BLOCKQUOTE|DD|DIV|DL|DT|FIELDSET|FIGURE|FOOTER|FORM|H[1-6]|HEADER|HR|LI|MAIN|NAV|OL|P|PRE|SECTION|TABLE|TR|UL|BR|TBODY|THEAD)$/;
  var SKIP = /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|SVG|HEAD)$/i;

  // 表示されていない文書（DOMParser の結果）でも使える、innerText の代わり
  var textOf = function (root) {
    var parts = [];
    var walk = function (n) {
      if (n.nodeType === 3) { parts.push(n.nodeValue.replace(/\s+/g, " ")); return; }
      if (n.nodeType !== 1 || SKIP.test(n.tagName)) return;
      var tag = n.tagName.toUpperCase();
      var block = BLOCK.test(tag);
      if (block) parts.push("\n");
      for (var c = n.firstChild; c; c = c.nextSibling) walk(c);
      if (tag === "TD" || tag === "TH") parts.push("\t");
      if (block) parts.push("\n");
    };
    if (root) walk(root);
    return parts.join("").replace(/[ \t]*\n[ \t\n]*/g, "\n").replace(/ {2,}/g, " ").trim();
  };

  var cellText = function (el) { return scrubText(textOf(el).replace(/\s+/g, " ").trim()); };

  var tablesOf = function (doc) {
    var out = [];
    var CELLS = "th, td, [role=cell], [role=gridcell], [role=columnheader], [role=rowheader]";
    Array.prototype.forEach.call(doc.querySelectorAll("table, [role=table], [role=grid]"), function (t) {
      if (t.tagName.toUpperCase() !== "TABLE" && t.querySelector("table")) return;
      var rows = [];
      Array.prototype.forEach.call(t.querySelectorAll("tr, [role=row]"), function (r) {
        var owner = r.closest("table, [role=table], [role=grid]");
        if (owner !== t) return;
        var cells = [];
        Array.prototype.forEach.call(r.querySelectorAll(CELLS), function (c) {
          if (c.closest("tr, [role=row]") === r) cells.push(cellText(c));
        });
        if (cells.length) rows.push(cells);
      });
      if (rows.length) out.push(rows);
    });
    return out;
  };

  var jsonOf = function (doc) {
    var out = [];
    var skipped = 0;
    Array.prototype.forEach.call(
      doc.querySelectorAll('script#__NEXT_DATA__, script[type="application/json"], script[type="application/ld+json"]'),
      function (s) {
        try {
          out.push({ id: s.id || "", type: s.type || "", data: redact(JSON.parse(s.textContent)) });
        } catch (e) { skipped++; }
      });
    return { items: out, skipped: skipped };
  };

  var anchorsOf = function (doc) {
    return Array.prototype.map.call(doc.querySelectorAll("a[href]"), function (a) {
      return { href: a.getAttribute("href"), text: a.textContent };
    });
  };

  // 1 つの文書を、保存する項目に分解する。live=true なら画面の innerText を使う
  var parseDoc = function (doc, url, live) {
    var j = jsonOf(doc);
    var body = doc.body;
    return {
      url: cleanUrl(url),
      title: scrubText(doc.title || ""),
      text: scrubText(live && body && typeof body.innerText === "string" ? body.innerText : textOf(body)),
      tables: tablesOf(doc),
      json: j.items,
      json_skipped: j.skipped,
    };
  };

  var pad = function (n) { return (n < 10 ? "0" : "") + n; };
  var fileName = function (d) {
    return "psa_orders_" + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + "_" + pad(d.getHours()) + pad(d.getMinutes()) + ".json";
  };

  // 詳細ページを 1 件ずつ読む。GET だけ。止める条件に当たったら、そこまでの分を返す
  var crawl = async function (opt) {
    var links = opt.links.slice(0, MAX_DETAILS);
    var details = [];
    var stopped = null;
    var redirects = 0;
    for (var i = 0; i < links.length; i++) {
      if (opt.shouldStop && opt.shouldStop()) { stopped = "途中でやめた"; break; }
      if (i > 0) await opt.sleep(WAIT_MIN_MS + Math.floor(Math.random() * WAIT_EXTRA_MS));
      if (opt.shouldStop && opt.shouldStop()) { stopped = "途中でやめた"; break; }
      var href = links[i].href;
      var item = { url: cleanUrl(href), link_text: links[i].text, status: null };
      if (opt.onProgress) opt.onProgress(i + 1, links.length);
      try {
        var res = await opt.fetchFn(href, { method: "GET", credentials: "same-origin", redirect: "manual", cache: "no-store" });
        item.status = res.status;
        if (res.type === "opaqueredirect" || (res.status >= 300 && res.status < 400)) {
          item.error = "別のページへ転送された（読んでいない）";
          details.push(item);
          if (++redirects >= 2) { stopped = "転送が続いた（ログインが切れた可能性）"; break; }
          continue;
        }
        redirects = 0;
        if (STOP_STATUS(res.status)) {
          item.error = "HTTP " + res.status;
          details.push(item);
          stopped = "HTTP " + res.status + " が返ったので止めた";
          break;
        }
        if (!res.ok) { item.error = "HTTP " + res.status; details.push(item); continue; }
        var parsed = opt.parseFn(await res.text(), href);
        Object.keys(parsed).forEach(function (k) { if (k !== "url") item[k] = parsed[k]; });
        details.push(item);
      } catch (e) {
        item.error = "通信の失敗: " + scrubText(e && e.message ? e.message : e);
        details.push(item);
        stopped = "通信に失敗したので止めた";
        break;
      }
    }
    return { details: details, stopped: stopped, skipped_over_limit: Math.max(0, opt.links.length - MAX_DETAILS) };
  };

  var core = {
    MAX_DETAILS: MAX_DETAILS, redact: redact, cleanUrl: cleanUrl, pickLinks: pickLinks, textOf: textOf,
    tablesOf: tablesOf, jsonOf: jsonOf, parseDoc: parseDoc, fileName: fileName, crawl: crawl, scrubText: scrubText,
  };
  if (typeof window === "undefined" && typeof module !== "undefined" && module.exports) { module.exports = core; return; }

  // ---- ここから下は、ブラウザの画面の上でだけ動く ----
  if (!/(^|\.)psacard\.com$/i.test(location.hostname)) {
    alert("PSA（psacard.com）にログインして、注文一覧を開いた画面で実行してください。");
    return;
  }
  var PANEL_ID = "psa-capture-panel";
  var old = document.getElementById(PANEL_ID);
  if (old) old.remove();

  var page = parseDoc(document, location.href, true);
  var links = pickLinks(anchorsOf(document), location.origin, location.href);
  page.links = links;
  var target = Math.min(links.length, MAX_DETAILS);
  var stopFlag = false;
  var running = false;

  var el = function (tag, text, css) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    if (css) e.style.cssText = css;
    return e;
  };
  var BTN = "display:block;width:100%;margin:6px 0 0;padding:9px 10px;border:0;border-radius:6px;font:700 13px system-ui,sans-serif;cursor:pointer;";
  var panel = el("div", "", "position:fixed;z-index:2147483647;right:12px;bottom:12px;width:300px;max-width:calc(100vw - 24px);box-sizing:border-box;padding:12px;" +
    "background:#16202b;color:#fff;border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.35);font:13px/1.6 system-ui,sans-serif;text-align:left;");
  panel.id = PANEL_ID;
  panel.setAttribute("data-psa-capture", "1");
  var head = el("div", "PSA 注文の取り込み", "font-weight:700;font-size:14px;");
  var info = el("div", "表 " + page.tables.length + " 個、埋め込みデータ " + page.json.length + " 個、注文の詳細へのリンク " + links.length + " 件を見つけました。", "margin-top:4px;");
  var status = el("div", "", "margin-top:6px;min-height:1.6em;color:#9fe0c0;");
  status.setAttribute("role", "status");
  var bPage = el("button", "このページだけ保存", BTN + "background:#fff;color:#16202b;");
  var bAll = el("button", "一覧の注文の詳細も読む（" + target + " 件）", BTN + "background:#4fd19c;color:#0b1a12;");
  var bStop = el("button", "途中でやめる（読めた分を保存）", BTN + "background:#ffb4b4;color:#3a0a0a;display:none;");
  var bClose = el("button", "閉じる", BTN + "background:transparent;color:#c9d3de;font-weight:400;");
  [bPage, bAll, bStop, bClose].forEach(function (b) { b.type = "button"; });
  var note = el("div", "読むだけです。注文・支払い・規約のボタンには触れません。外へは送らず、ファイルに保存します。", "margin-top:8px;font-size:11px;color:#c9d3de;");
  [head, info, status, bPage, bAll, bStop, bClose, note].forEach(function (c) { panel.appendChild(c); });
  if (!links.length) { bAll.disabled = true; bAll.style.opacity = ".45"; bAll.style.cursor = "default"; }
  else if (links.length > MAX_DETAILS) info.textContent += " 一度に読むのは " + MAX_DETAILS + " 件までです。";
  document.body.appendChild(panel);

  var save = function (result) {
    var now = new Date();
    var doc = {
      tool: "psa-capture", version: 1, captured_at: now.toISOString(), limit: MAX_DETAILS,
      page: page, details: result ? result.details : [], stopped: result ? result.stopped : null,
      skipped_over_limit: result ? result.skipped_over_limit : 0,
    };
    var blob = new Blob([JSON.stringify(doc, null, 1)], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = fileName(now);
    a.style.display = "none";
    panel.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 30000);
    return a.download;
  };

  bClose.addEventListener("click", function () { stopFlag = true; if (!running) panel.remove(); else status.textContent = "止めています…"; });
  bStop.addEventListener("click", function () { stopFlag = true; status.textContent = "止めています…"; });
  bPage.addEventListener("click", function () {
    if (running) return;
    status.textContent = "保存しました: " + save(null);
  });
  bAll.addEventListener("click", async function () {
    if (running || !links.length) return;
    running = true; stopFlag = false;
    bPage.style.display = "none"; bAll.style.display = "none"; bStop.style.display = "block";
    var parser = new DOMParser();
    var result = await crawl({
      links: links,
      fetchFn: function (u, o) { return fetch(u, o); },
      parseFn: function (html, u) { return parseDoc(parser.parseFromString(html, "text/html"), u, false); },
      sleep: function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); },
      shouldStop: function () { return stopFlag; },
      onProgress: function (i, n) { status.textContent = "読み取り中 " + i + " / " + n + " 件"; },
    });
    running = false;
    bStop.style.display = "none"; bPage.style.display = "block";
    var okCount = result.details.filter(function (d) { return !d.error; }).length;
    var name = save(result);
    status.textContent = "保存しました: " + name + "（詳細 " + okCount + " 件" + (result.stopped ? "。" + result.stopped : "") + "）";
  });
})();
