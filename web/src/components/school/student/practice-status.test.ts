import { test } from "node:test";
import assert from "node:assert/strict";
import { practiceStatusCopy, waitingCount } from "./practice-status.ts";

test("an untouched set is New, with no line", () => {
  const c = practiceStatusCopy({ status: "new", last_run_first_try: null, last_run_total: null });
  assert.equal(c.chip, "New");
  assert.equal(c.tone, "new");
  assert.equal(c.line, null);
});

test("walkthroughs only asks the student to try the problems", () => {
  const c = practiceStatusCopy({ status: "learned", last_run_first_try: null, last_run_total: null });
  assert.equal(c.chip, "Try the problems");
  assert.match(c.line ?? "", /try them yourself/);
});

test("a practiced set reports the last run, not a score", () => {
  const c = practiceStatusCopy({ status: "practiced", last_run_first_try: 4, last_run_total: 5 });
  assert.equal(c.chip, "Done");
  assert.equal(c.line, "Last time: 4 of 5 right on the first try");
});

test("the tab counts every set not yet practiced", () => {
  assert.equal(
    waitingCount([
      { status: "new", problem_count: 3 },
      { status: "learned", problem_count: 2 },
      { status: "practiced", problem_count: 4 },
    ]),
    2,
  );
});

test("the tab skips a set with no approved problems, as the dashboard does", () => {
  assert.equal(waitingCount([{ status: "new", problem_count: 0 }, { status: "new", problem_count: 1 }]), 1);
});
