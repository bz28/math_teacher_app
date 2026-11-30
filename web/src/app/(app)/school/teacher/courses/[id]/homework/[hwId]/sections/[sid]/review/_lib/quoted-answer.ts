import type {
  IntegrityActivityReason,
  TeacherIntegrityDetail,
  TeacherIntegrityTranscriptTurn,
} from "@/lib/api";

type Detail = Pick<TeacherIntegrityDetail, "transcript" | "activity_summary">;
type LeadDetail = Detail & Pick<TeacherIntegrityDetail, "overall_summary">;

/** What an open check's card leads with under the verdict: the AI's
 *  stored summary of the conversation, or — when the check has none —
 *  the student's last answer, as before. */
export type CardLead =
  | { kind: "summary"; text: string }
  | { kind: "answer"; quote: QuotedAnswer };

export type QuotedAnswer = {
  /** The AI question this answer replied to, so a terse "idk" reads in
   *  context. Null when no AI turn came before it. */
  question: string | null;
  turn: TeacherIntegrityTranscriptTurn;
  /** Why the activity rollup marked this answer (a paste, a tab-out);
   *  empty when it didn't. Shown on the quote, since the evidence
   *  disclosure leaves this turn out rather than repeat it. */
  reasons: IntegrityActivityReason[];
};

export type FlaggedTurn = {
  turn: TeacherIntegrityTranscriptTurn;
  reasons: IntegrityActivityReason[];
};

// A marked ordinal without telemetry is skipped: the reason copy is
// computed from it and would read "pasted 0 chars".
function markedReasons(d: Detail): Map<number, IntegrityActivityReason[]> {
  const out = new Map<number, IntegrityActivityReason[]>();
  for (const n of d.activity_summary?.notable_turns ?? []) {
    if (n.reasons.length > 0) out.set(n.ordinal, n.reasons);
  }
  for (const t of d.transcript) {
    if (out.has(t.ordinal) && (t.role !== "student" || !t.telemetry)) {
      out.delete(t.ordinal);
    }
  }
  return out;
}

function answers(d: Detail): TeacherIntegrityTranscriptTurn[] {
  return d.transcript.filter(
    (t) => t.role === "student" && t.content.trim() !== "",
  );
}

/** The student's last answer, which the integrity card quotes, with the
 *  AI question it replied to. Null when the student never answered.
 *  Reads only the detail the card already has — no fetch. */
export function quotedAnswer(d: Detail): QuotedAnswer | null {
  const all = answers(d);
  if (all.length === 0) return null;
  const turn = all[all.length - 1];
  const question =
    d.transcript
      .filter((t) => t.role === "agent" && t.ordinal < turn.ordinal)
      .at(-1)?.content ?? null;
  return { question, turn, reasons: markedReasons(d).get(turn.ordinal) ?? [] };
}

/** The card's lead for an open check. `useSummary` is false where the
 *  stored summary is known stale (the unfinished state writes its own
 *  copy). No new AI call: the summary is the one the check stored. */
export function cardLead(d: LeadDetail, useSummary: boolean): CardLead | null {
  const text = d.overall_summary?.trim();
  if (useSummary && text) return { kind: "summary", text };
  const quote = quotedAnswer(d);
  return quote ? { kind: "answer", quote } : null;
}

/** The answers the activity rollup marked (a paste, a long tab-out), in
 *  conversation order — the evidence behind an activity flag, which the
 *  card shows collapsed. Leaves out the last answer only when the card
 *  quotes it (with its reasons); under a summary lead it's evidence
 *  like any other. */
export function flaggedTurns(d: Detail, lead: CardLead | null): FlaggedTurn[] {
  const marked = markedReasons(d);
  const all = answers(d);
  const shown = lead?.kind === "answer" ? all.slice(0, -1) : all;
  return shown.flatMap((turn) => {
    const reasons = marked.get(turn.ordinal);
    return reasons ? [{ turn, reasons }] : [];
  });
}
