import { test } from "node:test";
import assert from "node:assert/strict";
import type { StudentPracticeStatus } from "@/lib/api";
import {
  practiceLoadFor,
  practiceStatusCopy,
  settlePracticeLoad,
  waitingCount,
  type PracticeLoads,
} from "./practice-status.ts";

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

test("a late reply for the class just left doesn't blank the current one", () => {
  // Student opens class A, switches to B; B's practice arrives, then A's.
  type Set = { status: StudentPracticeStatus; problem_count: number };
  const setB: Set[] = [{ status: "new", problem_count: 3 }];
  const setA: Set[] = [{ status: "practiced", problem_count: 5 }];
  let loads: PracticeLoads<Set> = {};
  loads = settlePracticeLoad(loads, "B", { sets: setB });
  loads = settlePracticeLoad(loads, "A", { sets: setA });
  assert.deepEqual(practiceLoadFor(loads, "B"), { sets: setB, error: null });
  assert.deepEqual(practiceLoadFor(loads, "A"), { sets: setA, error: null });
  // A late failure for A doesn't put an error on B either.
  loads = settlePracticeLoad(loads, "A", { error: "boom" });
  assert.deepEqual(practiceLoadFor(loads, "B"), { sets: setB, error: null });
  assert.deepEqual(practiceLoadFor(loads, "A"), { sets: null, error: "boom" });
  // Not loaded yet: neither sets nor error (the skeleton).
  assert.deepEqual(practiceLoadFor(loads, "C"), { sets: null, error: null });
});
