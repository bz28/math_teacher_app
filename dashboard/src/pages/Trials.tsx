import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { trialsApi, type TrialLimits, type TrialRow, type TrialState } from "../lib/trialsApi";
import { fmtCost, formatRelativeDate } from "../lib/format";
import { BOARD_PAGE_SIZE } from "../lib/pagination";
import { btnGhost } from "../lib/styles";
import { useToast } from "../lib/toast";
import StatTile from "../components/StatTile";
import StatusPill, { type PillTone } from "../components/StatusPill";
import DataTable, { type Column } from "../components/DataTable";
import ErrorState from "../components/ErrorState";
import MoveTrialModal from "../components/MoveTrialModal";

// Teachers who signed up on the website with no school contract, on the
// free trial (api/core/teacher_trial.py). The Schools list hides their
// personal schools, so this is where they show: who is trying Veradic,
// how much, what it costs us, and when the trial runs out.

type Filter = "all" | TrialState | "ending";

const ENDING_DAYS = 7;
const DAY_MS = 86_400_000;

function daysLeft(t: TrialRow): number {
  return Math.ceil((new Date(t.trial_ends_at).getTime() - Date.now()) / DAY_MS);
}

function pill(t: TrialRow): { tone: PillTone; label: string } {
  if (t.state === "paying") return { tone: "ok", label: "PAYING" };
  if (t.state === "expired") return { tone: "neutral", label: "ENDED" };
  return daysLeft(t) <= ENDING_DAYS
    ? { tone: "warn", label: `${daysLeft(t)}D LEFT` }
    : { tone: "info", label: `${daysLeft(t)}D LEFT` };
}

/** The class and student limits a row is held to: the Teacher plan's
 *  for a paying teacher, the trial's otherwise. */
