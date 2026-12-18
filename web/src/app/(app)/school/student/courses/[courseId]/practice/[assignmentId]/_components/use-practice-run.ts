"use client";

import { useEffect, useRef } from "react";
import { schoolStudent } from "@/lib/api";

/** A fresh id for one run through a set. Every row the run records
 *  carries it, so a resent row is a no-op on the server and a second
 *  run of the same problems counts again. */
export function newRunId(): string {
  return crypto.randomUUID();
}

/**
 * Logs a run's `started` once it mounts and `finished` once it reaches
 * its summary — the two middle steps of the open → start → finish
 * funnel. Each fires at most once per run id here, and the server
 * dedupes by run id too. Fire-and-forget: practice is formative, so a
 * failed write is swallowed.
 */
export function usePracticeRunEvents({
  assignmentId,
  mode,
  runId,
  problemCount,
  finished,
  enabled = true,
}: {
  assignmentId: string;
  mode: "practice" | "learn";
  runId: string;
  problemCount: number;
  finished: boolean;
  /** False for a walkthrough opened inside a practice run: it belongs
   *  to that run, not a Learn run of its own. */
  enabled?: boolean;
}) {
  const sent = useRef(new Set<string>());
  useEffect(() => {
    const send = (event: "started" | "finished") => {
      const key = `${event}:${runId}`;
      if (!enabled || sent.current.has(key)) return;
      sent.current.add(key);
      schoolStudent
        .recordPracticeEvent(assignmentId, {
          event,
          mode,
          run_id: runId,
          problem_count: problemCount,
        })
        .catch(() => {});
    };
    send("started");
    if (finished) send("finished");
  }, [assignmentId, mode, runId, problemCount, finished, enabled]);
}
