"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  schoolStudent,
  type StudentClassSummary,
  type StudentHomeworkSummary,
  type StudentPracticeSummary,
} from "@/lib/api";
import { PageErrorState } from "@/components/ui";
import { SkeletonCard } from "@/components/ui/skeleton";
import { formatDue } from "@/lib/utils";
import { NEXT_STEP_COPY } from "@/components/school/student/next-step";
import {
  PRACTICE_CHIP_CLASS,
  practiceLoadFor,
  practiceStatusCopy,
  settlePracticeLoad,
  waitingCount,
  type PracticeLoads,
} from "@/components/school/student/practice-status";

type TabKey = "homework" | "practice";
const TABS: { key: TabKey; label: string }[] = [
  { key: "homework", label: "Homework" },
  { key: "practice", label: "Practice" },
];
const DEFAULT_TAB: TabKey = "homework";

export default function ClassDetail() {
  // useSearchParams opts the route into dynamic rendering — wrap in
  // Suspense so the client hydrates cleanly without a missing-boundary
  // warning.
  return (
    <Suspense>
      <ClassDetailInner />
    </Suspense>
  );
}

function ClassDetailInner() {
  const { courseId } = useParams<{ courseId: string }>();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const tabParam = searchParams.get("tab");
  const tab: TabKey = TABS.some((t) => t.key === tabParam)
    ? (tabParam as TabKey)
    : DEFAULT_TAB;
  const setTab = useCallback(
    (next: TabKey) => {
      const qs = new URLSearchParams(searchParams.toString());
      if (next === DEFAULT_TAB) qs.delete("tab");
      else qs.set("tab", next);
      const q = qs.toString();
      router.replace(q ? `${pathname}?${q}` : pathname, { scroll: false });
    },
    [router, pathname, searchParams],
  );

  // Which class this is. The page had no heading, so a student in two
  // classes saw two identical-looking lists. The same call as the
  // sidebar's class list; if it fails, the page works without a title.
  // Keyed by course so moving to another class never shows the last
  // class's name while the list reloads.
  const [found, setFound] = useState<{ courseId: string; cls: StudentClassSummary | null } | null>(null);
  const cls = found?.courseId === courseId ? found.cls : null;
  useEffect(() => {
    if (!courseId) return;
    let live = true;
    schoolStudent
      .listClasses()
      .then((all) => {
        if (live) setFound({ courseId, cls: all.find((c) => c.course_id === courseId) ?? null });
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [courseId]);

  // Practice loads with the page, not with its tab, so the tab can say
  // how many sets are waiting: until now a new set sat unseen behind it.
  const practice = usePracticeSets(courseId);
  const waiting = practice.sets ? waitingCount(practice.sets) : 0;

  return (
    <div className="mx-auto max-w-3xl">
      <Link
        href="/school/student"
        className="inline-flex items-center gap-1 text-sm text-text-muted hover:text-primary"
      >
        ← Dashboard
      </Link>

      {cls && (
        <div className="mt-4">
          <span className="font-sans text-[11px] font-semibold uppercase tracking-[0.18em] text-[color:var(--color-text-secondary)]">
            {cls.section_name}
          </span>
          <h1 className="mt-2 font-serif text-[40px] leading-[1.05] tracking-[-0.02em] text-text-primary">
            {cls.course_name}
          </h1>
        </div>
      )}

      <div className="mt-6 flex gap-1 overflow-x-auto border-b border-border-light">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={`relative shrink-0 px-4 py-2.5 text-sm font-semibold transition-colors ${
              tab === t.key ? "text-primary" : "text-text-muted hover:text-text-primary"
            }`}
          >
            {t.label}
            {t.key === "practice" && waiting > 0 && (
              <span
                className="ml-1.5 inline-flex min-w-[1.25rem] items-center justify-center rounded-full bg-primary px-1.5 text-[11px] font-bold leading-5 text-white"
                aria-label={`${waiting} not practiced yet`}
              >
                {waiting}
              </span>
            )}
            {tab === t.key && (
              <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-primary" />
            )}
          </button>
        ))}
      </div>

      <div className="mt-6">
        {tab === "homework" ? (
          <HomeworkList courseId={courseId} />
        ) : (
          <PracticeList courseId={courseId} practice={practice} />
        )}
      </div>
    </div>
  );
}

// Quiet loading placeholder for the homework/practice lists — a few
// card-shaped shimmers in place of a bare "Loading…" line.
function ListSkeleton() {
  return (
    <div className="grid gap-3">
      <SkeletonCard />
      <SkeletonCard />
      <SkeletonCard />
    </div>
  );
}

