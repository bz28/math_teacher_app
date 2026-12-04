"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { useAuthStore } from "@/stores/auth";
import { trialStatus, type TrialStatus } from "@/lib/teacher-trial";
import { trialCopy, type TrialTone } from "@/lib/trial-copy";
import { useTeacherPlanCheckout } from "./use-teacher-plan-checkout";

/**
 * The free-trial line across the top of the teacher portal, for teachers
 * who signed up on the website (api/core/teacher_trial.py). Renders
 * nothing for school teachers and admins. Calm while the trial runs,
 * amber in its last week or when the homework cap is spent, and a firm
 * panel once it has ended, when every change in the portal is refused
 * and this is where the teacher learns why and what to do: start the
 * paid Teacher plan ($/month, the Teacher Pro checkout) or bring Veradic
 * to their school or district. A Teacher-plan subscriber gets a quiet
 * line with their usage against the plan's limits.
 *
 * Refetched on navigation, so a class just added shows in the count.
 */
const TONE: Record<TrialTone, string> = {
  calm: "border-border-light bg-surface-alt text-text-secondary",
  soon: "border-amber-300 bg-amber-50 text-amber-900",
  ended: "border-error/40 bg-error/5 text-text-primary",
};

export function TrialBanner() {
  const role = useAuthStore((s) => s.user?.role);
  const pathname = usePathname();
  const [status, setStatus] = useState<TrialStatus | null>(null);
  const checkout = useTeacherPlanCheckout();

  useEffect(() => {
    if (role !== "teacher") return;
    let cancelled = false;
    trialStatus()
      .then((s) => !cancelled && setStatus(s))
      // Informational: a failed read just leaves the line out.
      .catch(() => !cancelled && setStatus(null));
    return () => {
      cancelled = true;
    };
  }, [role, pathname]);

  const copy = status ? trialCopy(status) : null;
  if (role !== "teacher" || !status || !copy) return null;

  const ended = copy.tone === "ended";
  const offerPlan = copy.offerTeacherPlan && status.checkout_available;
  const strong = ended || copy.tone === "soon";
  return (
    <div
      role={ended ? "alert" : "status"}
      className={`mb-5 flex flex-col gap-3 rounded-[--radius-md] border px-4 py-3 sm:flex-row sm:items-center sm:justify-between ${TONE[copy.tone]} ${ended ? "py-4" : ""}`}
    >
      <div className="min-w-0">
        <p className={`m-0 text-sm ${ended ? "text-base font-bold" : "font-semibold"}`}>{copy.headline}</p>
        <p className="m-0 mt-0.5 text-sm opacity-90">{copy.detail}</p>
        {checkout.error && <p className="m-0 mt-1 text-sm font-semibold text-error">{checkout.error}</p>}
      </div>
      <div className="flex flex-none flex-wrap items-center gap-2">
        {offerPlan && (
          <button
            type="button"
            onClick={() => void checkout.start()}
            disabled={checkout.loading}
            className="rounded-[--radius-pill] bg-primary px-4 py-2 text-center text-sm font-semibold text-white hover:bg-primary-dark disabled:opacity-60"
          >
            {checkout.loading ? "Opening checkout…" : `Teacher plan · $${status.plan_price_usd_month}/month`}
          </button>
        )}
        <Link
          href="/demo"
          className={
            strong && !offerPlan
              ? "rounded-[--radius-pill] bg-primary px-4 py-2 text-center text-sm font-semibold text-white hover:bg-primary-dark"
              : strong
                ? "rounded-[--radius-pill] border border-primary px-4 py-2 text-center text-sm font-semibold text-primary hover:bg-primary/5"
                : "text-sm font-semibold text-primary underline underline-offset-2 hover:text-primary-dark"
          }
        >
          Bring Veradic to your school
        </Link>
      </div>
    </div>
  );
}
