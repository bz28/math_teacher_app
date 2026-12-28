import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type PracticeSetData } from "../lib/api";
import { scopeParams, useSchoolScope } from "../lib/useSelectedSchool";
import { formatRelativeDate } from "../lib/format";
import DataTable, { type Column } from "../components/DataTable";

/**
 * Practice — is the practice teachers assign reaching students, and does
 * it go with better homework?
 *
 * Each set's funnel is distinct real students: enrolled in the periods
 * it was sent to → opened it → started a run → finished one. "Next
 * homework" is the first homework on the set's unit due after it went
 * out, its approved scores split by whether the student practiced
 * before turning it in. That split is a correlation — students who
 * choose to practice may differ from those who don't — so both groups
 * carry their n and the page never reduces them to one number.
 */
export default function Practice() {
  const [rows, setRows] = useState<PracticeSetData[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const scope = useSchoolScope();

  useEffect(() => {
    let cancelled = false;
    api
      .practice(scopeParams(scope))
      .then((d) => {
        if (cancelled) return;
        setRows(d.sets);
        setError(null);
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [scope, attempt]);
  const load = useCallback(() => {
    setLoading(true);
    setAttempt((n) => n + 1);
  }, []);

  const columns = useMemo<Column<PracticeSetData>[]>(
    () => [
      {
        key: "set",
        header: "Practice set",
        sortValue: (r) => r.title,
        render: (r) => (
          <div className="prx-set">
            <span className="prx-set-title">{r.title}</span>
            <span className="prx-set-where">
              {[r.teacher_name, r.course_name, r.school_name].filter(Boolean).join(", ")}
              {r.published_at && <> · sent {formatRelativeDate(r.published_at)}</>}
              {` · ${r.problem_count} problem${r.problem_count === 1 ? "" : "s"}`}
            </span>
          </div>
        ),
      },
      {
        key: "funnel",
        header: "Opened → started → finished",
        width: "300px",
        sortValue: (r) => (r.funnel.enrolled ? r.funnel.finished / r.funnel.enrolled : -1),
        render: (r) => <FunnelCell f={r.funnel} />,
      },
      {
        key: "runs",
        header: "Runs left halfway",
        width: "140px",
        numeric: true,
        sortValue: (r) => r.practice_runs.started - r.practice_runs.finished,
        render: (r) => <RunsCell started={r.practice_runs.started} finished={r.practice_runs.finished} />,
      },
      {
        key: "hw",
        header: "Next homework: practiced vs not",
        width: "300px",
        sortValue: (r) => r.next_homework?.practiced.n ?? -1,
        render: (r) => <NextHomeworkCell hw={r.next_homework} />,
      },
    ],
    [],
  );

  return (
    <div>
      <div className="page-header">
        <span className="eyebrow">Student practice</span>
        <h1>Practice</h1>
        <p>
          Whether the practice sets teachers send reach their students, where students drop
          off, and how the next homework went for those who practiced.
        </p>
      </div>

      <p className="prx-caveat">
        The homework comparison is a correlation, not an effect: students who choose to practice
        may already be the ones who do well. Read it alongside n, and don't lean on a
        difference between groups of a handful. Scores are teacher-approved grades only.
        Opens are counted from this release on; earlier practice runs count as started and
        finished.
      </p>

      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(r) => r.practice_id}
        loading={loading}
        error={error}
        onRetry={load}
        searchKeys={(r) => [r.title, r.teacher_name, r.course_name, r.school_name]}
        searchLabel="practice sets"
        minWidth={1000}
        empty="No published practice sets here yet."
      />
    </div>
  );
}

const pct = (n: number, of: number) => (of ? Math.round((100 * n) / of) : 0);

/** Nested bars over the enrolled roster: each step sits inside the one
 *  before it, so the gap at its right edge is the drop-off. */
function FunnelCell({ f }: { f: PracticeSetData["funnel"] }) {
  if (f.enrolled === 0) return <span className="muted">No students enrolled</span>;
  const steps = [
    { key: "opened", label: "opened", n: f.opened },
    { key: "started", label: "started", n: f.started },
    { key: "finished", label: "finished", n: f.finished },
  ] as const;
  return (
    <div className="prx-funnel">
      <div
        className="prx-funnel-track"
        role="img"
        aria-label={`Of ${f.enrolled} students: ${f.opened} opened, ${f.started} started, ${f.finished} finished`}
      >
        {steps.map((s) => (
          <span
            key={s.key}
            className={`prx-funnel-bar prx-funnel-${s.key}`}
            style={{ width: `${pct(s.n, f.enrolled)}%` }}
          />
        ))}
      </div>
      <div className="prx-funnel-counts" aria-hidden="true">
        {steps.map((s) => (
          <span key={s.key} className={`prx-funnel-count prx-funnel-count-${s.key}`}>
            <strong>{s.n}</strong> {s.label}
          </span>
        ))}
        <span className="prx-funnel-of">of {f.enrolled}</span>
      </div>
    </div>
  );
}

function RunsCell({ started, finished }: { started: number; finished: number }) {
  if (started === 0) return <span className="muted">—</span>;
  const left = Math.max(started - finished, 0);
  return (
    <span title={`${started} runs started, ${finished} finished`}>
      {left} <span className="muted">of {started}</span>
    </span>
  );
}

function ScoreGroup({ label, g }: { label: string; g: { n: number; mean: number | null } }) {
  return (
    <span className="prx-score">
      <span className="prx-score-mean">{g.mean === null ? "—" : `${g.mean}%`}</span>
      <span className="prx-score-label">
        {label}, n={g.n}
      </span>
    </span>
  );
}

function NextHomeworkCell({ hw }: { hw: PracticeSetData["next_homework"] }) {
  if (!hw) return <span className="muted">No homework on this unit after it yet</span>;
  const graded = hw.practiced.n + hw.not_practiced.n;
  return (
    <div className="prx-hw">
      <span className="prx-hw-title">{hw.title}</span>
      {graded === 0 ? (
        <span className="muted">No approved grades yet</span>
      ) : (
        <span className="prx-hw-groups">
          <ScoreGroup label="practiced" g={hw.practiced} />
          <ScoreGroup label="didn't" g={hw.not_practiced} />
        </span>
      )}
    </div>
  );
}
