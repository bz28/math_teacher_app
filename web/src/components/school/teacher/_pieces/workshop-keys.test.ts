import assert from "node:assert/strict";
import { test } from "node:test";
import { dialogAboveWorkshop } from "./workshop-keys.ts";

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
