// Keyboard-shortcut guard for the Workshop. Plain module (no JSX) so
// `node --test` can import it; workshop-keys.test.ts pins it.

/** The part of a DOM node this needs: containment. */
export interface Containing<T> {
  contains(other: T | null): boolean;
}

/**
 * True when a modal dialog that isn't the Workshop's own is open: the
 * report dialog (rendered from the app layout, outside the Workshop), or
 * anything else stacked over it. The Workshop's window-level shortcuts
 * (Enter approves, x rejects, c toggles chat, Escape closes) must then do
 * nothing: those keys belong to the dialog on top. Without this, Enter on
 * the report dialog's "Send report" approved the question instead.
 *
 * `root` is the Workshop's outermost element (the popup overlay, which is
 * itself an aria-modal dialog, or the page wrapper); `dialogs` is every
 * open `[aria-modal="true"]` in the document. A dialog inside the
 * Workshop, or the Workshop itself, doesn't count. With no root mounted,
 * any open dialog counts.
 */
export function dialogAboveWorkshop<T>(root: (T & Containing<T>) | null, dialogs: Iterable<T>): boolean {
  for (const d of dialogs) {
    if (!root || !root.contains(d)) return true;
  }
  return false;
}

/** The part of a DOM element the key decision reads. */
export interface KeyNode<T> extends Containing<T> {
  tagName: string;
  closest(selector: string): unknown;
}

/** A keydown, as the Workshop's window handler sees it. */
export interface WorkshopKeyEvent<T> {
  key: string;
  /** Something already handled it (Modal marks the Escape it consumes). */
  defaultPrevented: boolean;
  /** The focused element (or document.body when nothing is). */
  target: T & KeyNode<T>;
  body: T;
  /** The Workshop's outermost element. */
  root: (T & Containing<T>) | null;
  /** The solution steps list. */
  steps: (T & Containing<T>) | null;
  /** Every open `[aria-modal="true"]`. */
  dialogs: Iterable<T>;
}

const ACTIVATE = ["Enter", " "];
const ARROWS = ["ArrowUp", "ArrowDown"];

/**
 * Should the Workshop's window-level shortcuts handle this key? The whole
 * decision lives here so the handler is one call. False when the key
 * belongs to something else:
 * - something already handled it (defaultPrevented): Modal's Escape runs
 *   first, on document, and by the time the window sees it the dialog may
 *   already be gone, so "is a dialog open?" alone let one Escape close
 *   both the report dialog and the Workshop;
 * - a dialog stacked above the Workshop (its Enter sends, its Escape
 *   closes only itself);
 * - a text field;
 * - Enter/Space on a focused control that Enter must press:
 *   - anything outside the Workshop (the sidebar's "Report a problem",
 *     which gets focus back when its dialog closes);
 *   - a steps-list button, a click-to-edit field, or a control that
 *     handles its own keys (`data-own-keys`: the method-tag chips, which
 *     take every key but Escape);
 *   - a header button (the report flag, ✕), where Enter used to approve,
 *     including the next Enter after the report dialog hands focus back.
 * - ↑↓ inside the steps list, which mustn't collapse it.
 * Footer buttons are deliberately not exempt: they keep focus after a
 * mouse click, and Enter there must still approve. So does Enter with
 * nothing focused (target is body).
 */
export function isWorkshopShortcut<T>(e: WorkshopKeyEvent<T>): boolean {
  if (e.defaultPrevented) return false;
  if (dialogAboveWorkshop(e.root, e.dialogs)) return false;
  const t = e.target;
  if (t.tagName === "INPUT" || t.tagName === "TEXTAREA") return false;
  const inSteps = e.steps?.contains(t) ?? false;
  // A control that handles its own keys (the method-tag chips) takes
  // every key but Escape: "a" on a chip never approves, and Escape still
  // closes the Workshop.
  if (e.key !== "Escape" && t.closest("[data-own-keys]") !== null) return false;
  if (ACTIVATE.includes(e.key)) {
    const outside = t !== e.body && !(e.root?.contains(t) ?? false);
    if (outside || inSteps) return false;
    if (t.closest("[data-click-to-edit]") !== null) return false;
    if (t.closest("[data-workshop-header]") !== null) return false;
  }
  if (ARROWS.includes(e.key) && inSteps) return false;
  return true;
}
