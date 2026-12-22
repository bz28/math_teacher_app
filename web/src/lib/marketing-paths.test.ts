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

test("no Google Analytics ships anywhere in the web app", async () => {
  // Removed outright rather than gated: even disabled, gtag.js loads from
  // Google on every page a student opens.
  const { readdir, readFile } = await import("node:fs/promises");
  const { join } = await import("node:path");
  const root = new URL("..", import.meta.url).pathname;
  const offenders: string[] = [];
  const walk = async (dir: string): Promise<void> => {
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) await walk(path);
      else if (/\.(tsx?|jsx?)$/.test(entry.name) && !entry.name.endsWith(".test.ts")) {
        const text = await readFile(path, "utf8");
        if (/googletagmanager|gtag\(|GA_MEASUREMENT_ID/.test(text)) offenders.push(path);
      }
    }
  };
  await walk(root);
  assert.deepEqual(offenders, []);
});
