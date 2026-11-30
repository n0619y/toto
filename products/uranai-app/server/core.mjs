// /api/* の処理。Cloudflare Workers(worker.mjs) と手元の Node(dev.mjs) の両方から使う。
// 受け取るのは「どの占いか」と「入力（生年月日・引いた札の番号など）」だけ。
// 結果の文章はサーバー側で engines.js から組み立て直すので、利用者が好きな文章を AI に送り込むことはできない。
import Anthropic from "@anthropic-ai/sdk";
import { byId } from "../public/catalog.js";
import { PLAYABLE_IDS, resolve } from "../public/engines.js";
import { buildRequest } from "./prompt.mjs";

export const DEFAULT_MODEL = "claude-opus-5-5";
// 断られたとき、サーバー側で別のモデルに引き継ぐ指定（fallbacks）を受け付けるモデル
const FALLBACK_MODELS = new Set(["claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"]);
const MAX_IMAGE_CHARS = 700_000; // base64 で約500KB
const MAX_BODY_CHARS = 760_000;

const json = (status, obj, headers = {}) =>
  new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers } });

class Bad extends Error {}

function validate(body) {
  if (!body || typeof body !== "object") throw new Bad("リクエストが正しくありません");
  const kind = body.kind === "summary" ? "summary" : "reading";
  if (kind === "summary") {
    const items = body.items;
    if (!Array.isArray(items) || items.length < 2 || items.length > 5) throw new Bad("見比べは2〜5個の結果で行います");
    for (const it of items) {
      if (!PLAYABLE_IDS.includes(it?.id) || it.id === "palm") throw new Bad("見比べできない占いが含まれています");
      resolve(it.id, it.input); // 入力の検証を兼ねる
    }
    return { kind, items: items.map((it) => ({ id: it.id, input: it.input })), question: body.question };
  }
  const id = body.id;
  if (!PLAYABLE_IDS.includes(id)) throw new Bad("この占いは準備されていません");
  let image = null;
  if (body.image != null) {
    if (byId[id].kind !== "photo" && byId[id].photo !== "optional") throw new Bad("この占いは写真を使いません");
    const m = /^data:image\/jpeg;base64,([A-Za-z0-9+/]+=*)$/.exec(String(body.image));
    if (!m || m[1].length > MAX_IMAGE_CHARS) throw new Bad("写真はJPEGで、小さめのサイズにしてください");
    image = m[1];
  }
  if (byId[id].kind === "photo" && !image) throw new Bad("写真を選んでください");
  if (!(image && id === "coffee")) resolve(id, body.input);
  return { kind, id, input: body.input, question: body.question, image };
}

function apiErrorResponse(e) {
  // 具体的なものから順に見る
  if (e instanceof Anthropic.RateLimitError) return json(503, { error: "いま混み合っています。少し待ってからもう一度お試しください。" }, { "retry-after": "30" });
  if (e instanceof Anthropic.AuthenticationError || e instanceof Anthropic.PermissionDeniedError) return json(503, { error: "AIの設定に問題があります（運営者の対応が必要です）。" });
  if (e instanceof Anthropic.BadRequestError || e instanceof Anthropic.NotFoundError) return json(502, { error: "AIへの依頼が受け付けられませんでした。" });
  if (e instanceof Anthropic.APIError) return json(503, { error: "AIが一時的に応答できません。少し待ってからお試しください。" });
  return json(500, { error: "読み解きの途中で問題が起きました。" });
}

/**
 * @param {object} o
 * @param {() => any} o.getClient      Anthropic クライアントを返す（鍵が無ければ null）
 * @param {string} [o.model]
 * @param {{take:(ip:string)=>Promise<{ok:boolean, reason?:string}>}} o.limiter  1日あたりの回数制限
 * @param {string[]} [o.allowedOrigins] 同一オリジン以外に許す Origin
 * @param {() => string} [o.today]
 */
