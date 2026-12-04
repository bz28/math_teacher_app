import { test } from "node:test";
import assert from "node:assert/strict";
import { planLimitCopy, trialCopy, type TrialCopyInput } from "./trial-copy.ts";

const base: TrialCopyInput = {
  is_trial: true,
  plan: "trial",
  trial_ends_at: "2027-01-15T17:00:00Z",
  days_left: 30,
  expired: false,
  sections_used: 1,
  sections_limit: 4,
  students_used: 23,
  students_limit: 200,
  submissions_used: 12,
  submissions_limit: 500,
  submissions_monthly: false,
};

test("no banner for a school teacher", () => {
  assert.equal(trialCopy({ ...base, is_trial: false, plan: null }), null);
});

test("a running trial says the days left, classes and students", () => {
  const c = trialCopy(base);
  assert.equal(c?.tone, "calm");
  assert.equal(c?.headline, "Free trial: 30 days left.");
  assert.equal(c?.detail, "1 of 4 classes · 23 of 200 students · Ends January 15.");
  assert.equal(c?.offerTeacherPlan, false);
});

test("the last week turns to a warning and offers the Teacher plan", () => {
  const c = trialCopy({ ...base, days_left: 7 });
  assert.equal(c?.tone, "soon");
  assert.equal(c?.offerTeacherPlan, true);
  assert.equal(trialCopy({ ...base, days_left: 1 })?.headline, "1 day left in your free trial.");
});

test("an ended trial says read-only and offers both ways on", () => {
  const c = trialCopy({ ...base, expired: true, days_left: 0 });
  assert.equal(c?.tone, "ended");
  assert.equal(c?.headline, "Your free trial ended on January 15.");
  assert.match(c?.detail ?? "", /read-only/);
  assert.match(c?.detail ?? "", /Teacher plan/);
  assert.match(c?.detail ?? "", /school or district/);
  assert.equal(c?.offerTeacherPlan, true);
});

test("a spent trial homework cap says students can't turn in", () => {
  const c = trialCopy({ ...base, submissions_used: 500 });
  assert.equal(c?.tone, "soon");
  assert.match(c?.detail ?? "", /can't turn in new homework/);
});

test("the Teacher plan shows its usage, monthly turn-ins included", () => {
  const plan: TrialCopyInput = {
    ...base, is_trial: false, plan: "teacher", trial_ends_at: null, days_left: null,
    sections_limit: 1, students_limit: 50, students_used: 12, submissions_used: 40,
    submissions_limit: 300, submissions_monthly: true,
  };
  const c = trialCopy(plan);
  assert.equal(c?.headline, "Teacher plan");
  assert.equal(c?.detail, "1 of 1 class · 12 of 50 students · 40 of 300 graded homework this month");
  assert.equal(trialCopy({ ...plan, submissions_used: 300 })?.tone, "soon");
});

test("the limit dialog names the plan and the limit", () => {
  const c = planLimitCopy({ plan: "teacher", limit: "sections", maximum: 1 });
  assert.equal(c.title, "You've reached your Teacher plan's limit.");
  assert.match(c.body, /^The Teacher plan includes 1 class\. For more classes/);
  assert.match(planLimitCopy({ plan: "teacher", limit: "students", maximum: 50 }).body, /50 students\. For more students/);
  assert.match(planLimitCopy({ plan: "trial", limit: "students", maximum: 200 }).title, /free trial/);
});
