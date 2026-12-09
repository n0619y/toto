// メール本文(HTML)を、差出人・日時・件名の見出し付きで PDF にする。
// 使い方: node mail2pdf.js 本文.html 出力.pdf "差出人" "日時" "件名"
// 外部への通信はすべて止める(画像などは読み込まない)。メールの中身は保存しない・リポジトリに置かない。
const { chromium } = require('playwright');
const fs = require('fs');

const esc = (s) => String(s || '').replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));

(async () => {
  const [src, out, from, date, subject] = process.argv.slice(2);
  if (!src || !out) {
    console.error('使い方: node mail2pdf.js 本文.html 出力.pdf "差出人" "日時" "件名"');
    process.exit(2);
  }
  let body = fs.readFileSync(src, 'utf8');
  if (!/<[a-z][\s\S]*>/i.test(body)) body = `<pre style="white-space:pre-wrap">${esc(body)}</pre>`;
  const head =
    `<div style="font:12px sans-serif;border-bottom:1px solid #888;margin-bottom:12px;padding-bottom:8px">` +
    `<div>差出人: ${esc(from)}</div><div>日時: ${esc(date)}</div><div>件名: ${esc(subject)}</div></div>`;
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ javaScriptEnabled: false });
  const page = await ctx.newPage();
  await page.route('**/*', (r) => r.abort());
  await page.setContent(`<meta charset="utf-8">${head}${body}`, { waitUntil: 'domcontentloaded' });
  await page.pdf({ path: out, format: 'A4', margin: { top: '12mm', bottom: '12mm', left: '10mm', right: '10mm' } });
  await browser.close();
  console.log(out);
})();
