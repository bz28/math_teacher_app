import { useEffect, useMemo, useState } from "react";
import { api, type SchoolListItem } from "../lib/api";
import { trialsApi, type TrialRow } from "../lib/trialsApi";
import { btnGhost, btnPrimary, inputStyle } from "../lib/styles";
import { useToast } from "../lib/toast";
import { EditorialModal } from "./EditorialModal";

// Move a trial teacher, with their classes, students and everything in
// them, into the paying school that just signed
// (api/services/trial_move.py). One action, logged; the teacher stops
// being on a trial and gets the school's access.
export default function MoveTrialModal({
  trial,
  onClose,
  onMoved,
}: {
  trial: TrialRow;
  onClose: () => void;
  onMoved: () => void;
}) {
  const toast = useToast();
  const [schools, setSchools] = useState<SchoolListItem[] | null>(null);
  const [query, setQuery] = useState(trial.teaches_at ?? "");
  const [picked, setPicked] = useState<string>("");
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.schools()
      .then((d) => setSchools(d.schools.filter((s) => s.is_active)))
      .catch((e) => setError(e instanceof Error ? e.message : "Couldn't load schools."));
  }, []);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    const all = schools ?? [];
    const hits = q ? all.filter((s) => `${s.name} ${s.city ?? ""} ${s.state ?? ""}`.toLowerCase().includes(q)) : all;
    // An empty search (or a "teaches at" that matches nothing) lists every school.
    return hits.length > 0 ? hits : all;
  }, [schools, query]);

  const target = schools?.find((s) => s.id === picked) ?? null;

  const move = async () => {
    if (!target) return;
    setMoving(true);
    setError(null);
    try {
      const r = await trialsApi.move(trial.school_id, target.id);
      toast(
        `Moved ${trial.teacher_name} into ${r.school_name}: ${r.courses} course${r.courses === 1 ? "" : "s"}, ` +
          `${r.students} student${r.students === 1 ? "" : "s"}.`,
        "success",
      );
      if (r.teacher_plan_still_billing) {
        toast(`${trial.teacher_name} still pays for the Teacher plan in Stripe. Cancel it there: the school covers them now.`);
      }
      onMoved();
    } catch (e) {
      setError((e as Error).message);
      setMoving(false);
    }
  };

  return (
    <EditorialModal
      eyebrow="Trial → school"
      title={`Move ${trial.teacher_name} into a school`}
      subtitle="Their classes, students, homework and grades all come along. Their free trial ends; the school's access starts."
      onClose={onClose}
      maxWidth={560}
    >
      <div style={{ padding: "22px 32px 28px", display: "flex", flexDirection: "column", gap: 14 }}>
        <label style={{ fontSize: 11, fontWeight: 600, textTransform: "uppercase", color: "var(--muted)", letterSpacing: 0.5 }}>
          Paying school
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search schools"
            style={{ ...inputStyle, marginTop: 6 }}
          />
        </label>
        <div role="listbox" aria-label="Schools" style={{ maxHeight: 220, overflowY: "auto", border: "1px solid var(--rule)", borderRadius: 3 }}>
          {schools === null && !error && <div style={{ padding: 12, color: "var(--muted)", fontSize: 13 }}>Loading schools…</div>}
          {schools?.length === 0 && (
            <div style={{ padding: 12, color: "var(--muted)", fontSize: 13 }}>No active schools. Add the school on the Schools page first.</div>
          )}
          {matches.map((s) => (
            <button
              key={s.id}
              role="option"
              aria-selected={picked === s.id}
              onClick={() => setPicked(s.id)}
              style={{
                display: "block", width: "100%", textAlign: "left", padding: "9px 12px", border: "none",
                borderBottom: "1px solid var(--rule)", cursor: "pointer", fontSize: 14,
                background: picked === s.id ? "var(--paper-2)" : "transparent", color: "var(--ink)",
                fontWeight: picked === s.id ? 600 : 400,
              }}
            >
              {s.name}
              <span style={{ color: "var(--muted-2)", fontSize: 12, marginLeft: 8 }}>
                {[s.city, s.state].filter(Boolean).join(", ")} · {s.teacher_count} teacher{s.teacher_count === 1 ? "" : "s"}
              </span>
            </button>
          ))}
        </div>
        <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>
          {trial.sections} class{trial.sections === 1 ? "" : "es"}, {trial.students} student{trial.students === 1 ? "" : "s"} and{" "}
          {trial.submissions} turn-in{trial.submissions === 1 ? "" : "s"} move. Past AI spend and the activity log stay with the trial.
          {trial.state === "paying" && " They pay for the Teacher plan: cancel it in Stripe after the move."}
        </p>
        {error && <div style={{ fontSize: 13, color: "var(--danger)" }}>{error}</div>}
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 10 }}>
          <button onClick={onClose} style={btnGhost}>Cancel</button>
          <button onClick={() => void move()} disabled={!target || moving} style={{ ...btnPrimary, opacity: !target || moving ? 0.6 : 1 }}>
            {moving ? "Moving…" : target ? `Move into ${target.name}` : "Pick a school"}
          </button>
        </div>
      </div>
    </EditorialModal>
  );
}
