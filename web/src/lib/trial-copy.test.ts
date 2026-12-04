import { test } from "node:test";
import assert from "node:assert/strict";
import { trialCopy, type TrialCopyInput } from "./trial-copy.ts";

const base: TrialCopyInput = {
  is_trial: true,
  trial_ends_at: "2027-01-15T17:00:00Z",
  days_left: 30,
  expired: false,
  sections_used: 1,
  sections_limit: 3,
  submissions_used: 12,
  submissions_limit: 500,
};

test("no banner for a teacher who isn't on a trial", () => {
  assert.equal(trialCopy({ ...base, is_trial: false }), null);
});

test("a running trial says the days left and the classes used", () => {
  const c = trialCopy(base);
  assert.equal(c?.tone, "calm");
  assert.equal(c?.headline, "Free trial: 30 days left.");
  assert.equal(c?.detail, "1 of 3 classes used · Ends January 15.");
});

test("the last week turns to a warning, singular on the last day", () => {
  assert.equal(trialCopy({ ...base, days_left: 7 })?.tone, "soon");
  assert.equal(trialCopy({ ...base, days_left: 1 })?.headline, "1 day left in your free trial.");
});

test("an ended trial says read-only and when it ended", () => {
  const c = trialCopy({ ...base, expired: true, days_left: 0 });
  assert.equal(c?.tone, "ended");
  assert.equal(c?.headline, "Your free trial ended on January 15.");
  assert.match(c?.detail ?? "", /read-only/);
});

test("a spent homework cap says students can't turn in", () => {
  const c = trialCopy({ ...base, submissions_used: 500 });
  assert.equal(c?.tone, "soon");
  assert.match(c?.detail ?? "", /can't turn in new homework/);
});
