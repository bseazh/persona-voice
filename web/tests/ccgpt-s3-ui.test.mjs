import assert from "node:assert/strict";
import test from "node:test";

import {
  buildToolTabs,
  defaultIntentionColors,
  isBlockedMetadataHost,
  previewSentenceChunks,
} from "../lib/inquiry-v2/s3-helpers.ts";

test("previewSentenceChunks splits Chinese sentences cleanly within 500 chars", () => {
  const sentence = "我们提供原厂三年质保，支持四小时上门响应和13%增值税专票。";
  const doc = Array.from({ length: 24 }, (_, i) => `第${i + 1}条：${sentence}`).join("\n");
  const chunks = previewSentenceChunks(doc, 500);
  assert.ok(chunks.length >= 2);
  for (const chunk of chunks) {
    assert.ok(chunk.length > 0 && chunk.length <= 500);
  }
  assert.deepEqual(previewSentenceChunks("   \n  "), []);
});

test("buildToolTabs returns all 5 component library tabs with counts", () => {
  const tabs = buildToolTabs({
    skills: 8,
    plugins: 2,
    templates: 3,
    voices: 3,
    httpCalls: 1,
  });
  assert.equal(tabs.length, 5);
  assert.deepEqual(
    tabs.map((t) => t.id),
    ["skills", "plugins", "templates", "voices", "http"],
  );
  assert.equal(tabs[0].count, 8);
  assert.equal(tabs[2].label, "提示词模板");
  assert.equal(tabs[3].label, "音色");
  assert.equal(tabs[4].label, "数据调用");
});

test("defaultIntentionColors provides A-F color config and metadata IP guard blocks 169.254.169.254", () => {
  const colors = defaultIntentionColors();
  assert.deepEqual(Object.keys(colors), ["A", "B", "C", "D", "E", "F"]);
  assert.equal(colors.A, "#33b028");
  assert.equal(colors.E, "#ff5050");

  assert.equal(isBlockedMetadataHost("http://169.254.169.254/latest/meta-data/"), true);
  assert.equal(isBlockedMetadataHost("http://metadata.google.internal/"), true);
  assert.equal(isBlockedMetadataHost("https://mock.local/api/quote"), false);
});
