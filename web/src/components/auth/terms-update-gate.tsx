"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useAuthStore } from "@/stores/auth";
import { AuthShell, AUTH_CARD, AUTH_H1 } from "@/components/site/auth-shell";
import { Spinner } from "@/components/site/form";
import { useToast } from "@/components/ui";

/**
 * Asks once for agreement to the current Terms and Privacy Policy, for
 * anyone whose recorded agreement is older or missing (users who signed
 * up before agreement was recorded, and everyone after a material policy
 * change). Until they continue, the app shows this instead of the page.
 * Students get one plain sentence; nothing here should slow down homework.
 */
export function TermsUpdateGate({ children }: { children: ReactNode }) {
  const user = useAuthStore((s) => s.user);
  const acceptTerms = useAuthStore((s) => s.acceptTerms);
  const toast = useToast();
  const [saving, setSaving] = useState(false);

  if (!user?.needs_terms_acceptance) return <>{children}</>;

  const continueOn = async () => {
    setSaving(true);
    try {
      await acceptTerms();
    } catch {
      toast.error("Couldn't save that. Please try again.");
      setSaving(false);
    }
  };
  const link = "font-semibold text-veradic underline underline-offset-2 hover:text-veradic-dark";
  const isStudent = user.role === "student";

  return (
    <AuthShell>
      <div className={AUTH_CARD}>
        <h1 className={AUTH_H1}>
          {isStudent ? "Before you continue" : "We've updated our privacy policy."}
        </h1>
        {isStudent ? (
          <p className="mb-0 mt-4 text-[15px] leading-[1.6] text-ink-soft">
            Your school uses Veradic for homework. By continuing, you agree to our{" "}
            <Link href="/terms" target="_blank" className={link}>Terms of Service</Link> and{" "}
            <Link href="/privacy" target="_blank" className={link}>Privacy Policy</Link>.
          </p>
        ) : (
          <>
            <p className="mb-0 mt-4 text-[15px] leading-[1.6] text-ink-soft">
              Our <Link href="/terms" target="_blank" className={link}>Terms of Service</Link> and{" "}
              <Link href="/privacy" target="_blank" className={link}>Privacy Policy</Link> now say plainly how we
              protect student data:
            </p>
            <ul className="mb-0 mt-3 list-disc space-y-1.5 pl-5 text-[15px] leading-[1.5] text-ink-soft">
              <li>No AI model is ever trained on student work, and there are no ads.</li>
              <li>Your district owns its data, and we export or delete it whenever the district asks.</li>
              <li>Our AI call logs are de-identified after 60 days.</li>
            </ul>
          </>
        )}
        <button
          type="button"
          onClick={continueOn}
          disabled={saving}
          className="mt-7 flex w-full items-center justify-center gap-2.5 rounded-[6px] bg-veradic px-4 py-4 text-[17px] font-extrabold text-white transition-colors hover:bg-veradic-dark disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saving && <Spinner className="h-4 w-4 border-white" />}
          {isStudent ? "Continue" : "Agree and continue"}
        </button>
      </div>
    </AuthShell>
  );
}
