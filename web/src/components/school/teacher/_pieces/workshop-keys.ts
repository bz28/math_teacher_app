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
