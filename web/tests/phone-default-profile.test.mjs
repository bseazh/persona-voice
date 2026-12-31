import assert from "node:assert/strict";
import test from "node:test";

import { pickDefaultProfileId } from "../lib/inquiry-v2/phone-presets.ts";

test("pickDefaultProfileId prefers the spider bracket template for morning dial-out", () => {
  const profiles = [
    { profile_id: "plc_replacement" },
    { profile_id: "spider_robot_bracket" },
    { profile_id: "workstation_rental_dual" },
  ];
  assert.equal(pickDefaultProfileId(profiles), "spider_robot_bracket");
});

test("pickDefaultProfileId falls back to the first profile when spider is absent", () => {
  assert.equal(
    pickDefaultProfileId([{ profile_id: "workstation_rental_dual" }]),
    "workstation_rental_dual",
  );
  assert.equal(pickDefaultProfileId([]), "");
});
