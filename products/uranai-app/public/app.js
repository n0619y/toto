// 画面の動き。計算は engines.js、図鑑の文は catalog.js。
// AI が使えるか（/api/health）を最初に確かめ、使えないときは「かんたん表示」（キーワードだけ）で動く。
import { CATALOG, REGIONS, byId } from "./catalog.js";
import { cast, resolve, weekday, parseDate } from "./engines.js";

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const store = { get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* 保存できない環境でも動かす */ } } };

const state = { region: "すべて", ai: false, results: [], current: null, abort: null };
const playable = (c) => c.kind !== "info";

// ---------- 起動 ----------
$("birth").value = store.get("uranai.birth");
$("blood").value = store.get("uranai.blood");
$("birth").addEventListener("change", (e) => store.set("uranai.birth", e.target.value));
$("blood").addEventListener("change", (e) => store.set("uranai.blood", e.target.value));
$("onlyPlay").addEventListener("change", renderGrid);
$("again").addEventListener("click", () => openItem(state.current));
$("compare").addEventListener("click", compare);
$("dlg").addEventListener("close", () => state.abort?.abort());

["すべて", ...REGIONS].forEach((r) => {
  $("chips").append(el("button", { type: "button", className: "chip", textContent: r, role: "tab", ariaSelected: String(r === state.region), onclick: (e) => { state.region = r; for (const b of $("chips").children) b.ariaSelected = String(b === e.currentTarget); renderGrid(); } }));
});
renderGrid();

fetch("api/health").then((r) => (r.ok ? r.json() : { ai: false })).catch(() => ({ ai: false })).then((h) => {
  state.ai = !!h.ai;
  $("aiLabel").textContent = state.ai ? "AIが読み解きます" : "意味を確かめる";
  $("status").textContent = state.ai ? "AIの読み解き: 使えます" : "かんたん表示（AIの読み解きは未設定）";
  $("status").hidden = false;
  renderHistory();
});

// ---------- 一覧 ----------
function renderGrid() {
  const only = $("onlyPlay").checked;
  const list = CATALOG.filter((c) => (state.region === "すべて" || c.region === state.region) && (!only || playable(c)));
  $("count").textContent = `${list.length}件（占える ${list.filter(playable).length}・図鑑 ${list.filter((c) => !playable(c)).length}）`;
  $("grid").replaceChildren(...list.map((c) =>
    el("button", { type: "button", className: `item ${playable(c) ? "" : "info"}`, onclick: () => openItem(c.id) },
      el("span", { className: "ico", textContent: c.icon, ariaHidden: "true" }),
      el("span", { className: "nm", textContent: c.name }),
      el("span", { className: "pl", textContent: c.place }),
      el("span", { className: "tag", textContent: playable(c) ? "占える" : "図鑑" }))));
}

// ---------- 詳細 ----------
function openItem(id) {
  state.abort?.abort();
  const c = byId[id];
  state.current = id;
  $("dIcon").textContent = c.icon; $("dName").textContent = c.name; $("dPlace").textContent = `${c.region}｜${c.place}`;
  $("dOrigin").textContent = c.origin;
  $("dWhy").textContent = c.why || ""; $("dWhy").hidden = !c.why;
  $("dResult").hidden = true;
  const box = $("dAction"); box.replaceChildren(); box.hidden = false;
  const msg = el("p", { className: "msg" });
  const fail = (t) => { msg.textContent = t; };

  if (c.kind === "birth" || c.kind === "blood") {
    let half = null;
    const birth = $("birth").value;
    if (id === "mahabote" && birth) {
      try { if (weekday(parseDate(birth)) === 3) {
        half = el("div", { className: "radio" },
          el("label", {}, el("input", { type: "radio", name: "half", value: "am" }), "午前生まれ"),
          el("label", {}, el("input", { type: "radio", name: "half", value: "pm" }), "午後生まれ"));
        box.append(el("p", { className: "or", textContent: "水曜生まれの人は、午前と午後で守護動物が分かれます。" }), half);
      } } catch { /* 下の「占う」で知らせる */ }
    }
    box.append(el("button", { type: "button", className: "btn primary", textContent: "占う", onclick: () => {
      const input = c.kind === "blood" ? { blood: $("blood").value } : { birth: $("birth").value, wedHalf: half?.querySelector("input:checked")?.value };
      if (c.kind === "birth" && !input.birth) return fail("上の「あなたのこと」に生年月日を入れてください。");
      run(id, input, fail);
    } }));
  } else if (c.kind === "draw") {
    box.append(el("button", { type: "button", className: "btn primary", textContent: c.verb, onclick: () => run(id, { draw: cast(id) }, fail) }));
    if (c.photo === "optional") addPhoto(box, id, "飲み終えたカップの写真で読む", fail, "または");
  } else if (c.kind === "photo") {
    addPhoto(box, id, "手のひらの写真を選ぶ", fail);
    box.append(el("p", { className: "or", textContent: resolve(id).note }));
  }
  if (box.children.length) box.append(msg); else box.hidden = true;
  if (!$("dlg").open) $("dlg").showModal();
  document.querySelector(".dlgbody").scrollTop = 0;
}

