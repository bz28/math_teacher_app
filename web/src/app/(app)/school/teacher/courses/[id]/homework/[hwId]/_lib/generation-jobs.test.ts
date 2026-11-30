// Runs on plain Node (>=22.6), from this folder:
//   node --experimental-strip-types --test generation-jobs.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { parseGenerationJobs } from "./generation-jobs.ts";

test("a malformed stored value is replaced, not iterated", () => {
  assert.equal(parseGenerationJobs('"abc"'), null);
  assert.equal(parseGenerationJobs("{"), null);
  assert.equal(parseGenerationJobs("[1]"), null);
});
