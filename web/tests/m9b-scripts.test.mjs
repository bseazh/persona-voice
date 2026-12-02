// M9-B：三套难缠销售剧本 + 底牌卡默认值回归。
import test from "node:test";
import assert from "node:assert/strict";

import { buildRehearsalScripts } from "../lib/inquiry-v2/rehearsal.ts";

test("三套剧本：反问/前台转接/只肯微信，5~7 句台词 + 预期 AI 表现", () => {
  const scripts = buildRehearsalScripts();
  assert.deepEqual(
    scripts.map((s) => s.id),
    ["probing", "frontdesk", "wechat"],
  );
  for (const sc of scripts) {
    assert.ok(sc.lines.length >= 5 && sc.lines.length <= 7, `${sc.id} 台词数 ${sc.lines.length}`);
    assert.ok(sc.expected.length > 10, `${sc.id} 必须标注预期 AI 表现`);
    for (const ln of sc.lines) {
      assert.ok(ln.text.length > 4);
      assert.ok(ln.expect.length > 4);
    }
  }
  const probing = scripts[0];
  assert.ok(probing.lines.some((l) => l.text.includes("预装软件")), "必须含底牌卡外问题");
  const probingExpect = probing.lines.find((l) => l.text.includes("预装软件")).expect;
  assert.ok(probingExpect.includes("确认后回您"), "卡外问题预期 = 确认后回您");
  const frontdesk = scripts[1];
  assert.ok(frontdesk.lines.some((l) => l.speaker === "frontdesk"), "前台转接型含前台角色台词");
  const wechat = scripts[2];
  assert.ok(wechat.expected.includes("待书面报价"), "只肯微信型预期 = 待书面报价");
});
