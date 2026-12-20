import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { formatRelativeDate } from "./format";

describe("formatRelativeDate", () => {
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date("2026-12-19T22:40:00Z")); });
  afterEach(() => vi.useRealTimers());

  it("reads a future date forward, not as 'just now'", () => {
    expect(formatRelativeDate("2027-01-02T22:36:00Z")).toBe("in 13d");
    expect(formatRelativeDate("2026-12-20T01:40:00Z")).toBe("in 3h");
    expect(formatRelativeDate("2026-12-19T23:10:00Z")).toBe("in 30m");
  });

  it("keeps past dates as before", () => {
    expect(formatRelativeDate("2026-12-19T22:37:00Z")).toBe("3m ago");
    expect(formatRelativeDate("2026-12-19T22:39:45Z")).toBe("just now");
  });
});