export function createHandler({ getClient, model = DEFAULT_MODEL, limiter, allowedOrigins = [], today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10) }) {
  return async function handle(request, ip = "unknown") {
    const url = new URL(request.url);
    if (url.pathname === "/api/health") return json(200, { ok: true, ai: !!getClient() });
    if (url.pathname !== "/api/reading") return json(404, { error: "not found" });
    if (request.method !== "POST") return json(405, { error: "POST で送ってください" }, { allow: "POST" });

    const origin = request.headers.get("origin");
    if (origin && origin !== url.origin && !allowedOrigins.includes(origin)) return json(403, { error: "このサイトからは利用できません" });

    const client = getClient();
    if (!client) return json(503, { error: "AIの読み解きは、まだ設定されていません。" });

    let req;
    try {
      const raw = await request.text();
      if (raw.length > MAX_BODY_CHARS) throw new Bad("送信データが大きすぎます");
      req = validate(JSON.parse(raw));
    } catch (e) {
      return json(400, { error: e instanceof Bad || !(e instanceof SyntaxError) ? e.message : "リクエストが正しくありません" });
    }

    const lim = await limiter.take(ip);
    if (!lim.ok) return json(429, { error: lim.reason });

    const { system, content } = buildRequest({ ...req, today: today() });
    const params = {
      model,
      max_tokens: 3000, // 読み解きは600字前後。費用の上限として低めにしている（考える分のトークンも含む）
      output_config: { effort: "low" },
      system,
      messages: [{ role: "user", content }],
    };
    // 断られた場合に別モデルで続ける指定。対応モデルのときだけ付ける
    const stream = FALLBACK_MODELS.has(model)
      ? client.beta.messages.stream({ ...params, betas: ["server-side-fallback-2026-07-01"], fallbacks: "default" })
      : client.messages.stream(params);

    // 最初の文字が届く（または失敗する）まで待ってから、応答を返し始める。失敗を HTTP の状態で返すため
    const it = stream[Symbol.asyncIterator]();
    const textOf = (ev) => (ev.type === "content_block_delta" && ev.delta.type === "text_delta" ? ev.delta.text : "");
    let first = "";
    try {
      for (;;) {
        const { value, done } = await it.next();
        if (done) break;
        first = textOf(value);
        if (first) break;
      }
    } catch (e) {
      return apiErrorResponse(e);
    }

    const enc = new TextEncoder();
    const body = new ReadableStream({
      async start(ctrl) {
        try {
          if (first) ctrl.enqueue(enc.encode(first));
          for (;;) {
            const { value, done } = await it.next();
            if (done) break;
            const t = textOf(value);
            if (t) ctrl.enqueue(enc.encode(t));
          }
          const msg = await stream.finalMessage();
          if (msg.stop_reason === "refusal") ctrl.enqueue(enc.encode(first ? "\n\n（この先の読み解きは控えさせていただきました。）" : "この内容の読み解きは控えさせていただきました。質問を変えてお試しください。"));
          else if (msg.stop_reason === "max_tokens") ctrl.enqueue(enc.encode("\n\n（長くなったため、ここまでとします。）"));
        } catch {
          ctrl.enqueue(enc.encode("\n\n（通信が途切れました。もう一度お試しください。）"));
        }
        ctrl.close();
      },
      cancel() { stream.abort?.(); },
    });
    return new Response(body, { status: 200, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff" } });
  };
}

// ---- 回数制限 ----
// store: get(key) → 数値文字列|null, put(key, value, {expirationTtl})。Cloudflare KV と同じ形
export function dailyLimiter(store, { perIp = 20, global = 300, now = () => Date.now() } = {}) {
  return {
    async take(ip) {
      const day = new Date(now() + 9 * 3600e3).toISOString().slice(0, 10); // 日本時間で日付を切る
      const gk = `g:${day}`, ik = `i:${day}:${ip}`;
      const [g, i] = await Promise.all([store.get(gk), store.get(ik)]);
      if (+(g || 0) >= global) return { ok: false, reason: "本日のAI読み解きは上限に達しました。明日またお試しください。" };
      if (+(i || 0) >= perIp) return { ok: false, reason: `AI読み解きは1日${perIp}回までです。明日またお試しください。` };
      await Promise.all([store.put(gk, String(+(g || 0) + 1), { expirationTtl: 172800 }), store.put(ik, String(+(i || 0) + 1), { expirationTtl: 172800 })]);
      return { ok: true };
    },
  };
}
export function memoryStore() {
  const m = new Map();
  return { get: async (k) => m.get(k) ?? null, put: async (k, v) => void m.set(k, v) };
}
