import assert from "node:assert/strict";
import { test } from "node:test";
import { dialogAboveWorkshop, isWorkshopShortcut, type WorkshopKeyEvent } from "./workshop-keys.ts";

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
// A fake page shaped like the real one: the app layout (sidebar, the
// report dialog) and the Workshop root with its header, body and footer.
class El extends N {
  tagName: string;
  attrs: Set<string>;
  constructor(parent: El | null, tagName = "DIV", attrs: string[] = []) {
    super(parent);
    this.tagName = tagName;
    this.attrs = new Set(attrs);
  }
  closest(selector: string): El | null {
    if (this.attrs.has(selector.slice(1, -1))) return this; // "[data-x]" -> "data-x"
    return this.parent instanceof El ? this.parent.closest(selector) : null;
  }
}

const page = new El(null, "BODY");
const sidebarReport = new El(new El(page, "NAV"), "BUTTON");
const reportLayer = new El(page);
const report = new El(reportLayer, "DIV", ["aria-modal"]);
const reportCancel = new El(report, "BUTTON");
const reportNote = new El(report, "TEXTAREA");
const root = new El(page); // the Workshop
const header = new El(root, "DIV", ["data-workshop-header"]);
const flag = new El(header, "BUTTON");
const closeX = new El(header, "BUTTON");
const steps = new El(root);
const moveStepUp = new El(steps, "BUTTON");
const editable = new El(new El(root, "DIV", ["data-click-to-edit"]), "SPAN");
const chipRemove = new El(new El(root, "DIV", ["data-own-keys"]), "BUTTON"); // a method-tag chip's ×
const approveBtn = new El(new El(root), "BUTTON"); // the footer
const chatBox = new El(root, "TEXTAREA");

const ev = (
  key: string,
  target: El,
  over: Partial<WorkshopKeyEvent<N>> = {},
): WorkshopKeyEvent<N> => ({
  key,
  defaultPrevented: false,
  target,
  body: page,
  root,
  steps,
  dialogs: [],
  ...over,
});
const run = (key: string, target: El, over: Partial<WorkshopKeyEvent<N>> = {}) =>
  isWorkshopShortcut(ev(key, target, over));

test("Enter on a footer button, or with nothing focused, approves", () => {
  assert.equal(run("Enter", approveBtn), true);
  assert.equal(run("Enter", page), true);
  assert.equal(run("a", approveBtn), true);
  assert.equal(run("x", page), true);
});

test("Enter/Space on the header report flag presses the flag, not approve", () => {
  assert.equal(run("Enter", flag), false);
  assert.equal(run(" ", flag), false);
});

test("Enter after the report dialog closes and focus returns to the flag doesn't approve", () => {
  assert.equal(run("Enter", reportCancel, { dialogs: [report] }), false);
  // Cancel → Modal hands focus back to the flag; the next Enter is the flag's.
  assert.equal(run("Enter", flag, { dialogs: [] }), false);
});

test("Enter on the header ✕ closes rather than approves", () => {
  assert.equal(run("Enter", closeX), false);
});

test("other shortcuts still work with focus on a header button", () => {
  assert.equal(run("Escape", flag), true);
  assert.equal(run("c", closeX), true);
});

test("Escape the report dialog already handled doesn't also close the Workshop", () => {
  // Modal's document listener ran first and may have unmounted the
  // dialog already: no dialog left, but the event is marked handled.
  for (const target of [reportCancel, page]) {
    assert.equal(run("Escape", target, { defaultPrevented: true, dialogs: [] }), false);
  }
  // An Escape nobody handled still closes the Workshop.
  assert.equal(run("Escape", page), true);
});

test("Enter on a focused control outside the Workshop belongs to it", () => {
  // The sidebar's "Report a problem" gets focus back when its dialog closes.
  assert.equal(run("Enter", sidebarReport), false);
  assert.equal(run(" ", sidebarReport), false);
});

test("a dialog above the Workshop owns every key", () => {
  for (const key of ["Enter", "Escape", "x", "a", "c", "ArrowUp"]) {
    assert.equal(run(key, reportCancel, { dialogs: [report] }), false, key);
  }
  // The Workshop's own popup overlay is aria-modal too; it doesn't count.
  assert.equal(run("Enter", approveBtn, { dialogs: [root] }), true);
});

test("text fields keep their keys", () => {
  assert.equal(run("Enter", chatBox), false);
  assert.equal(run("x", chatBox), false);
  assert.equal(run("x", reportNote), false);
});

test("the method-tag chips keep Enter/Space: Enter on a chip's × removes it, never approves", () => {
  assert.equal(run("Enter", chipRemove), false);
  assert.equal(run(" ", chipRemove), false);
  // Every key, not only Enter/Space: "a" or "x" on a chip never approves or rejects.
  assert.equal(run("a", chipRemove), false);
  assert.equal(run("x", chipRemove), false);
  // …but Escape on a chip still closes the Workshop.
  assert.equal(run("Escape", chipRemove), true);
});

test("steps list and click-to-edit fields keep Enter/Space; steps keep arrows", () => {
  assert.equal(run("Enter", moveStepUp), false);
  assert.equal(run(" ", editable), false);
  assert.equal(run("ArrowDown", moveStepUp), false);
  assert.equal(run("ArrowDown", approveBtn), true);
  assert.equal(run("ArrowDown", editable), true);
});
