import assert from "node:assert/strict";
import test from "node:test";

import {
  buildFilterSpec,
  buildFunnelSvgRows,
  buildStageActions,
  groupLeadsByTree,
  summarizeFilterSpec,
} from "../lib/inquiry-v2/s4-helpers.ts";

test("buildFilterSpec drops empty values and summarizeFilterSpec describes include/exclude", () => {
  const spec = buildFilterSpec({
    includeTags: "现货, 含税 ",
    includeRegion: "深圳",
    excludeGrade: ["E", "F"],
    includeCarrier: "",
  });
  assert.deepEqual(spec, {
    include: { tags: ["现货", "含税"], region: ["深圳"] },
    exclude: { grade: ["E", "F"] },
  });
  assert.equal(summarizeFilterSpec(spec), "包含 标签=现货/含税 · 地区=深圳；不包含 意向=E/F");
  assert.deepEqual(buildFilterSpec({}), { include: {}, exclude: {} });
  assert.equal(summarizeFilterSpec({ include: {}, exclude: {} }), "无筛选条件");
});

test("buildStageActions only offers legal transitions with Chinese labels", () => {
  assert.deepEqual(
    buildStageActions("pool").map((a) => a.to),
    ["following"],
  );
  assert.deepEqual(
    buildStageActions("following").map((a) => a.to),
    ["quoted", "signed", "return_to_pool"],
  );
  assert.deepEqual(buildStageActions("signed").map((a) => a.label), ["退回公海"]);
  assert.deepEqual(buildStageActions("unknown"), []);
});

test("groupLeadsByTree groups by group_id with fallback bucket and counts", () => {
  const tree = groupLeadsByTree([
    { phone: "1", group_id: "g1" },
    { phone: "2", group_id: "g1" },
    { phone: "3", group_id: "" },
  ]);
  assert.deepEqual(tree, [
    { group_id: "g1", label: "g1", count: 2 },
    { group_id: "", label: "未分组", count: 1 },
  ]);
  assert.deepEqual(groupLeadsByTree([]), []);
});

test("buildFunnelSvgRows yields safe widths for empty and populated funnels", () => {
  const empty = buildFunnelSvgRows(
    [
      { stage: "pool", count: 0, rate: 0 },
      { stage: "following", count: 0, rate: 0 },
    ],
    400,
  );
  assert.equal(empty.length, 2);
  for (const row of empty) {
    assert.ok(Number.isFinite(row.width) && row.width >= 0);
  }

  const rows = buildFunnelSvgRows(
    [
      { stage: "pool", count: 10, rate: 100 },
      { stage: "signed", count: 2, rate: 20 },
    ],
    400,
  );
  assert.equal(rows[0].width, 400);
  assert.equal(rows[1].width, 80);
  assert.equal(rows[0].label, "公海");
  assert.equal(rows[1].label, "签约");
});
