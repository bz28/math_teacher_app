"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError, startSession } from "@/lib/api";
import { teacherSignup } from "@/lib/teacher-trial";
import { useAuthStore } from "@/stores/auth";
import { AuthShell, AUTH_CARD, AUTH_H1 } from "@/components/site/auth-shell";
import { ButtonLink } from "@/components/site/button-link";
import { Spinner } from "@/components/site/form";

/**
 * Where the link in a self-serve teacher's confirmation email lands.
 * Confirms the token (which creates the account and its free trial),
 * signs the teacher in, and opens their portal.
 */
export default function VerifyEmailPage() {
  return (
    <Suspense>
      <VerifyEmailContent />
    </Suspense>
  );
}

function VerifyEmailContent() {
  const router = useRouter();
  const token = useSearchParams().get("token");
  const loadUser = useAuthStore((s) => s.loadUser);
  const [error, setError] = useState<string | null>(token ? null : "This link is missing its code.");
  // A link works once: React's dev double-run of effects (and a re-render)
  // must not spend it twice and show the second call's "already used".
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    teacherSignup
      .verify(token)
      .then(async (tokens) => {
        startSession(tokens);
        await loadUser();
        router.replace("/school/teacher");
      })
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : "We couldn't confirm your email. Try the link again.");
      });
  }, [token, loadUser, router]);

  return (
    <AuthShell switchPrompt="Already confirmed?" switchLabel="Sign in" switchHref="/login">
      <div className={AUTH_CARD}>
        {error ? (
          <>
            <h1 className={AUTH_H1}>That link didn&apos;t work.</h1>
            <p className="m-0 mt-4 text-base leading-[1.55] text-ink-soft" role="alert">
              {error}
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              <ButtonLink href="/login">Sign in</ButtonLink>
              <ButtonLink href="/teacher-signup" variant="underline">
                Sign up again
              </ButtonLink>
            </div>
          </>
        ) : (
          <div className="flex items-center gap-4" role="status">
            <Spinner />
            <h1 className={AUTH_H1}>Opening your account…</h1>
          </div>
        )}
      </div>
    </AuthShell>
  );
}
