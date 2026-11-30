// Cloudflare Workers の入口。画面（../public）の配信と /api/* の両方をこの1つで受け持つ。
// 必要な設定:
//   シークレット ANTHROPIC_API_KEY … AI の鍵（wrangler secret / GitHub Actions から入れる。コードには書かない）
//   KV 名前空間  LIMITS            … 1日あたりの回数を数える。無いと AI は動かさない（使い放題を防ぐ）
// 任意の変数: MODEL, PER_IP_DAILY, GLOBAL_DAILY, ALLOWED_ORIGINS（カンマ区切り）
import Anthropic from "@anthropic-ai/sdk";
import { createHandler, dailyLimiter, DEFAULT_MODEL } from "./core.mjs";

let cached; // { key, handle }

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) return env.ASSETS.fetch(request);
    if (!cached || cached.key !== env.ANTHROPIC_API_KEY) {
      const ready = !!(env.ANTHROPIC_API_KEY && env.LIMITS);
      const client = ready ? new Anthropic({ apiKey: env.ANTHROPIC_API_KEY }) : null;
      cached = {
        key: env.ANTHROPIC_API_KEY,
        handle: createHandler({
          getClient: () => client,
          model: env.MODEL || DEFAULT_MODEL,
          limiter: dailyLimiter(env.LIMITS, { perIp: +(env.PER_IP_DAILY || 20), global: +(env.GLOBAL_DAILY || 300) }),
          allowedOrigins: (env.ALLOWED_ORIGINS || "").split(",").map((s) => s.trim()).filter(Boolean),
        }),
      };
    }
    return cached.handle(request, request.headers.get("cf-connecting-ip") || "unknown");
  },
};
