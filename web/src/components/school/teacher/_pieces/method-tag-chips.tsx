"use client";

import { useEffect, useId, useRef, useState } from "react";
import type { MethodTag, MethodTagType } from "@/lib/api";
import {
  METHOD_TAG_HINT,
  METHOD_TAG_LABEL,
  addableTypes,
  methodTagText,
  newMethodTag,
  shownPhrase,
  tagsForSave,
} from "@/lib/method-tags";

type TagIn = Pick<MethodTag, "type" | "phrase">;

const CHIP =
  "inline-flex h-6 max-w-full items-center gap-1 rounded-[--radius-pill] border border-border-light bg-bg-subtle pl-2 text-[11.5px] leading-none";

/**
 * The chips under a question: how it must be answered. Its method tags
 * (Without solving, Required method, Exact form, Show or prove), each
 * with the question's own words, and the "Requires a drawing" flag in
 * the same row. The drawing chip is bound to `requires_drawing` and its
 * own save path: it is not a tag.
 *
 * Every change saves the whole tag list at once. Not lock-gated: like
 * the drawing flag, the tags are an answer requirement, so a teacher
 * can fix them on a published homework. They apply to grading from
 * then on; existing grades change only with Regrade.
 */
export function MethodTagChips({
  tags,
  requiresDrawing,
  onSaveTags,
  onSetDrawing,
  disabled = false,
  note,
  label,
  emptyLabel = "+ Add how it must be answered",
}: {
  tags: MethodTag[];
  requiresDrawing: boolean;
  /** Save the whole list; rejects with the error to show. */
  onSaveTags: (next: { type: MethodTagType; phrase: string }[]) => Promise<void>;
  /** Flip `requires_drawing`. Absent = the drawing chip is shown, not edited. */
  onSetDrawing?: (next: boolean) => Promise<void>;
  disabled?: boolean;
  /** A line under the row, always shown (the Workshop's). Without one,
   *  a line appears only after a change, saying what it does. */
  note?: string | null;
  /** Names the row for screen readers ("problem 3"). */
  label?: string;
  /** "+ Add" when there's nothing yet. */
  emptyLabel?: string;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [changed, setChanged] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  // Where focus goes once a change has saved. The button that had it
  // (a chip's ×, a menu item) is gone, and "+ Add" stays disabled until
  // the re-render, so focus waits for `saving` to clear: "+ Add" if it
  // is still offered, else the row. Never <body>, where the Workshop's
  // Enter approves the question.
  const [refocus, setRefocus] = useState(false);
  const addRef = useRef<HTMLButtonElement>(null);
  const rowRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (saving || !refocus) return;
    setRefocus(false);
    // Only when focus has nowhere to be: the teacher may have clicked or
    // typed somewhere else while the save was in flight.
    const at = document.activeElement;
    if (at && at !== document.body && !rowRef.current?.contains(at)) return;
    (addRef.current ?? rowRef.current)?.focus();
  }, [saving, refocus]);

  const save = async (fn: () => Promise<void>) => {
    setSaving(true);
    setError(null);
    try {
      await fn();
      setChanged(true);
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t save");
      return false;
    } finally {
      setSaving(false);
    }
  };

  const saveTags = (next: TagIn[]) => save(() => onSaveTags(tagsForSave(next)));
  // Refocus whether or not the save worked: the busy row disables the
  // focused ×, which drops focus to the page either way (the effect leaves
  // it alone if the teacher has moved it somewhere real).
  const remove = (i: number) => {
    setRefocus(true);
    void saveTags(tags.filter((_, j) => j !== i));
  };
  const add = async (tag: TagIn) => {
    const ok = await saveTags([...tags, tag]);
    if (ok) {
      setMenuOpen(false);
      setRefocus(true);
    }
    return ok;
  };
  const setDrawing = async (next: boolean) => {
    if (!onSetDrawing) return;
    const ok = await save(() => onSetDrawing(next));
    if (ok) setMenuOpen(false);
    // Removing the chip from its × (no menu open) loses focus the same way.
    if (ok || !next) setRefocus(true);
  };

  const offered = addableTypes(tags);
  const canAddDrawing = !!onSetDrawing && !requiresDrawing;
  const busy = disabled || saving;
  const empty = tags.length === 0 && !requiresDrawing;
  const footnote =
    error ??
    note ??
    (changed
      ? "Saved for this question. Grading uses it from now on — existing grades change only if you regrade."
      : null);

  return (
    // Enter/Space here press these buttons, never a page shortcut
    // (the Workshop's Enter approves; workshop-keys.ts).
    <div data-own-keys ref={rowRef} tabIndex={-1} className="focus:outline-none">
      <ul
        aria-label={label ? `How ${label} must be answered` : "How it must be answered"}
        className="flex flex-wrap items-center gap-1.5"
      >
        {tags.map((t, i) => (
          <li
            key={`${t.type}-${i}`}
            className={CHIP}
            title={t.source === "teacher" ? "Added by you" : "Found in the question text"}
          >
            <span className="truncate">
              <span className="font-semibold text-text-primary">{METHOD_TAG_LABEL[t.type]}</span>
              {shownPhrase(t) && (
                <span className="text-text-secondary"> &ldquo;{shownPhrase(t)}&rdquo;</span>
              )}
              <span className="sr-only">
                {t.source === "teacher" ? ", added by you" : ", found in the question text"}
              </span>
            </span>
            <RemoveButton
              label={`Remove ${methodTagText(t)}`}
              disabled={busy}
              onClick={() => remove(i)}
            />
          </li>
        ))}
        {requiresDrawing && (
          <li className={`${CHIP}${onSetDrawing ? "" : " pr-2"}`} title="The student’s graph, sketch or table is checked and graded">
            <span className="font-semibold text-text-primary">Requires a drawing</span>
            {onSetDrawing && (
              <RemoveButton
                label="Remove Requires a drawing"
                disabled={busy}
                onClick={() => void setDrawing(false)}
              />
            )}
          </li>
        )}
        {(offered.length > 0 || canAddDrawing) && (
          <li className="relative">
            <button
              ref={addRef}
              type="button"
              disabled={busy}
              onClick={() => setMenuOpen((o) => !o)}
              aria-expanded={menuOpen}
              aria-haspopup="dialog"
              className="inline-flex h-6 items-center rounded-[--radius-pill] border border-dashed border-border px-2 text-[11.5px] font-semibold text-text-secondary hover:border-primary/50 hover:text-primary focus:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50"
            >
              {empty ? emptyLabel : "+ Add"}
            </button>
            {menuOpen && (
              <AddMenu
                types={offered}
                offerDrawing={canAddDrawing}
                saving={saving}
                onAdd={add}
                onAddDrawing={() => void setDrawing(true)}
                onClose={(refocusAdd) => {
                  setMenuOpen(false);
                  if (refocusAdd) addRef.current?.focus();
                }}
              />
            )}
          </li>
        )}
        {saving && <li className="text-[11px] text-text-muted" role="status">Saving…</li>}
      </ul>
      {footnote && (
        <p
          role={error ? "alert" : changed ? "status" : undefined}
          className={`mt-1.5 text-[11px] leading-snug ${
            error ? "text-[color:var(--color-error)]" : "text-text-muted"
          }`}
        >
          {footnote}
        </p>
      )}
    </div>
  );
}

