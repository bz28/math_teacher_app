"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { useAuthStore } from "@/stores/auth";
import { trialStatus, type TrialStatus } from "@/lib/teacher-trial";
import { trialCopy, type TrialTone } from "@/lib/trial-copy";

/**
 * The free-trial line across the top of the teacher portal, for teachers
 * who signed up on the website (api/core/teacher_trial.py). Renders
 * nothing for school teachers and admins. Calm while the trial runs,
 * amber in its last week or when the homework cap is spent, and a firm
 * panel once it has ended, when every change in the portal is refused
 * and this is where the teacher learns why and what to do.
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
  return (
    <div
      role={ended ? "alert" : "status"}
      className={`mb-5 flex flex-col gap-3 rounded-[--radius-md] border px-4 py-3 sm:flex-row sm:items-center sm:justify-between ${TONE[copy.tone]} ${ended ? "py-4" : ""}`}
    >
      <div className="min-w-0">
        <p className={`m-0 text-sm ${ended ? "text-base font-bold" : "font-semibold"}`}>{copy.headline}</p>
        <p className="m-0 mt-0.5 text-sm opacity-90">{copy.detail}</p>
      </div>
      <Link
        href="/demo"
        className={
          ended || copy.tone === "soon"
            ? "flex-none rounded-[--radius-pill] bg-primary px-4 py-2 text-center text-sm font-semibold text-white hover:bg-primary-dark"
            : "flex-none text-sm font-semibold text-primary underline underline-offset-2 hover:text-primary-dark"
        }
      >
        Bring Veradic to your school
      </Link>
    </div>
  );
}
