import Link from "next/link";
import type { DashboardPractice } from "@/lib/api";
import { CourseAvatar } from "./dashboard-card";
import { PRACTICE_CHIP_CLASS } from "./practice-status";

/**
 * A practice set waiting on the dashboard: published to the student and
 * not practiced yet. Same shape as the homework rows above it, but no
 * due date: practice is ungraded, so nothing here is urgent.
 */
export function DashboardPracticeRow({ practice }: { practice: DashboardPractice }) {
  const learned = practice.status === "learned";
  return (
    <Link
      href={`/school/student/courses/${practice.course_id}/practice/${practice.assignment_id}`}
      className="group flex items-center gap-3 border-b border-border-light/60 px-5 py-3 transition-colors last:border-b-0 hover:bg-surface-hover"
    >
      <CourseAvatar courseId={practice.course_id} courseName={practice.course_name} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-semibold text-text-primary group-hover:text-primary">
          {practice.title}
        </div>
        <div className="truncate text-xs text-text-muted">
          {practice.course_name} · {practice.problem_count}{" "}
          {practice.problem_count === 1 ? "problem" : "problems"}
        </div>
      </div>
      <span
        className={`shrink-0 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${
          PRACTICE_CHIP_CLASS[learned ? "learned" : "new"]
        }`}
      >
        {learned ? "Try the problems" : "New"}
      </span>
      <svg
        className="h-4 w-4 shrink-0 text-text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-primary"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden
      >
        <polyline points="9 18 15 12 9 6" />
      </svg>
    </Link>
  );
}
