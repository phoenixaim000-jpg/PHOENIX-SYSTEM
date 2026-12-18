import { z } from "zod";

export interface Env {
  MARKET_KV: KVNamespace;
  LLM_API_KEY?: string;
  FEED_TOKEN?: string;
  SIGNING_SECRET: string; // wrangler secret put SIGNING_SECRET
  CACHE_TTL_SEC?: string;
  MAX_DATA_AGE_SEC?: string;
}

const MarketSignalSchema = z.object({
  timestamp_unix: z.number().int().positive(),
  regime: z.enum(["TREND", "RANGE", "VOLATILE", "SAFE_HOLD"]),
  risk_multiplier: z.number().min(0).max(1),
  allow_entries: z.boolean(),
  summary: z.string().min(1).max(240),
});

export type MarketSignal = z.infer<typeof MarketSignalSchema>;

const KV_LATEST_KEY = "h1:latest";
const CACHE_URL = "https://cache.internal/api/h1-market.json";

function toHex(buf: ArrayBuffer): string {
  return [...new Uint8Array(buf)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function signPayload(secret: string, timestampSec: string, rawBody: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const message = `${timestampSec}.${rawBody}`;
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(message));
  return toHex(sig);
}

async function buildSignedJsonResponse(
  signal: MarketSignal,
  secret: string,
  cacheTtlSec: number,
  cacheStatus: string
): Promise<Response> {
  // Zodで最終検証してからシリアライズ（不正値・余剰フィールドを遮断）
  const parsed = MarketSignalSchema.safeParse(signal);
  const safeSignal: MarketSignal = parsed.success
    ? parsed.data
    : {
        timestamp_unix: Math.floor(Date.now() / 1000),
        regime: "SAFE_HOLD",
        risk_multiplier: 0,
        allow_entries: false,
        summary: "スキーマ検証失敗のためフェイルセーフ停止",
      };

  const rawBody = JSON.stringify(safeSignal);
  const sigTs = String(Math.floor(Date.now() / 1000));
  const signature = await signPayload(secret, sigTs, rawBody);

  return new Response(rawBody, {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": `public, max-age=60, s-maxage=${cacheTtlSec}`,
      "X-Feed-Cache": cacheStatus,
      "X-Signature-Timestamp": sigTs,
      "X-Signature-HMAC-SHA256": signature,
    },
  });
}

function parseLlmJsonStrict(rawText: string, fallbackTs: number): MarketSignal {
  try {
    const obj = JSON.parse(rawText);
    const checked = MarketSignalSchema.safeParse(obj);
    if (!checked.success) {
      return {
        timestamp_unix: fallbackTs,
        regime: "SAFE_HOLD",
        risk_multiplier: 0,
        allow_entries: false,
        summary: "LLM出力がZodスキーマに不一致",
      };
    }
    // allow_entries=true なのに risk_multiplier=0 の矛盾を安全側へ補正
    if (checked.data.allow_entries && checked.data.risk_multiplier <= 0) {
      return { ...checked.data, allow_entries: false, regime: "SAFE_HOLD" };
    }
    return checked.data;
  } catch {
    return {
      timestamp_unix: fallbackTs,
      regime: "SAFE_HOLD",
      risk_multiplier: 0,
      allow_entries: false,
      summary: "LLM出力のJSONパース失敗",
    };
  }
}

async function generateMarketSignal(env: Env): Promise<MarketSignal> {
  const nowUnix = Math.floor(Date.now() / 1000);
  if (!env.LLM_API_KEY) {
    return {
      timestamp_unix: nowUnix,
      regime: "SAFE_HOLD",
      risk_multiplier: 0,
      allow_entries: false,
      summary: "LLM_API_KEY未設定",
    };
  }

  try {
    const res = await fetch("https://api.openai.com/v1/responses", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.LLM_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: "gpt-4.1-mini",
        input: `JSONのみ返却: {"timestamp_unix":${nowUnix},"regime":"TREND","risk_multiplier":0.75,"allow_entries":true,"summary":"短評"}`,
      }),
      signal: AbortSignal.timeout(15000),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = (await res.json()) as { output_text?: string };
    return parseLlmJsonStrict(data.output_text ?? "", nowUnix);
  } catch {
    return {
      timestamp_unix: nowUnix,
      regime: "SAFE_HOLD",
      risk_multiplier: 0,
      allow_entries: false,
      summary: "LLM呼び出し失敗",
    };
  }
}

async function refreshFeed(env: Env, ctx: ExecutionContext): Promise<void> {
  const signal = await generateMarketSignal(env);
  const ttlSec = Number(env.CACHE_TTL_SEC ?? "3300");

  await Promise.all([
    env.MARKET_KV.put(KV_LATEST_KEY, JSON.stringify(signal), { expirationTtl: 86400 }),
    env.MARKET_KV.put(`h1:${signal.timestamp_unix}`, JSON.stringify(signal), { expirationTtl: 604800 }),
  ]);

  const signedResp = await buildSignedJsonResponse(signal, env.SIGNING_SECRET, ttlSec, "REFRESHED");
  ctx.waitUntil(caches.default.put(CACHE_URL, signedResp));
}

export default {
  async scheduled(_event: ScheduledEvent, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(refreshFeed(env, ctx));
  },

  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname !== "/api/h1-market.json") {
      return new Response("Not Found", { status: 404 });
    }

    if (env.FEED_TOKEN) {
      const auth = request.headers.get("Authorization") ?? "";
      if (auth !== `Bearer ${env.FEED_TOKEN}`) {
        return new Response("Unauthorized", { status: 401 });
      }
    }

    const ttlSec = Number(env.CACHE_TTL_SEC ?? "3300");
    const maxAgeSec = Number(env.MAX_DATA_AGE_SEC ?? "5400");
    const nowSec = Math.floor(Date.now() / 1000);

    // 1. Edge Cache（署名ヘッダごと保存されているためそのまま返せる）
    const cached = await caches.default.match(CACHE_URL);
    if (cached) {
      const bodyText = await cached.clone().text();
      const parsed = parseLlmJsonStrict(bodyText, 0);
      const age = nowSec - parsed.timestamp_unix;
      if (parsed.timestamp_unix > 0 && age >= -60 && age <= maxAgeSec) {
        const headers = new Headers(cached.headers);
        headers.set("X-Feed-Cache", "HIT-EDGE");
        return new Response(bodyText, { status: 200, headers });
      }
    }

    // 2. KV フォールバック（再署名して返却）
    const kvRaw = await env.MARKET_KV.get(KV_LATEST_KEY);
    if (kvRaw) {
      const parsed = parseLlmJsonStrict(kvRaw, 0);
      const age = nowSec - parsed.timestamp_unix;
      if (parsed.timestamp_unix > 0 && age >= -60 && age <= maxAgeSec) {
        const resp = await buildSignedJsonResponse(parsed, env.SIGNING_SECRET, ttlSec, "HIT-KV");
        ctx.waitUntil(caches.default.put(CACHE_URL, resp.clone()));
        return resp;
      }
    }

    // 3. 安全停止JSON（これも署名付きで返す）
    const safeSignal: MarketSignal = {
      timestamp_unix: nowSec,
      regime: "SAFE_HOLD",
      risk_multiplier: 0,
      allow_entries: false,
      summary: "キャッシュ未更新または期限切れ",
    };
    return buildSignedJsonResponse(safeSignal, env.SIGNING_SECRET, 60, "MISS-SAFE");
  },
};
