/**
 * M8 Route B 安全护栏纯逻辑（服务端硬锁），供 /api/inquiry-v2/phone/* 路由复用。
 *
 * 401 由各路由的 `await authenticate(req)`（web/lib/consultation.ts）保证；
 * 这里沉淀白名单解析/校验与拨号确认等纯校验，单测见 web/tests/m8-phone-guardrails.test.mjs。
 */

export const V2_PHONE_WHITELIST_DEFAULT = "19221659824";

/** 解析 INQUIRY_V2_PHONE_WHITELIST（逗号分隔）；未配置时默认仅放行 19221659824。 */
export function parseV2Whitelist(raw?: string | null): string[] {
  return (raw && raw.trim() ? raw : V2_PHONE_WHITELIST_DEFAULT)
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export type GuardrailCheck = { ok: true } | { ok: false; status: number; error: string };

/** 服务端硬锁白名单：不在白名单内的号码一律拒绝（映射 HTTP 403）。 */
export function ensureV2NumberWhitelisted(number: string, whitelist: string[]): GuardrailCheck {
  if (!whitelist.includes(number)) {
    return {
      ok: false,
      status: 403,
      error: `安全护栏：当前仅允许拨打白名单测试号码（${whitelist.join(" / ")}）`,
    };
  }
  return { ok: true };
}

/** 真机拨号必须显式 consent === true（映射 HTTP 400）。 */
export function validateV2DialConsent(consent: unknown): GuardrailCheck {
  if (consent !== true) {
    return {
      ok: false,
      status: 400,
      error: "请先勾选确认通过 SIM 2 拨打白名单测试号码",
    };
  }
  return { ok: true };
}
