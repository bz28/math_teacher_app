"use client";

import { useRef, useState } from "react";
import { teacher, type MethodCosts } from "@/lib/api";
import { parsePercent } from "@/lib/method-tags";
import {
  InlineSavedHint,
  type SaveState,
} from "@/components/school/teacher/_pieces/inline-saved-hint";

type CostField = keyof MethodCosts;

const ROWS: { field: CostField; when: string; covers: string; before: string }[] = [
  {
    field: "ignored_method_cap",
    when: "Ignores a required method",
    covers: "Questions marked Without solving, Required method, or Show or prove.",
    before: "Cap the problem at",
  },
  {
    field: "wrong_form_deduct",
    when: "Answer not in the required form",
    covers: "Questions marked Exact form.",
    before: "Take off",
  },
];

/**
 * Class settings → Grading rubric → "When a question says how to answer
 * it": what breaking a question's method tag costs on this class. The AI
 * reports whether the work followed each tag; these numbers price it, so
 * the same mistake costs the same on every homework. Saves on blur.
 */
export function MethodCostsSection({
  courseId,
  costs,
  onSaved,
}: {
  courseId: string;
  costs: MethodCosts;
  onSaved: (costs: MethodCosts) => void;
}) {
  // null = show the saved value; a string = the teacher is typing.
  const [drafts, setDrafts] = useState<Record<CostField, string | null>>({
    ignored_method_cap: null,
    wrong_form_deduct: null,
  });
  const [errors, setErrors] = useState<Record<CostField, string | null>>({
    ignored_method_cap: null,
    wrong_form_deduct: null,
  });
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [saveError, setSaveError] = useState<string | null>(null);
  // Saves run one at a time, each sending both numbers as wanted when it
  // goes out, so a second edit in flight can't be undone by the first.
  const confirmed = useRef(costs);
  const wanted = useRef(costs);
  const queue = useRef<Promise<void>>(Promise.resolve());
  // Fields whose last save failed: another field's success doesn't make
  // the section read "Saved" while one still shows an unsaved number.
  const failed = useRef(new Map<CostField, string>());
  // The card's state once a save settles: an error while any field's last
  // save failed (its message), else "Saved".
  const settle = () => {
    const firstError = failed.current.values().next().value;
    setSaveState(firstError === undefined ? "saved" : "error");
    setSaveError(firstError ?? null);
  };

  const commit = (f: CostField) => {
    const draft = drafts[f];
    if (draft === null) return;
    const n = parsePercent(draft);
    if (n === null) {
      setErrors((e) => ({ ...e, [f]: "A whole number from 0 to 100." }));
      return;
    }
    setErrors((e) => ({ ...e, [f]: null }));
    if (n === wanted.current[f]) {
      setDrafts((d) => ({ ...d, [f]: null }));
      // Typed back to the saved value: nothing of this field is unsaved.
      if (failed.current.delete(f)) settle();
      return;
    }
    wanted.current = { ...wanted.current, [f]: n };
    queue.current = queue.current.then(async () => {
      setSaveState("saving");
      setSaveError(null);
      try {
        const res = await teacher.updateCourseMethodCosts(courseId, { ...wanted.current });
        confirmed.current = res.method_costs;
        onSaved(res.method_costs);
        setDrafts((d) => ({ ...d, [f]: null }));
        failed.current.delete(f);
        settle();
      } catch (e: unknown) {
        // Only this field goes back: another field's edit still queued
        // keeps its value, and its own save reports its own result.
        wanted.current = { ...wanted.current, [f]: confirmed.current[f] };
        failed.current.set(f, e instanceof Error ? e.message : "Couldn't save");
        settle();
      }
    });
  };

  return (
    <section
      aria-labelledby="method-costs-heading"
      className="mt-4 rounded-[--radius-md] border border-border-light bg-surface p-5"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3
          id="method-costs-heading"
          className="text-[11px] font-semibold uppercase tracking-[0.18em] text-[color:var(--color-text-secondary)]"
        >
          When a question says how to answer it
        </h3>
        <InlineSavedHint state={saveState} errorMessage={saveError} />
      </div>
      <p className="mt-1 text-sm leading-relaxed text-text-secondary">
        The AI checks whether the work followed it. Breaking it costs the same on every homework,
        and the line shows on the review page.
      </p>
      <ul className="mt-3 divide-y divide-border-light">
        {ROWS.map(({ field, when, covers, before }) => {
          const id = `method-cost-${field}`;
          return (
            <li key={field} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-4">
              <div className="min-w-0 flex-1">
                <label htmlFor={id} className="text-sm font-semibold text-text-primary">
                  {when}
                </label>
                <p className="text-xs text-text-muted">{covers}</p>
              </div>
              <div className="shrink-0">
                <div className="flex items-center gap-2 text-sm text-text-secondary">
                  <span aria-hidden>{before}</span>
                  <span className="relative">
                    <input
                      id={id}
                      type="text"
                      inputMode="numeric"
                      aria-label={`${when}: ${before.toLowerCase()} (percent)`}
                      aria-invalid={errors[field] ? true : undefined}
                      value={drafts[field] ?? String(costs[field])}
                      onChange={(e) => setDrafts((d) => ({ ...d, [field]: e.target.value }))}
                      onBlur={() => commit(field)}
                      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                      className="w-16 rounded-[--radius-md] border border-border-light bg-bg-base py-1.5 pl-2.5 pr-6 text-right font-mono text-sm font-semibold text-text-primary tabular-nums focus:border-primary focus:outline-none aria-[invalid]:border-[color:var(--color-error)]"
                    />
                    <span aria-hidden className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-xs text-text-muted">
                      %
                    </span>
                  </span>
                </div>
                {errors[field] && (
                  <p className="mt-1 text-right text-xs text-[color:var(--color-error)]">{errors[field]}</p>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
