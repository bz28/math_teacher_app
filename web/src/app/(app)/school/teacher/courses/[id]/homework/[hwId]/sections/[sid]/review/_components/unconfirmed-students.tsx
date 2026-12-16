"use client";

import { useState } from "react";
import { teacher, type NudgeResult } from "@/lib/api";
import { formatRelativeDate } from "@/lib/utils";
import type { RosterEntry } from "../_lib/types";

// The server allows one reminder per student per 12 hours, automatic
// or a nudge; the button hides inside that window rather than offering
// a click the server would turn down.
const COOLDOWN_MS = 12 * 60 * 60 * 1000;
// Under the server's 60 per call, and short enough that each call
// finishes well inside its timeout.
const BATCH = 20;

type Row = { submissionId: string; name: string; lastRemindedAt: string | null };

function canNudge(row: Row, now: number) {
  return row.lastRemindedAt === null || now - new Date(row.lastRemindedAt).getTime() >= COOLDOWN_MS;
}

// Students who turned work in but never confirmed the AI's reading of
// it: nothing grades it until they do. Their names, when each was last
// reminded, and a Nudge that emails them a link straight to the confirm
// screen (naming the teacher). Preview rows are the teacher's own
// rehearsal — there's no one to email.
export function UnconfirmedStudents({
  assignmentId,
  roster,
}: {
  assignmentId: string;
  roster: RosterEntry[];
}) {
  // Results of this page's nudges, by submission id, over the roster's
  // last load — so a sent nudge shows at once without a refetch.
  const [results, setResults] = useState<Record<string, NudgeResult>>({});
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);

  const rows: Row[] = roster.flatMap((e) => {
    const sub = e.submission;
    if (!sub || sub.is_preview || !sub.owes_confirm) return [];
    const result = results[sub.id];
    if (result?.outcome === "nothing_to_confirm") return [];
    return [{
      submissionId: sub.id,
      name: e.student_name,
      lastRemindedAt: result?.last_reminded_at ?? sub.last_reminded_at,
    }];
  });
  if (rows.length === 0) return null;

  const now = Date.now();
  const nudgeable = rows.filter((r) => canNudge(r, now) && !busy.has(r.submissionId));

  async function nudge(ids: string[]) {
    if (ids.length === 0) return;
    setError(null);
    setBusy((b) => new Set([...b, ...ids]));
    try {
      let failed = 0;
      for (let i = 0; i < ids.length; i += BATCH) {
        const out = await teacher.nudgeStudents(assignmentId, ids.slice(i, i + BATCH));
        setResults((r) => ({ ...r, ...Object.fromEntries(out.map((x) => [x.submission_id, x])) }));
        failed += out.filter((x) => x.outcome === "failed").length;
      }
      if (failed > 0) {
        setError(
          failed === 1
            ? "One reminder couldn’t be sent. Try again in a few minutes."
            : `${failed} reminders couldn’t be sent. Try again in a few minutes.`,
        );
      }
    } catch {
      setError("Couldn’t send reminders. Try again in a few minutes.");
    } finally {
      setBusy((b) => new Set([...b].filter((id) => !ids.includes(id))));
    }
  }

  const n = rows.length;
  return (
    <section className="mt-5 rounded-[--radius-xl] border border-border-light bg-surface px-5 py-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-bold text-text-primary">
            {n} {n === 1 ? "student hasn’t" : "students haven’t"} finished submitting
          </h2>
          <p className="mt-0.5 text-xs text-text-muted">
            They turned work in but haven’t checked our reading of it, so it can’t be AI-graded
            or checked yet. A nudge emails them a link to finish.
          </p>
        </div>
        {nudgeable.length > 1 && (
          <button
            type="button"
            onClick={() => void nudge(nudgeable.map((r) => r.submissionId))}
            className="inline-flex shrink-0 items-center rounded-[--radius-pill] border border-[color:var(--color-border)] bg-[color:var(--color-surface)] px-3 py-1.5 text-xs font-semibold text-text-primary transition-colors hover:bg-[color:var(--color-surface-alt-2)]"
          >
            Nudge all {nudgeable.length}
          </button>
        )}
      </div>
      <ul className="mt-3 flex flex-wrap gap-2">
        {rows.map((row) => {
          const sending = busy.has(row.submissionId);
          const sent = results[row.submissionId]?.outcome === "sent";
          return (
            <li
              key={row.submissionId}
              className="inline-flex items-center gap-2 rounded-[--radius-pill] border border-border-light bg-[color:var(--color-surface-alt-2)]/60 py-1 pl-3 pr-1 text-xs"
            >
              <span className="font-semibold text-text-primary">{row.name}</span>
              {sending ? (
                <span className="pr-2 text-text-muted">Sending…</span>
              ) : canNudge(row, now) ? (
                <button
                  type="button"
                  onClick={() => void nudge([row.submissionId])}
                  className="rounded-[--radius-pill] bg-[color:var(--color-surface)] px-2.5 py-0.5 font-semibold text-[color:var(--color-primary)] ring-1 ring-[color:var(--color-border)] transition-colors hover:bg-[color:var(--color-primary-bg)]"
                >
                  Nudge
                </button>
              ) : (
                <span className="pr-2 text-text-muted">
                  {sent ? "Reminded just now" : `Reminded ${formatRelativeDate(row.lastRemindedAt!)}`}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {error && (
        <p role="alert" className="mt-2 text-[11.5px] font-semibold text-red-600">
          {error}
        </p>
      )}
    </section>
  );
}
