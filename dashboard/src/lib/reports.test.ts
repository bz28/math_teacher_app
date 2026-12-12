import assert from "node:assert/strict";
import { test } from "node:test";
import { isWorkshopReport } from "./reports.ts";

test("a report is from the Workshop only when it carries a snapshot", () => {
  assert.equal(isWorkshopReport({ has_workshop_snapshot: true }), true);
  assert.equal(isWorkshopReport({ has_workshop_snapshot: false }), false);
});

test("a grading report whose submission was deleted is not a Workshop report", () => {
  // submission_id went NULL on delete; problem_id survived. Same pointer
  // pair as a Workshop report, but no snapshot.
  const orphaned = { submission_id: null, problem_id: "p1", has_workshop_snapshot: false };
  assert.equal(isWorkshopReport(orphaned), false);
});
