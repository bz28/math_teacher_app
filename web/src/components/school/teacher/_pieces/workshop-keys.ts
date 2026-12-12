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

/** Where a keydown landed, as the Workshop's handler reads it off the event. */
export interface WorkshopKey {
  key: string;
  /** The focused element's tagName ("BUTTON", "INPUT", …). */
  tagName: string;
  /** A dialog that isn't the Workshop's own is open (dialogAboveWorkshop). */
  dialogAbove: boolean;
  /** Focus is inside the solution steps list. */
  inSteps: boolean;
  /** Focus is on a click-to-edit field (`[data-click-to-edit]`). */
  inEditable: boolean;
  /** Focus is on a header control (`[data-workshop-header]`): the report flag or ✕. */
  inHeader: boolean;
}

const ACTIVATE = ["Enter", " "];
const ARROWS = ["ArrowUp", "ArrowDown"];

/**
 * Should the Workshop's window-level shortcuts handle this key? False when
 * the key belongs to something else:
 * - a dialog stacked above the Workshop (its Enter sends, its Escape
 *   closes only itself);
 * - a text field;
 * - Enter/Space on a focused control that Enter must press: a steps-list
 *   button, a click-to-edit field, or a header button (the report flag,
 *   ✕). Without the header case, Enter on the flag — or the next Enter
 *   after the report dialog closes and hands focus back to the flag —
 *   approved the question instead.
 * - ↑↓ inside the steps list, which mustn't collapse it.
 * Footer buttons are deliberately not exempt: they keep focus after a
 * mouse click, and Enter there must still approve.
 */
export function isWorkshopShortcut(k: WorkshopKey): boolean {
  if (k.dialogAbove) return false;
  if (k.tagName === "INPUT" || k.tagName === "TEXTAREA") return false;
  if (ACTIVATE.includes(k.key) && (k.inSteps || k.inEditable || k.inHeader)) return false;
  if (ARROWS.includes(k.key) && k.inSteps) return false;
  return true;
}
