import assert from "node:assert/strict";
import { test } from "node:test";
import { dialogAboveWorkshop, isWorkshopShortcut, type WorkshopKey } from "./workshop-keys.ts";

// A tiny tree: node -> parent. contains() walks up, like the DOM's.
class N {
  parent: N | null;
  constructor(parent: N | null = null) {
    this.parent = parent;
  }
  contains(other: N | null): boolean {
    for (let n = other; n; n = n.parent) if (n === this) return true;
    return false;
  }
}

const body = new N();
const workshop = new N(body); // the popup overlay / page wrapper
const confirmInside = new N(new N(workshop));
const reportDialog = new N(new N(body)); // mounted by the app layout

test("the report dialog over the Workshop silences its shortcuts", () => {
  assert.equal(dialogAboveWorkshop(workshop, [workshop, reportDialog]), true);
  assert.equal(dialogAboveWorkshop(workshop, [reportDialog]), true);
});

test("the Workshop's own popup overlay doesn't count as a dialog above it", () => {
  assert.equal(dialogAboveWorkshop(workshop, [workshop]), false);
});

test("a dialog inside the Workshop doesn't count", () => {
  assert.equal(dialogAboveWorkshop(workshop, [confirmInside]), false);
});

test("no dialogs open: shortcuts work", () => {
  assert.equal(dialogAboveWorkshop(workshop, []), false);
});

test("no Workshop root mounted: any open dialog counts", () => {
  assert.equal(dialogAboveWorkshop<N>(null, [reportDialog]), true);
});

// ── isWorkshopShortcut ────────────────────────────────────────────
const at = (key: string, over: Partial<WorkshopKey> = {}): WorkshopKey => ({
  key,
  tagName: "BUTTON",
  dialogAbove: false,
  inSteps: false,
  inEditable: false,
  inHeader: false,
  ...over,
});

test("Enter on a footer button (or nothing focused) still approves", () => {
  assert.equal(isWorkshopShortcut(at("Enter")), true);
  assert.equal(isWorkshopShortcut(at("Enter", { tagName: "BODY" })), true);
  assert.equal(isWorkshopShortcut(at("a")), true);
});

test("Enter/Space on the header report flag presses the flag, not approve", () => {
  assert.equal(isWorkshopShortcut(at("Enter", { inHeader: true })), false);
  assert.equal(isWorkshopShortcut(at(" ", { inHeader: true })), false);
});

test("Enter after the report dialog closes and focus returns to the flag doesn't approve", () => {
  // Dialog open: everything belongs to it.
  assert.equal(isWorkshopShortcut(at("Enter", { inHeader: true, dialogAbove: true })), false);
  // Cancel/Escape → Modal hands focus back to the flag; the next Enter
  // must reopen the dialog, not approve.
  assert.equal(isWorkshopShortcut(at("Enter", { inHeader: true, dialogAbove: false })), false);
});

test("Enter/Space on the header ✕ closes rather than approves", () => {
  // Same container, same rule: ✕ is inside [data-workshop-header].
  assert.equal(isWorkshopShortcut(at("Enter", { inHeader: true })), false);
});

test("other shortcuts still work with focus on a header button", () => {
  assert.equal(isWorkshopShortcut(at("Escape", { inHeader: true })), true);
  assert.equal(isWorkshopShortcut(at("c", { inHeader: true })), true);
});

test("a dialog above the Workshop owns every key", () => {
  for (const key of ["Enter", "Escape", "x", "a", "c", "ArrowUp"]) {
    assert.equal(isWorkshopShortcut(at(key, { dialogAbove: true })), false, key);
  }
});

test("text fields keep their keys", () => {
  assert.equal(isWorkshopShortcut(at("Enter", { tagName: "INPUT" })), false);
  assert.equal(isWorkshopShortcut(at("x", { tagName: "TEXTAREA" })), false);
});

test("steps list and click-to-edit fields keep Enter/Space; steps keep arrows", () => {
  assert.equal(isWorkshopShortcut(at("Enter", { inSteps: true })), false);
  assert.equal(isWorkshopShortcut(at(" ", { inEditable: true })), false);
  assert.equal(isWorkshopShortcut(at("ArrowDown", { inSteps: true })), false);
  assert.equal(isWorkshopShortcut(at("ArrowDown")), true);
  assert.equal(isWorkshopShortcut(at("ArrowDown", { inEditable: true })), true);
});
