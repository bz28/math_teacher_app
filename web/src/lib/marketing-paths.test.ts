import { test } from "node:test";
import assert from "node:assert/strict";
import { isMarketingPath } from "./marketing-paths.ts";

test("public marketing pages are tracked", () => {
  for (const p of ["/", "/for-districts", "/demo", "/subjects/math", "/privacy", "/trust"]) {
    assert.equal(isMarketingPath(p), true, p);
  }
});

test("product pages a student or teacher uses are never tracked", () => {
  for (const p of [
    "/login",
    "/register",
    "/invite/section",
    "/set-password",
    "/account",
    "/school/student",
    "/school/student/courses/abc/homework/def",
    "/school/teacher/courses/abc",
    "/home",
    "/termsfoo", // prefix match must stop at a path boundary
  ]) {
    assert.equal(isMarketingPath(p), false, p);
  }
});
