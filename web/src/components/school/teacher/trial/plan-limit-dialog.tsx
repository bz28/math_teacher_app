"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { PLAN_LIMIT_EVENT } from "@/lib/api";
import { planLimitCopy, type PlanLimitBody } from "@/lib/trial-copy";
import { Modal } from "@/components/ui";

/**
 * "You've reached your plan's limit": opens whenever the API refuses a
 * new class or student at a self-serve plan's limit (api.ts fires
 * PLAN_LIMIT_EVENT for every `plan_limit` refusal), wherever in the
 * portal the teacher tried it. Points them at school and district
 * licensing on the demo page. Mounted once, in the teacher layout.
 */
export function PlanLimitDialog() {
  const [hit, setHit] = useState<PlanLimitBody | null>(null);

  useEffect(() => {
    const onLimit = (e: Event) => {
      const body = (e as CustomEvent<Partial<PlanLimitBody>>).detail;
      if (!body?.plan || !body.limit || typeof body.maximum !== "number") return;
      setHit({ plan: body.plan, limit: body.limit, maximum: body.maximum });
    };
    window.addEventListener(PLAN_LIMIT_EVENT, onLimit);
    return () => window.removeEventListener(PLAN_LIMIT_EVENT, onLimit);
  }, []);

  const copy = hit ? planLimitCopy(hit) : null;
  return (
    <Modal
      open={!!hit}
      onClose={() => setHit(null)}
      labelledById="plan-limit-title"
      describedById="plan-limit-body"
      // Above whichever dialog the teacher was in (New class, Invite).
      outerClassName="z-[80]"
      portal
      className="max-w-md"
    >
      {copy && (
        <div className="p-6">
          <p className="m-0 text-xs font-bold uppercase tracking-[0.12em] text-primary">Plan limit</p>
          <h2 id="plan-limit-title" className="m-0 mt-2 text-xl font-bold text-text-primary">
            {copy.title}
          </h2>
          <p id="plan-limit-body" className="m-0 mt-3 text-sm leading-relaxed text-text-secondary">
            {copy.body}
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-end gap-3">
            <button
              type="button"
              onClick={() => setHit(null)}
              className="rounded-[--radius-pill] px-4 py-2 text-sm font-semibold text-text-secondary hover:text-text-primary"
            >
              Not now
            </button>
            <Link
              href="/demo"
              onClick={() => setHit(null)}
              className="rounded-[--radius-pill] bg-primary px-5 py-2 text-sm font-semibold text-white hover:bg-primary-dark"
            >
              Contact us about school licensing
            </Link>
          </div>
        </div>
      )}
    </Modal>
  );
}
