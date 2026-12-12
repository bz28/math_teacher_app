"use client";

import { useMemo } from "react";
import { useParams } from "next/navigation";
import type { BankItem } from "@/lib/api";
import {
  ReportProblemTrigger,
  useReportPageContext,
  type ReportProblemContext,
} from "@/components/school/teacher/report-problem";

/**
 * "Report a problem" for the question open in the Workshop. The report
 * names the question (and the homework the page is on); the server reads
 * the question and its whole AI chat from the database and keeps a copy,
 * so the report still shows what she saw after the chat is cleared or the
 * question changes.
 *
 * Registered as the page's report context too, so the sidebar "Report a
 * problem" — the one the first Workshop report (Dec 2026) came through,
 * attached to nothing — carries the question as well.
 */
export function useWorkshopReportContext(item: BankItem | undefined): ReportProblemContext | null {
  const params = useParams<{ hwId?: string }>();
  const hwId = typeof params?.hwId === "string" ? params.hwId : undefined;
  const id = item?.id;
  const courseId = item?.course_id;
  const title = item?.title;
  const ctx = useMemo<ReportProblemContext | null>(
    () =>
      id
        ? {
            problem_id: id,
            course_id: courseId,
            assignment_id: hwId,
            labels: [`Question · ${title?.trim() || "Untitled"}`, "AI chat"],
          }
        : null,
    [id, courseId, hwId, title],
  );
  useReportPageContext(ctx);
  return ctx;
}

/** The Workshop header's quiet flag. */
export function WorkshopReportTrigger({ context }: { context: ReportProblemContext | null }) {
  if (!context) return null;
  return <ReportProblemTrigger context={context} iconOnly label="Report a problem with this question" />;
}
