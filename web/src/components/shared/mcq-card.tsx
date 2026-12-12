"use client";

import { Button, Card } from "@/components/ui";
import { MathText } from "@/components/shared/math-text";
import { sanitizeSvg } from "@/lib/sanitize-svg";
import { cn } from "@/lib/utils";

interface Props {
  /** Math-rendered question text (LaTeX or plain). */
  question: string;
  /** Already-shuffled multiple-choice options. Caller controls order. */
  choices: string[];
  /** Index of the chosen option in `choices`, or null if not yet picked. */
  selectedChoice: number | null;
  /** Caller-owned feedback state. Drives the result box + advance button. */
  feedback: "correct" | "wrong" | null;
  /** Caller's "request in flight" flag — disables MCQ buttons during the
   *  brief score request. */
  isThinking?: boolean;
  /** Fired when the kid taps an MCQ option. Caller decides what to do
   *  (score it, set feedback, etc). */
  onSelectChoice: (choice: string) => void;
  /** Fired when the kid clicks the inline advance button. When omitted
   *  (or `advanceLabel` is omitted), no inline advance button is
   *  rendered — the caller is using an external footer instead. */
  onAdvance?: () => void;
  /** Caller-supplied label for the inline advance button. Personal uses
   *  "Next Problem" or "See Results"; school omits this and uses an
   *  external footer with its own next/done buttons. */
  advanceLabel?: string;
  /** When true, MCQ buttons are disabled regardless of feedback. Used
   *  by school's one-shot mode (no retry after wrong) — caller flips
   *  this on as soon as a choice is picked. Personal leaves it false
   *  so the kid can retry until correct. */
  disableChoices?: boolean;
  /** When provided AND feedback === "wrong", revealed inside the
   *  wrong-feedback box ("The correct answer was X"). School uses
   *  this for its one-shot reveal; personal omits it because retry
   *  is the intended path. */
  correctAnswer?: string;
  /** Optional content rendered below the MCQ buttons but inside the
   *  card. Personal uses this for the "Skip this problem" link;
   *  school uses it for nothing (footer lives outside the card). */
  belowChoices?: React.ReactNode;
  /** Shown inside the "try again" box while a retry is open (wrong, no
   *  answer revealed). School uses it to offer the first step of the
   *  worked solution: a nudge, never the answer. */
  retryHint?: React.ReactNode;
}

/**
 * The shared MCQ rendering primitive. Owns the Card + question text +
 * MCQ buttons + correct/wrong feedback boxes. Pure render — all state
 * (current question, feedback, selection) is owned by the parent.
 *
 * Used by:
 * - personal /practice page
 * - school student practice runner
 *
 * Both surfaces feed it from their own state; the visual is identical.
 */
export function MCQCard({
  question,
  choices,
  selectedChoice,
  feedback,
  isThinking,
  onSelectChoice,
  onAdvance,
  advanceLabel,
  disableChoices,
  correctAnswer,
  belowChoices,
  retryHint,
}: Props) {
  const showInlineAdvance = onAdvance && advanceLabel;

  // Feedback sits BELOW the choices, so answering never moves them: a
  // student retrying on a phone taps where the choices were, and a
  // banner pushed in above them used to shift the target under the tap.
  return (
    <Card variant="elevated" className="space-y-4">
      <div className="text-base font-medium text-text-primary">
        <MathText text={question} />
      </div>

      {choices.length > 0 ? (
        <div className="space-y-2">
          {choices.map((choice, i) => {
            const isSelected = selectedChoice === i;
            const isWrong = isSelected && feedback === "wrong";
            const isCorrectChoice =
              (isSelected && feedback === "correct")
              || (feedback !== null
                && correctAnswer !== undefined
                && choice.trim() === correctAnswer.trim());
            const isSvg = choice.trim().startsWith("<svg");
            const buttonDisabled = isThinking || disableChoices || feedback === "correct";

            return (
              <button
                key={i}
                onClick={() => onSelectChoice(choice)}
                disabled={buttonDisabled}
                className={cn(
                  "flex w-full items-center gap-3 rounded-[--radius-md] border px-4 py-3 text-left text-sm font-medium transition-colors",
                  isWrong && "border-error bg-error-light text-error",
                  isCorrectChoice && !isWrong && "border-success-border bg-success-light",
                  // Neutral hover: a green tint read as "this one's
                  // right" next to a red ✗. Tailwind v4's hover: only
                  // applies on devices that hover, so taps don't stick.
                  !isWrong && !isCorrectChoice && "border-border bg-surface text-text-primary enabled:hover:border-text-muted enabled:hover:bg-surface-hover",
                  isThinking && !isSelected && "opacity-50",
                  (disableChoices || feedback === "correct") && !isSelected && !isCorrectChoice && "opacity-60",
                )}
              >
                <span
                  className={cn(
                    "flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full text-xs font-bold",
                    isWrong && "bg-error text-white",
                    isCorrectChoice && !isWrong && "bg-success text-white",
                    !isWrong && !isCorrectChoice && "bg-input-bg text-text-secondary",
                  )}
                >
                  {isWrong ? "\u2717" : isCorrectChoice ? "\u2713" : String.fromCharCode(65 + i)}
                </span>
                {isSvg ? (
                  <div
                    className="rounded bg-white p-2"
                    dangerouslySetInnerHTML={{
                      __html: sanitizeSvg(choice),
                    }}
                  />
                ) : (
                  <MathText text={choice} />
                )}
              </button>
            );
          })}
        </div>
      ) : (
        <p className="text-sm text-text-muted">Loading choices...</p>
      )}

      {feedback === "correct" && (
        <div className="space-y-3">
          <div
            role="status"
            className="rounded-[--radius-md] border border-success-border bg-success-light p-3"
          >
            <p className="text-sm font-medium">Correct!</p>
          </div>
          {showInlineAdvance && (
            <Button variant="secondary" size="sm" onClick={onAdvance}>
              {advanceLabel}
            </Button>
          )}
        </div>
      )}

      {feedback === "wrong" && (
        <div
          role="status"
          className="rounded-[--radius-md] border border-error-border bg-error-light p-3 text-sm font-medium"
        >
          {correctAnswer ? (
            <>
              Not quite. The correct answer was{" "}
              <span className="font-bold">
                <MathText text={correctAnswer} />
              </span>
              .
            </>
          ) : (
            <>
              Not quite, try again!
              {retryHint}
            </>
          )}
        </div>
      )}

      {feedback !== "correct" && belowChoices}
    </Card>
  );
}
