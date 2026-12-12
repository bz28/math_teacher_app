"use client";

import { useId, useRef, useState, type KeyboardEvent } from "react";
import type { GenerationParams } from "@/lib/api";
import {
  ANSWER_CHIPS_PRIMARY,
  answerHint,
  answerMoreOpenInitially,
  radioKeyTarget,
  visibleAnswerChips,
} from "./generation-params-options";

/**
 * "Answers": how final answers come out, as a single-choice row of chips
 * in plain sight under "How many?". It writes the same `answer_form`
 * param the Customize dropdown used to, so the request, the backend and
 * the saved-in-browser memory (loaded by the parent's
 * `useGenerationParams`) are unchanged.
 *
 * A real radio group: one Tab stop (the checked chip), arrow keys move
 * and select, Home/End jump to the ends. "More forms" is a separate
 * toggle that stays mounted with a true aria-expanded; opening it moves
 * focus to the first chip it revealed.
 */
export function GenerationAnswersRow({
  params,
  onChange,
  disabled,
  label = "Answers",
}: {
  params: GenerationParams;
  onChange: (next: GenerationParams) => void;
  disabled?: boolean;
  label?: string;
}) {
  const labelId = useId();
  const groupId = useId();
  const value = params.answer_form;
  const [moreClicked, setMoreClicked] = useState(false);
  // The current choice lives behind More: the set stays open and the
  // toggle can't hide it.
  const moreForced = answerMoreOpenInitially(value);
  const moreOpen = moreClicked || moreForced;
  const chips = visibleAnswerChips(value, moreClicked);
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  const pick = (v: string) => {
    // Picking while the extra forms show keeps them showing, so moving
    // from Radical form to Exact doesn't make the row jump.
    if (moreOpen) setMoreClicked(true);
    onChange({ ...params, answer_form: v } as GenerationParams);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const target = radioKeyTarget(e.key, index, chips.length);
    if (target === null) return;
    e.preventDefault();
    pick(chips[target].value);
    refs.current[target]?.focus();
  };

  const toggleMore = () => {
    if (moreOpen) {
      setMoreClicked(false);
      return;
    }
    setMoreClicked(true);
    // Focus the first chip the toggle revealed, once it has rendered.
    const first = ANSWER_CHIPS_PRIMARY.length;
    requestAnimationFrame(() => refs.current[first]?.focus());
  };

  // A remembered value the chips don't offer can't happen (saved values
  // are checked on load), but keep one Tab stop regardless.
  const checkedIndex = Math.max(
    0,
    chips.findIndex((c) => c.value === value),
  );

  return (
    <div>
      <p id={labelId} className="block text-sm font-bold text-text-primary">
        {label}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <div
          id={groupId}
          role="radiogroup"
          aria-labelledby={labelId}
          className="contents"
        >
          {chips.map((c, i) => {
            const checked = value === c.value;
            return (
              <button
                key={c.value}
                ref={(el) => {
                  refs.current[i] = el;
                }}
                type="button"
                role="radio"
                aria-checked={checked}
                tabIndex={i === checkedIndex ? 0 : -1}
                onClick={() => pick(c.value)}
                onKeyDown={(e) => onKeyDown(e, i)}
                disabled={disabled}
                className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 ${
                  checked
                    ? "bg-primary text-white"
                    : "bg-bg-subtle text-text-primary hover:bg-bg-base"
                } disabled:opacity-50`}
              >
                {c.label}
              </button>
            );
          })}
        </div>
        {!moreForced && (
          <button
            type="button"
            onClick={toggleMore}
            disabled={disabled}
            aria-expanded={moreOpen}
            aria-controls={groupId}
            className="rounded-full px-2 py-1 text-xs font-semibold text-text-muted underline-offset-2 hover:text-text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50"
          >
            {moreOpen ? "Fewer forms" : "More forms"}
          </button>
        )}
      </div>
      <p className="mt-1.5 text-[11px] text-text-muted" aria-live="polite">
        {answerHint(value)}
      </p>
    </div>
  );
}
