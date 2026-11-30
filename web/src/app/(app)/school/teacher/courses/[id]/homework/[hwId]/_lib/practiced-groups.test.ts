// Unit tests for the who-practiced panel's two groups.
//   node --experimental-strip-types <this file>   (or pnpm test; --test with
//   this path treats [id] as a glob and runs nothing)
import assert from "node:assert/strict";
import { test } from "node:test";
import { chipClass, practicedGroups } from "./practiced-groups.ts";

const st = (name: string) => ({ id: name.toLowerCase(), name });
const did = ["Ana", "Ben", "Cal"].map(st);
const notYet = ["Dee", "Eli"].map(st);

test("two labeled groups, each holding its own students", () => {
  const groups = practicedGroups({ practiced_students: did, not_yet: notYet });
  assert.deepEqual(
    groups.map((g) => [g.label, g.students.length]),
    [["Practiced", 3], ["Not yet", 2]],
  );
  assert.deepEqual(groups[0].students.map((s) => s.name), ["Ana", "Ben", "Cal"]);
  assert.deepEqual(groups[1].students.map((s) => s.name), ["Dee", "Eli"]);
});

test("Not yet starts open with muted chips; Practiced starts closed and isn't muted", () => {
  const [practiced, notYetGroup] = practicedGroups({ practiced_students: did, not_yet: notYet });
  assert.equal(notYetGroup.key, "not_yet");
  assert.equal(notYetGroup.defaultOpen, true);
  assert.equal(notYetGroup.muted, true);
  assert.equal(practiced.defaultOpen, false);
  assert.equal(practiced.muted, false);
});

test("everyone practiced: no empty Not yet row", () => {
  assert.deepEqual(
    practicedGroups({ practiced_students: did, not_yet: [] }).map((g) => g.key),
    ["practiced"],
  );
});

test("nobody practiced: only Not yet, open", () => {
  const groups = practicedGroups({ practiced_students: [], not_yet: notYet });
  assert.deepEqual(groups.map((g) => [g.key, g.defaultOpen]), [["not_yet", true]]);
});

test("a period with no students has no groups", () => {
  assert.deepEqual(practicedGroups({ practiced_students: [], not_yet: [] }), []);
});

test("muted chips differ by a dashed outline, never by AA-failing text", () => {
  assert.match(chipClass(true), /\bborder-dashed\b/);
  assert.doesNotMatch(chipClass(false), /\bborder-dashed\b/);
  for (const muted of [true, false]) {
    assert.match(chipClass(muted), /\btext-text-secondary\b/);
    assert.doesNotMatch(chipClass(muted), /\btext-text-muted\b/);
  }
});
