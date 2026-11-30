// 計算エンジンの検算。既知の日付・既知の卦で確かめる。 実行: node test/engines.test.mjs
import assert from "node:assert/strict";
import * as E from "../public/engines.js";

const r = (id, input) => E.resolve(id, input);
const fact = (res, label) => res.facts.find(([l]) => l === label)?.[1];

// 曜日・通日
assert.equal(E.jdn({ y: 2000, m: 1, d: 1 }), 2451545);
assert.equal(E.weekday({ y: 2000, m: 1, d: 1 }), 6); // 土曜
assert.equal(E.weekday({ y: 1945, m: 8, d: 17 }), 5); // 金曜

// 星座の境目
assert.equal(r("seiza", { birth: "1990-03-20" }).title, "魚座");
assert.equal(r("seiza", { birth: "1990-03-21" }).title, "牡羊座");
assert.equal(r("seiza", { birth: "1990-12-22" }).title, "山羊座");
assert.equal(r("seiza", { birth: "1990-01-19" }).title, "山羊座");
assert.equal(r("seiza", { birth: "1990-01-20" }).title, "水瓶座");

// 干支: 2000=庚辰, 1984=甲子, 2024=甲辰
assert.match(r("eto", { birth: "2000-06-01" }).title, /^庚辰/);
assert.match(r("eto", { birth: "1984-06-01" }).title, /^甲子/);
assert.match(r("eto", { birth: "2024-06-01" }).title, /^甲辰/);

// 九星: 2000=九紫, 1990=一白, 2024=三碧。立春前は前年
assert.equal(r("kyusei", { birth: "2000-05-05" }).title, "九紫火星");
assert.equal(r("kyusei", { birth: "1990-05-05" }).title, "一白水星");
assert.equal(r("kyusei", { birth: "2024-05-05" }).title, "三碧木星");
assert.equal(r("kyusei", { birth: "1991-02-03" }).title, "一白水星");
assert.equal(r("kyusei", { birth: "1991-02-04" }).title, "九紫火星");

// 日柱: 2000-01-01 は 戊午
assert.equal(r("nikkan", { birth: "2000-01-01" }).title, "日柱 戊午");
// 60日後は同じ干支
assert.equal(r("nikkan", { birth: "2000-03-01" }).title, "日柱 戊午");

// 数秘: 1990-07-15 → 1+9+9+0=19→10→1, 7, 1+5=6 → 14 → 5
assert.equal(r("numerology", { birth: "1990-07-15" }).title, "ライフパス 5");
// マスターナンバー: 2000-09-09 → 2 + 9 + 9 = 20 → 2 / 1992-11-29: 21→3, 11, 11 → 25 → 7
assert.equal(r("numerology", { birth: "2000-09-09" }).title, "ライフパス 2");

// マヤ暦: 2012-12-21 は 4 アハウ、翌日は 5 イミシュ
assert.equal(r("maya", { birth: "2012-12-21" }).title, "4・アハウ");
assert.equal(r("maya", { birth: "2012-12-22" }).title, "5・イミシュ");

// 樹木暦
assert.equal(r("tree", { birth: "1990-01-10" }).title, "カバノキ");
assert.equal(r("tree", { birth: "1990-12-24" }).title, "カバノキ");
assert.equal(r("tree", { birth: "1990-12-23" }).title, "名前のない日");
assert.equal(r("tree", { birth: "1990-12-22" }).title, "ニワトコ");
assert.equal(r("tree", { birth: "1990-06-10" }).title, "オーク");
assert.equal(r("tree", { birth: "1990-06-09" }).title, "サンザシ");

