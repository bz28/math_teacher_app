import assert from "node:assert/strict";
import { test } from "node:test";
import { parseCalLink } from "./cal-link.ts";

test("a Cal.com booking link splits into origin and event path", () => {
  assert.deepEqual(parseCalLink("https://cal.com/veradic/demo"), { origin: "https://cal.com", calLink: "veradic/demo" });
  assert.deepEqual(parseCalLink("https://cal.com/veradic/demo/"), { origin: "https://cal.com", calLink: "veradic/demo" });
});

test("unset, junk, or a bare origin keeps the request form", () => {
  assert.equal(parseCalLink(""), null);
  assert.equal(parseCalLink("veradic/demo"), null);
  assert.equal(parseCalLink("https://cal.com/"), null);
});
