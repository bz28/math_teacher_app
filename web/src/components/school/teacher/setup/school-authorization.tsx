"use client";

import { useState } from "react";
import { teacher } from "@/lib/api";
import { useAuthStore } from "@/stores/auth";

/** Before a class's first student joins, the teacher confirms their school
 *  authorized Veradic: we collect students' work under the school's
 *  consent (COPPA), so the school has to have agreed. Shown on a class
 *  with no students until the teacher confirms; the server holds the first
 *  student back until then and records the confirmation. */
export function SchoolAuthorizationCheck() {
  const user = useAuthStore((s) => s.user);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!user || user.school_authorized_at) return null;

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await teacher.confirmSchoolAuthorization();
      await useAuthStore.getState().loadUser();
    } catch {
      setError("Couldn't save that. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-labelledby="school-authorization"
      data-testid="school-authorization"
      className="mt-6 max-w-2xl rounded-[--radius-lg] border border-border-light bg-surface px-5 py-4 shadow-sm"
    >
      <h2 id="school-authorization" className="text-sm font-semibold text-text-primary">
        Before your first student joins
      </h2>
      <p className="mt-1 text-sm text-text-secondary">
        Veradic keeps your students&rsquo; work on your school&rsquo;s behalf, so your school needs to have
        agreed to it. Confirm that your school or district has authorized you to use Veradic with your
        students.
      </p>
      <div className="mt-3 flex items-center gap-3">
        <button
          type="button"
          onClick={confirm}
          disabled={busy}
          className="rounded-[--radius-md] bg-primary px-3.5 py-1.5 text-xs font-bold text-white hover:bg-primary-dark disabled:opacity-50"
        >
          {busy ? "Saving…" : "My school has authorized this"}
        </button>
        <span className="text-xs text-text-muted">Not sure? Ask your school before inviting students.</span>
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-error">{error}</p>}
    </section>
  );
}
