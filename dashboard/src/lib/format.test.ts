import { strict as assert } from "node:assert";
import { afterEach, beforeEach, describe, it, mock } from "node:test";
import { formatRelativeDate } from "./format.ts";

describe("formatRelativeDate", () => {
  beforeEach(() => mock.timers.enable({ apis: ["Date"], now: new Date("2026-12-19T22:40:00Z") }));
  afterEach(() => mock.timers.reset());

  it("reads a future date forward, not as 'just now'", () => {
    assert.equal(formatRelativeDate("2027-01-02T22:36:00Z"), "in 13d");
    assert.equal(formatRelativeDate("2026-12-20T01:40:00Z"), "in 3h");
    assert.equal(formatRelativeDate("2026-12-19T23:10:00Z"), "in 30m");
  });

  it("keeps past dates as before", () => {
    assert.equal(formatRelativeDate("2026-12-19T22:37:00Z"), "3m ago");
    assert.equal(formatRelativeDate("2026-12-19T22:39:45Z"), "just now");
  });
});