function HomeworkList({ courseId }: { courseId: string }) {
  const [homework, setHomework] = useState<StudentHomeworkSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!courseId) return;
    schoolStudent
      .listHomework(courseId)
      .then((hw) => {
        setHomework(hw);
        setError(null);
      })
      .catch(() => setError("We couldn't load your homework right now."));
  }, [courseId]);

  useEffect(() => {
    load();
  }, [load]);

  if (error) return <PageErrorState message={error} onRetry={load} />;
  if (homework === null) return <ListSkeleton />;
  if (homework.length === 0) {
    return (
      <div className="mt-4 rounded-[--radius-md] border border-dashed border-border-light bg-bg-subtle p-8 text-center">
        <p className="text-sm font-semibold text-text-primary">
          No homework yet
        </p>
        <p className="mt-1 text-xs text-text-muted">
          You&rsquo;re all set — there&rsquo;s nothing to do in this class right
          now. New homework will appear here as soon as your teacher assigns it.
        </p>
      </div>
    );
  }

  return (
    <div className="grid gap-3">
      {homework.map((hw) => (
        <Link
          key={hw.assignment_id}
          href={`/school/student/courses/${courseId}/homework/${hw.assignment_id}`}
          className="group rounded-[--radius-md] border border-border bg-surface p-5 transition-colors hover:border-primary"
        >
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="text-base font-semibold text-text-primary group-hover:text-primary">
                {hw.title}
              </div>
              <div className="mt-1 text-sm text-text-secondary">
                {hw.problem_count}{" "}
                {hw.problem_count === 1 ? "problem" : "problems"}
                {hw.due_at ? ` · ${formatDue(hw.due_at)}` : ""}
              </div>
              {hw.next_step && (
                <p className="mt-1.5 text-xs text-text-secondary">
                  {NEXT_STEP_COPY[hw.next_step].hint}
                </p>
              )}
            </div>
            {hw.can_resubmit ? (
              <span className="shrink-0 rounded-full bg-primary-bg px-2.5 py-0.5 text-xs font-semibold text-primary group-hover:bg-primary group-hover:text-white">
                Reopened · turn it in again
              </span>
            ) : hw.next_step ? (
              <span className="shrink-0 rounded-full bg-primary-bg px-2.5 py-0.5 text-xs font-semibold text-primary group-hover:bg-primary group-hover:text-white">
                {NEXT_STEP_COPY[hw.next_step].label}
              </span>
            ) : hw.status === "submitted" ? (
              <span className="shrink-0 whitespace-nowrap rounded-full bg-success-light px-2 py-0.5 text-xs font-semibold text-success">
                Submitted ✓
              </span>
            ) : hw.closed ? (
              <span className="shrink-0 whitespace-nowrap rounded-full bg-bg-subtle px-2 py-0.5 text-xs font-semibold text-text-secondary">
                Closed
              </span>
            ) : (
              <span className="shrink-0 whitespace-nowrap rounded-full bg-warning-bg px-2 py-0.5 text-xs font-semibold text-warning-dark">
                Not started
              </span>
            )}
          </div>
        </Link>
      ))}
    </div>
  );
}

function usePracticeSets(courseId: string) {
  // One slot per class, so switching classes never shows the last one's
  // sets, and a late reply for it can't blank this one (practice-status).
  const [loads, setLoads] = useState<PracticeLoads<StudentPracticeSummary>>({});

  const load = useCallback(() => {
    if (!courseId) return;
    schoolStudent
      .listPractice(courseId)
      .then((p) => setLoads((prev) => settlePracticeLoad(prev, courseId, { sets: p })))
      .catch(() =>
        setLoads((prev) =>
          settlePracticeLoad(prev, courseId, { error: "We couldn't load practice right now." }),
        ),
      );
  }, [courseId]);

  useEffect(() => {
    load();
  }, [load]);

  return { ...practiceLoadFor(loads, courseId), load };
}

function PracticeList({
  courseId,
  practice: { sets: practice, error, load },
}: {
  courseId: string;
  practice: ReturnType<typeof usePracticeSets>;
}) {
  if (error) return <PageErrorState message={error} onRetry={load} />;
  if (practice === null) return <ListSkeleton />;
  if (practice.length === 0) {
    return (
      <div className="mt-4 rounded-[--radius-md] border border-dashed border-border-light bg-bg-subtle p-8 text-center">
        <p className="text-sm font-semibold text-text-primary">
          No practice sets yet
        </p>
        <p className="mt-1 text-xs text-text-muted">
          Your teacher publishes practice sets alongside homework. Come back
          after you&rsquo;ve turned in a homework and see if there&rsquo;s something
          ready here.
        </p>
      </div>
    );
  }

  return (
    <div className="grid gap-3">
      {practice.map((p) => (
        <Link
          key={p.assignment_id}
          href={`/school/student/courses/${courseId}/practice/${p.assignment_id}`}
          className="group rounded-[--radius-md] border border-border bg-surface p-5 transition-colors hover:border-primary"
        >
          <PracticeRow p={p} />
        </Link>
      ))}
    </div>
  );
}

function PracticeRow({ p }: { p: StudentPracticeSummary }) {
  const copy = practiceStatusCopy(p);
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <div className="text-base font-semibold text-text-primary group-hover:text-primary">
          {p.title}
        </div>
        <div className="mt-1 text-sm text-text-secondary">
          {p.problem_count}{" "}
          {p.problem_count === 1 ? "problem" : "problems"}
          {" · Ungraded"}
        </div>
        {copy.line && (
          <p className="mt-1.5 text-xs text-text-secondary">{copy.line}</p>
        )}
        {p.source_homework_title && (
          <div className="mt-1.5 text-[11px] text-text-muted">
            Cloned from{" "}
            <span className="font-medium text-text-secondary">
              {p.source_homework_title}
            </span>
          </div>
        )}
      </div>
      <span
        className={`shrink-0 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${PRACTICE_CHIP_CLASS[copy.tone]}`}
      >
        {copy.tone === "done" && <span aria-hidden>✓ </span>}
        {copy.chip}
      </span>
    </div>
  );
}