function rowLimits(t: TrialRow, l: TrialLimits): { sections: number; students: number } {
  return t.state === "paying" && l.teacher_plan ? l.teacher_plan : l;
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export default function Trials() {
  const navigate = useNavigate();
  const toast = useToast();
  const [trials, setTrials] = useState<TrialRow[]>([]);
  const [limits, setLimits] = useState<TrialLimits | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [extending, setExtending] = useState<string | null>(null);
  const [moving, setMoving] = useState<TrialRow | null>(null);

  const reload = () => {
    setLoading(true);
    trialsApi.list()
      .then((d) => { setTrials(d.trials); setLimits(d.limits); setError(null); })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load trials."))
      .finally(() => setLoading(false));
  };
  useEffect(() => { reload(); }, []);

  const extend = async (t: TrialRow, days: number) => {
    setExtending(t.school_id);
    try {
      const r = await trialsApi.extend(t.school_id, days);
      toast(`${t.teacher_name}'s trial now ends ${shortDate(r.trial_ends_at)}.`, "success");
      reload();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setExtending(null);
    }
  };

  const active = trials.filter((t) => t.state === "active");
  const ending = active.filter((t) => daysLeft(t) <= ENDING_DAYS);
  const expired = trials.filter((t) => t.state === "expired");
  const totalCost = trials.reduce((n, t) => n + t.cost_usd, 0);
  const totalSubs = trials.reduce((n, t) => n + t.submissions, 0);

  const visible = useMemo(() => trials.filter((t) => {
    if (filter === "all") return true;
    if (filter === "ending") return t.state === "active" && daysLeft(t) <= ENDING_DAYS;
    return t.state === filter;
  }), [trials, filter]);

  const columns: Column<TrialRow>[] = [
    {
      key: "teacher", header: "Teacher", width: "26%",
      sortValue: (t) => t.teacher_name.toLowerCase(),
      render: (t) => (
        <div style={{ minWidth: 0 }}>
          <div style={{ fontFamily: "var(--font-display)", fontSize: 16, color: "var(--ink)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {t.teacher_name}
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {t.teacher_email}
            {t.teaches_at && <> · {t.teaches_at}</>}
          </div>
          {t.personal_email && (
            <div style={{ marginTop: 4 }}>
              <StatusPill tone="warn" label="PERSONAL EMAIL" title="Signed up with a personal address (Gmail etc.), not a school one. Allowed; worth a look before outreach." />
            </div>
          )}
        </div>
      ),
    },
    {
      key: "trial", header: "Trial", width: "16%",
      sortValue: (t) => new Date(t.trial_ends_at).getTime(),
      render: (t) => (
        <div>
          <StatusPill {...pill(t)} />
          <div style={{ fontSize: 11, color: "var(--muted-2)", marginTop: 4 }}>
            {shortDate(t.started_at)} → {shortDate(t.trial_ends_at)}
          </div>
        </div>
      ),
    },
    {
      key: "classes", header: "Classes", numeric: true, width: "8%",
      sortValue: (t) => t.sections,
      render: (t) => <span style={{ color: t.sections ? "var(--ink)" : "var(--muted-2)" }}>{t.sections}{limits && <span style={{ color: "var(--muted-2)" }}>/{rowLimits(t, limits).sections}</span>}</span>,
    },
    {
      key: "students", header: "Students", numeric: true, width: "8%",
      sortValue: (t) => t.students,
      render: (t) => <span style={{ color: t.students ? "var(--ink)" : "var(--muted-2)" }}>{t.students}{limits && <span style={{ color: "var(--muted-2)" }}>/{rowLimits(t, limits).students}</span>}</span>,
    },
    {
      key: "subs", header: "Turned in", numeric: true, width: "10%",
      sortValue: (t) => t.submissions,
      render: (t) => {
        // A paying row's cap is per month and this count is all-time, so
        // only a trial row can be shown as at its cap.
        const atCap = !!limits && t.state !== "paying" && t.submissions >= limits.submissions;
        return (
          <span title={limits ? (t.state === "paying" && limits.teacher_plan ? `Teacher plan: ${limits.teacher_plan.submissions_per_month} a month` : `Cap: ${limits.submissions} per trial`) : undefined} style={{ color: atCap ? "var(--danger)" : t.submissions ? "var(--ink)" : "var(--muted-2)", fontWeight: atCap ? 600 : 400 }}>
            {t.submissions}
          </span>
        );
      },
    },
    {
      key: "cost", header: "AI cost", numeric: true, width: "9%",
      sortValue: (t) => t.cost_usd,
      render: (t) => <span style={{ color: t.cost_usd > 0 ? "var(--ink)" : "var(--muted-2)", fontWeight: 600 }}>{fmtCost(t.cost_usd)}</span>,
    },
    {
      key: "last", header: "Last turn-in", width: "11%",
      sortValue: (t) => (t.last_submission_at ? new Date(t.last_submission_at).getTime() : 0),
      render: (t) => t.last_submission_at
        ? <span style={{ fontSize: 12, color: "var(--ink-soft)" }}>{formatRelativeDate(t.last_submission_at)}</span>
        : <span style={{ fontSize: 12, color: "var(--muted-2)" }}>none yet</span>,
    },
    {
      key: "actions", header: "", width: "14%",
      render: (t) => (
        <div style={{ display: "flex", flexDirection: "column", gap: 4, alignItems: "flex-end" }}>
          {t.state !== "paying" && (
            <button
              onClick={(e) => { e.stopPropagation(); void extend(t, 14); }}
              disabled={extending === t.school_id}
              style={{ ...btnGhost, padding: "4px 10px", fontSize: 11, opacity: extending === t.school_id ? 0.6 : 1 }}
              title="Push the trial's end out 14 days (from today if it already ended)"
            >
              +14 days
            </button>
          )}
          <button
            onClick={(e) => { e.stopPropagation(); setMoving(t); }}
            style={{ ...btnGhost, padding: "4px 10px", fontSize: 11 }}
            title="Their school signed: move the teacher, classes, students and data into it"
          >
            Move to school…
          </button>
        </div>
      ),
    },
  ];

  if (error && trials.length === 0) return <ErrorState message={error} onRetry={reload} />;

  const personal = trials.filter((t) => t.personal_email).length;
  const tabs: [Filter, string][] = [
    ["all", `All (${trials.length})`],
    ["active", `Active (${active.length})`],
    ["ending", `Ending soon (${ending.length})`],
    ["expired", `Ended (${expired.length})`],
  ];

  return (
    <div>
      <div className="page-header">
        <span className="eyebrow">Audience</span>
        <h1>Trials</h1>
        <p>
          Teachers who signed up on the website, free for {limits?.days ?? 42} days with up to{" "}
          {limits?.sections ?? 4} classes, {limits?.students ?? 200} students and {limits?.submissions ?? 500} graded
          turn-ins. Each one is a lead for their school: when it signs, move them in.
        </p>
      </div>

      <div className="tile-grid" style={{ marginBottom: 20 }}>
        <StatTile label="Active trials" value={active.length} onClick={() => setFilter("active")} active={filter === "active"} />
        <StatTile label="Ending in 7 days" value={ending.length} sub="time to reach out" onClick={() => setFilter("ending")} active={filter === "ending"} />
        <StatTile label="Turned in" value={totalSubs} sub={`across all trials · ${personal} on personal email`} />
        <StatTile label="AI cost" value={fmtCost(totalCost)} sub="all trials, all time" />
      </div>

      <div className="table-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h3 style={{ marginBottom: 0 }}>
            Trial teachers <span style={{ fontWeight: 400, color: "var(--muted-2)", marginLeft: 8 }}>({visible.length})</span>
          </h3>
          <div style={{ display: "flex", background: "var(--paper-2)", borderRadius: 3, padding: 2, border: "1px solid var(--rule)" }}>
            {tabs.map(([f, label]) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                style={{
                  padding: "6px 14px", border: "none", borderRadius: 2, fontSize: 11, fontWeight: 600, cursor: "pointer",
                  textTransform: "uppercase", letterSpacing: "1.2px", fontFamily: "var(--font-sans)",
                  background: filter === f ? "var(--surface)" : "transparent",
                  color: filter === f ? "var(--ink)" : "var(--muted)",
                }}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={visible}
          rowKey={(t) => t.school_id}
          onRowClick={(t) => navigate(`/teachers/${t.teacher_id}`)}
          drill
          loading={loading}
          minWidth={900}
          searchKeys={(t) => [t.teacher_name, t.teacher_email, t.teaches_at ?? ""]}
          searchLabel="trials"
          pageSize={BOARD_PAGE_SIZE}
          rowStatus={(t) => (t.state === "active" && daysLeft(t) <= ENDING_DAYS ? "var(--accent)" : undefined)}
          empty={
            <div>
              <div className="dt-state-title">{trials.length === 0 ? "No trial teachers yet." : "None here."}</div>
              <div className="dt-state-sub">Teachers who sign up at veradicai.com/teacher-signup show up here.</div>
            </div>
          }
        />
      </div>
      {moving && (
        <MoveTrialModal
          trial={moving}
          onClose={() => setMoving(null)}
          onMoved={() => { setMoving(null); reload(); }}
        />
      )}
    </div>
  );
}