function addPhoto(box, id, label, fail, lead) {
  if (lead) box.append(el("p", { className: "or", textContent: lead }));
  const file = el("input", { type: "file", accept: "image/*", className: "file", onchange: async () => {
    if (!file.files[0]) return;
    try { run(id, {}, fail, await shrink(file.files[0])); } catch { fail("写真を読み込めませんでした。別の写真でお試しください。"); }
  } });
  const btn = el("button", { type: "button", className: lead ? "btn" : "btn primary", textContent: label, disabled: !state.ai, onclick: () => file.click() });
  box.append(btn, file);
  if (!state.ai) box.append(el("p", { className: "or", textContent: "写真を読むにはAIの読み解きが必要です（いまは未設定）。" }));
}

// 写真を長辺1024pxのJPEGに縮める（送る量を減らすため。元の写真は端末から出ない）
async function shrink(file) {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, 1024 / Math.max(bmp.width, bmp.height));
  const cv = el("canvas", { width: Math.round(bmp.width * k), height: Math.round(bmp.height * k) });
  cv.getContext("2d").drawImage(bmp, 0, 0, cv.width, cv.height);
  for (const q of [0.82, 0.65, 0.45]) { const url = cv.toDataURL("image/jpeg", q); if (url.length < 690_000) return url; }
  throw new Error("too large");
}

// ---------- 占う ----------
function run(id, input, fail, image = null) {
  let res;
  try { res = image && id === "coffee" ? { title: "カップの模様", facts: [["見るもの", "カップの内側の写真"]], keywords: [], note: "写真はAIの読み取りにだけ使い、このアプリでは保存しません。" } : resolve(id, input); }
  catch (e) { return fail(e.message); }
  $("dAction").hidden = true;
  $("rTitle").textContent = res.title;
  $("rTitle").style.animation = "none"; void $("rTitle").offsetWidth; $("rTitle").style.animation = "";
  $("rFacts").replaceChildren(...res.facts.flatMap(([l, v]) => [el("dt", { textContent: l }), el("dd", { textContent: v })]));
  $("rKeys").replaceChildren(...res.keywords.map((k) => el("li", { textContent: k })));
  $("rNote").textContent = res.note;
  $("dResult").hidden = false; $("again").hidden = false;
  $("dResult").scrollIntoView({ behavior: "smooth", block: "start" });
  if (!image) { state.results = [{ id, input, title: res.title }, ...state.results.filter((r) => r.id !== id)].slice(0, 12); renderHistory(); }
  if (state.ai) { $("rReadHead").textContent = "AIの読み解き"; stream({ kind: "reading", id, input, image, question: $("question").value }); }
  else { $("rReadHead").textContent = "かんたん表示"; $("rReading").className = "reading"; $("rReading").textContent = "上のキーワードが、この結果の伝統的な意味です。AIの読み解きは、まだ設定されていません。"; }
}

async function stream(body) {
  const out = $("rReading");
  out.className = "reading wait"; out.textContent = "";
  state.abort?.abort();
  const ac = (state.abort = new AbortController());
  try {
    const r = await fetch("api/reading", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal: ac.signal });
    if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || "読み解きを取得できませんでした。"); }
    const reader = r.body.getReader(); const dec = new TextDecoder();
    for (;;) { const { value, done } = await reader.read(); if (done) break; out.append(dec.decode(value, { stream: true })); }
  } catch (e) {
    if (ac.signal.aborted) return;
    out.append(el("span", { className: "err", textContent: (out.textContent ? "\n\n" : "") + (e.message || "通信に失敗しました。") }));
  } finally {
    if (state.abort === ac) out.className = "reading";
  }
}

// ---------- 今日の結果・見比べ ----------
function renderHistory() {
  $("history").hidden = !state.results.length;
  $("histList").replaceChildren(...state.results.map((r) => el("li", {}, el("span", { textContent: byId[r.id].name }), el("span", { textContent: r.title }))));
  $("compare").hidden = !(state.ai && state.results.length >= 2);
  $("compareHint").hidden = !(state.ai && state.results.length < 2);
}

function compare() {
  const items = state.results.slice(0, 5);
  state.current = items[0].id;
  $("dIcon").textContent = "🌍"; $("dName").textContent = "世界の占いを見比べる"; $("dPlace").textContent = items.map((r) => byId[r.id].name).join("・");
  $("dOrigin").textContent = "生まれた土地も時代も違う占いが、同じ人について何を言っているかを並べて読みます。";
  $("dWhy").hidden = true; $("dAction").hidden = true;
  $("rTitle").textContent = `${items.length}つの占い`;
  $("rFacts").replaceChildren(...items.flatMap((r) => [el("dt", { textContent: byId[r.id].name }), el("dd", { textContent: r.title })]));
  $("rKeys").replaceChildren(); $("rNote").textContent = "";
  $("rReadHead").textContent = "AIの読み解き"; $("dResult").hidden = false; $("again").hidden = true;
  if (!$("dlg").open) $("dlg").showModal();
  stream({ kind: "summary", items: items.map(({ id, input }) => ({ id, input })), question: $("question").value });
}