// ウェトン: 1945-08-17 は ジュマット・レギ（インドネシア独立宣言の日）
assert.equal(r("weton", { birth: "1945-08-17" }).title, "ジュマット（金）・レギ");
// 別の既知の日付でも一致する: ジャワ暦の起点 1633-07-08=金・レギ、1901-06-06=木・ポン、1921-06-08=水・クリウォン
assert.equal(r("weton", { birth: "1901-06-06" }).title, "カミス（木）・ポン");
assert.equal(r("weton", { birth: "1921-06-08" }).title, "ルブ（水）・クリウォン");
assert.equal(Math.abs((E.jdn({ y: 1633, m: 7, d: 8 }) - E.jdn({ y: 1945, m: 8, d: 17 })) % 5), 0);

// マハーボーテ: 水曜は午前・午後が要る（2000-01-05 は水曜）
assert.throws(() => r("mahabote", { birth: "2000-01-05" }));
assert.match(r("mahabote", { birth: "2000-01-05", wedHalf: "pm" }).title, /牙のない象/);
assert.match(r("mahabote", { birth: "2000-01-01" }).title, /ナーガ/);
assert.match(r("thai", { birth: "2000-01-01" }).title, /紫/);

// 易: 全陽=乾為天、全陰=坤為地、下乾上坤=地天泰、下離上坎=水火既済
const hex = (lines) => fact(r("iching", { draw: { lines } }), "本卦");
assert.match(hex([7, 7, 7, 7, 7, 7]), /第1卦 乾為天/);
assert.match(hex([8, 8, 8, 8, 8, 8]), /第2卦 坤為地/);
assert.match(hex([7, 7, 7, 8, 8, 8]), /第11卦 地天泰/);
assert.match(hex([7, 8, 7, 8, 7, 8]), /第63卦 水火既済/);
assert.match(hex([8, 7, 8, 7, 8, 7]), /第64卦 火水未済/);
assert.match(hex([7, 8, 8, 8, 7, 8]), /第3卦 水雷屯/);
// 老陽6つ → 乾為天から坤為地へ
assert.match(fact(r("iching", { draw: { lines: [9, 9, 9, 9, 9, 9] } }), "之卦（これから）"), /坤為地/);
// 64卦の表に重複・欠けがない
{
  const seen = new Set();
  for (let n = 0; n < 64; n++) { const bits = [...n.toString(2).padStart(6, "0")].map((c) => (c === "1" ? 7 : 8)); seen.add(hex(bits)); }
  assert.equal(seen.size, 64);
  assert.equal(E.HEX.length, 64);
}
assert.equal(Object.keys(E.GEOMANCY).length, 16);
assert.equal(E.TAROT.length, 22); assert.equal(E.LENORMAND.length, 36); assert.equal(E.RUNES.length, 24);
assert.equal(E.OMIKUJI.reduce((s, x) => s + x[1], 0), 100);

// 引く → 組み立てる が、どの占いでも通る（乱数を変えて各300回）
let seed = 12345; const rng = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
for (const id of E.DRAW_IDS) for (let k = 0; k < 300; k++) { const res = r(id, { draw: E.cast(id, rng) }); assert.ok(res.title && res.facts.length && res.keywords.length, id); }
for (const id of E.BIRTH_IDS) for (let k = 0; k < 300; k++) {
  const d = new Date(Date.UTC(1930, 0, 1) + Math.floor(rng() * 36000) * 86400000).toISOString().slice(0, 10);
  const res = r(id, { birth: d, wedHalf: "am" }); assert.ok(res.title && res.facts.length && res.keywords.length, id + d);
}

// 不正な入力は断る
assert.throws(() => r("tarot", { draw: { cards: [{ i: 1, rev: false }, { i: 1, rev: false }, { i: 2, rev: true }] } }));
assert.throws(() => r("tarot", { draw: { cards: [{ i: 99, rev: false }] } }));
assert.throws(() => r("seiza", { birth: "2000-02-30" }));
assert.throws(() => r("blood", { blood: "__proto__" }));
assert.throws(() => r("poe", { draw: { throws: [2, 0] } }));
assert.throws(() => r("nazo", {}));
console.log("engines: OK");
