import { test } from "node:test";
import assert from "node:assert/strict";
import { revenueCatAllowed } from "./revenuecat-allowed.ts";

test("a school's account is never sent to RevenueCat", () => {
  assert.equal(revenueCatAllowed({ school_id: "school-1", role: "teacher" }), false);
  assert.equal(revenueCatAllowed({ school_id: null, role: "student" }), false);
  assert.equal(revenueCatAllowed({ school_id: null, role: "teacher" }), true);
});