function RemoveButton({
  label,
  disabled,
  onClick,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title="Remove"
      disabled={disabled}
      onClick={onClick}
      className="mr-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[13px] leading-none text-text-muted hover:bg-border-light hover:text-text-primary focus:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50"
    >
      <span aria-hidden>×</span>
    </button>
  );
}

/** "+ Add": the types the question doesn't have yet, and the drawing
 *  flag. Required method asks for the question's wording first. */
function AddMenu({
  types,
  offerDrawing,
  saving,
  onAdd,
  onAddDrawing,
  onClose,
}: {
  types: MethodTagType[];
  offerDrawing: boolean;
  saving: boolean;
  onAdd: (tag: TagIn) => Promise<boolean>;
  onAddDrawing: () => void;
  /** `true` hands focus back to "+ Add" (Escape); a click or Tab away keeps it where it went. */
  onClose: (refocusAdd: boolean) => void;
}) {
  const phraseId = useId();
  const [asking, setAsking] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [phraseError, setPhraseError] = useState<string | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const firstRef = useRef<HTMLButtonElement>(null);

  // The parent's onClose is a fresh function each render; read the
  // latest through a ref so the listener (and the first focus) is set
  // up once, not on every parent render.
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  });
  useEffect(() => {
    firstRef.current?.focus();
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) closeRef.current(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  const submitPhrase = () => {
    const tag = newMethodTag("required_method", phrase);
    if (!tag) return setPhraseError("Type the method as the question says it.");
    setPhraseError(null);
    void onAdd(tag);
  };

  return (
    <div
      ref={boxRef}
      role="dialog"
      aria-label="Add how it must be answered"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onClose(true);
        }
      }}
      // Tabbing out of the menu closes it, as a click outside does.
      onBlur={(e) => {
        const next = e.relatedTarget as Node | null;
        if (next && !boxRef.current?.contains(next)) onClose(false);
      }}
      className="absolute left-0 top-7 z-30 w-72 rounded-[--radius-md] border border-border-light bg-surface p-1.5 shadow-lg"
    >
      {asking ? (
        <form
          className="p-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            submitPhrase();
          }}
        >
          <label htmlFor={phraseId} className="text-xs font-semibold text-text-primary">
            Required method
          </label>
          <p className="mt-0.5 text-[11px] leading-snug text-text-muted">
            The method, in the question&apos;s words.
          </p>
          <input
            id={phraseId}
            autoFocus
            type="text"
            value={phrase}
            maxLength={120}
            onChange={(e) => setPhrase(e.target.value)}
            placeholder="e.g. by elimination"
            className="mt-2 w-full rounded-[--radius-sm] border border-border-light bg-bg-base px-2.5 py-1.5 text-sm text-text-primary placeholder:text-text-muted focus:border-primary focus:outline-none"
          />
          {phraseError && (
            <p className="mt-1 text-[11px] text-[color:var(--color-error)]">{phraseError}</p>
          )}
          <div className="mt-2 flex items-center justify-end gap-1.5">
            <button
              type="button"
              onClick={() => setAsking(false)}
              className="min-h-8 rounded-[--radius-sm] px-2.5 text-xs font-semibold text-text-secondary hover:text-text-primary"
            >
              Back
            </button>
            <button
              type="submit"
              disabled={saving}
              className="min-h-8 rounded-[--radius-sm] bg-primary px-3 text-xs font-bold text-white hover:bg-primary-dark disabled:opacity-50"
            >
              Add
            </button>
          </div>
        </form>
      ) : (
        <ul>
          {types.map((t, i) => (
            <li key={t}>
              <button
                ref={i === 0 ? firstRef : undefined}
                type="button"
                disabled={saving}
                onClick={() => {
                  if (t === "required_method") setAsking(true);
                  else {
                    const tag = newMethodTag(t);
                    if (tag) void onAdd(tag);
                  }
                }}
                className="flex w-full flex-col items-start rounded-[--radius-sm] px-2.5 py-1.5 text-left hover:bg-bg-subtle focus:bg-bg-subtle focus:outline-none disabled:opacity-50"
              >
                <span className="text-xs font-semibold text-text-primary">
                  {METHOD_TAG_LABEL[t]}
                  {t === "required_method" && <span className="font-normal text-text-muted"> …</span>}
                </span>
                <span className="text-[11px] leading-snug text-text-muted">{METHOD_TAG_HINT[t]}</span>
              </button>
            </li>
          ))}
          {offerDrawing && (
            <li className={types.length ? "mt-1 border-t border-border-light pt-1" : ""}>
              <button
                ref={types.length === 0 ? firstRef : undefined}
                type="button"
                disabled={saving}
                onClick={onAddDrawing}
                className="flex w-full flex-col items-start rounded-[--radius-sm] px-2.5 py-1.5 text-left hover:bg-bg-subtle focus:bg-bg-subtle focus:outline-none disabled:opacity-50"
              >
                <span className="text-xs font-semibold text-text-primary">Requires a drawing</span>
                <span className="text-[11px] leading-snug text-text-muted">
                  The graph, sketch or table is checked and graded
                </span>
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
