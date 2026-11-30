// 手元で動かすためのサーバー。画面（../public）と /api/* を同じポートで出す。
//   node dev.mjs            … ANTHROPIC_API_KEY があれば本物の AI、無ければ画面は「かんたん表示」になる
//   MOCK=1 node dev.mjs     … AI の代わりに決まった文を返す（画面の動作確認用。費用はかからない）
import http from "node:http";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import Anthropic from "@anthropic-ai/sdk";
import { createHandler, dailyLimiter, memoryStore } from "./core.mjs";
import { mockClient } from "./mock.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pub = path.join(here, "..", "public");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json", ".json": "application/json" };

const client = process.env.MOCK ? mockClient() : process.env.ANTHROPIC_API_KEY ? new Anthropic() : null;
const handle = createHandler({ getClient: () => client, model: process.env.MODEL || undefined, limiter: dailyLimiter(memoryStore(), { perIp: +(process.env.PER_IP_DAILY || 20), global: +(process.env.GLOBAL_DAILY || 300) }) });

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, `http://${req.headers.host}`);
    if (url.pathname.startsWith("/api/")) {
      const chunks = []; for await (const c of req) chunks.push(c);
      const request = new Request(url, { method: req.method, headers: req.headers, body: ["GET", "HEAD"].includes(req.method) ? undefined : Buffer.concat(chunks) });
      const r = await handle(request, req.socket.remoteAddress);
      res.writeHead(r.status, Object.fromEntries(r.headers));
      if (r.body) for await (const c of r.body) res.write(c);
      return res.end();
    }
    const rel = path.normalize(decodeURIComponent(url.pathname)).replace(/^([/\\]|\.\.)+/, "") || "index.html";
    const file = path.join(pub, rel);
    if (!file.startsWith(pub)) { res.writeHead(403); return res.end(); }
    const data = await readFile(file);
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] || "application/octet-stream", "cache-control": "no-store" });
    res.end(data);
  } catch (e) {
    res.writeHead(e.code === "ENOENT" || e.code === "EISDIR" ? 404 : 500); res.end();
  }
});
const port = +(process.env.PORT || 8788);
server.listen(port, () => console.log(`http://localhost:${port}  AI: ${process.env.MOCK ? "モック" : client ? "本物" : "なし（かんたん表示）"}`));
