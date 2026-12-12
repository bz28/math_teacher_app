"use client";

import { useId, useState } from "react";
import type { GenerationParams } from "@/lib/api";
import {
  ANSWER_CHIPS_MORE,
  ANSWER_CHIPS_PRIMARY,
  answerHint,
  answerMoreOpenInitially,
  type AnswerChip,
} from "./generation-params-options";

/**
 * "Answers": how final answers come out, as a row of chips in plain
 * sight under "How many?". It writes the same `answer_form` param the
 * Customize dropdown used to, so the request, the backend and the
 * localStorage memory (hydrated by GenerationParamsCustomize, which
 * every parent of this row also renders) are unchanged.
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
  const value = params.answer_form;
  // Open when the teacher clicks More, or when the current choice lives
  // behind it (a remembered Radical form must not be hidden).
  const [moreClicked, setMoreClicked] = useState(false);
  const moreOpen = moreClicked || answerMoreOpenInitially(value);

  const pick = (v: string) =>
    onChange({ ...params, answer_form: v } as GenerationParams);

  const chipButton = (c: AnswerChip) => (
    <button
      key={c.value}
      type="button"
      onClick={() => pick(c.value)}
      disabled={disabled}
      aria-pressed={value === c.value}
      className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${
        value === c.value
          ? "bg-primary text-white"
          : "bg-bg-subtle text-text-primary hover:bg-bg-base"
      } disabled:opacity-50`}
    >
      {c.label}
    </button>
  );

  return (
    <div>
      <p id={labelId} className="block text-sm font-bold text-text-primary">
        {label}
      </p>
      <div
        role="group"
        aria-labelledby={labelId}
        className="mt-2 flex flex-wrap items-center gap-2"
      >
        {ANSWER_CHIPS_PRIMARY.map(chipButton)}
        {moreOpen ? (
          ANSWER_CHIPS_MORE.map(chipButton)
        ) : (
          <button
            type="button"
            onClick={() => setMoreClicked(true)}
            disabled={disabled}
            aria-expanded={false}
            className="rounded-full px-2 py-1 text-xs font-semibold text-text-muted underline-offset-2 hover:text-text-primary hover:underline disabled:opacity-50"
          >
            More forms
          </button>
        )}
      </div>
      <p className="mt-1.5 text-[11px] text-text-muted" aria-live="polite">
        {answerHint(value)}
      </p>
    </div>
  );
}
