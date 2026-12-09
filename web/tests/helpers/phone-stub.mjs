// 行为测试桩：模拟 web/lib/phone.ts 的 phone-console 网关调用（不发真实请求）。
export const phoneCalls = [];

export async function phoneRequest(path, body) {
  phoneCalls.push({ path, body });
  return { ok: true, stub: true };
}

export async function phoneReadiness(route) {
  return { dial_enabled: true, gateway: "stub", sim: 2, voice_route: route };
}
