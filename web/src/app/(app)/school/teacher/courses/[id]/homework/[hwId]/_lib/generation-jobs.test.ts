// Runs on plain Node (>=22.6), from this folder:
//   node --experimental-strip-types --test generation-jobs.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  generationJobsKey,
  parseGenerationJobs,
  withGenerationJob,
  withoutGenerationJobs,
} from "./generation-jobs.ts";

test("the key is the one the wizards write", () => {
  // new-homework-modal, new-practice-modal and student-insights-tab write
  // `hw-gen-${id}` themselves.
  assert.equal(generationJobsKey("hw1"), "hw-gen-hw1");
});

test("a Generate-more job joins the wizard's jobs, once", () => {
  assert.equal(withGenerationJob(null, "j2"), '["j2"]');
  assert.equal(withGenerationJob('["j1"]', "j2"), '["j1","j2"]');
  assert.equal(withGenerationJob('["j1","j2"]', "j2"), '["j1","j2"]');
});

test("forgetting finished jobs keeps the rest; none left removes the key", () => {
  assert.equal(withoutGenerationJobs('["w1","g1"]', ["g1"]), '["w1"]');
  assert.equal(withoutGenerationJobs('["w1"]', ["w1"]), null);
  assert.equal(withoutGenerationJobs(null, ["w1"]), null);
  assert.equal(withoutGenerationJobs('["w1"]', ["other"]), '["w1"]');
});

test("a malformed stored value is replaced, not iterated", () => {
  assert.equal(parseGenerationJobs('"abc"'), null);
  assert.equal(parseGenerationJobs("{"), null);
  assert.equal(parseGenerationJobs("[1]"), null);
  assert.equal(withGenerationJob('"abc"', "j2"), '["j2"]');
});
