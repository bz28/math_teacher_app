"use client";

import Link from "next/link";
import { LogoMark } from "@/components/shared/logo-mark";
import { Button } from "@/components/ui";
import { useAuthStore } from "@/stores/auth";

/**
 * Shown in place of the teacher portal when the teacher's school was
 * deactivated (`user.school_access_ended`). Veradic is sold to schools, so
 * there's nothing the teacher can buy or retry here: the API refuses every
 * teacher route with the same message, and only their school can restore it.
 */
export function SchoolAccessEnded() {
  const { user, logout } = useAuthStore();
  return (
    <main className="flex flex-1 items-center justify-center px-6 py-16">
      <div className="flex max-w-md flex-col items-center text-center">
        <LogoMark size={40} />
        <h1 className="mt-6 font-serif text-[26px] leading-tight text-text-primary">
          Your school&apos;s Veradic access has ended.
        </h1>
        <p className="mt-3 text-sm leading-relaxed text-text-secondary">
          Contact your school administrator.
        </p>
        {user?.email && (
          <p className="mt-6 text-xs text-text-muted">Signed in as {user.email}</p>
        )}
        <div className="mt-3 flex items-center gap-2">
          <Link
            href="/account"
            className="rounded-[--radius-sm] px-3 py-1.5 text-sm font-medium text-text-secondary hover:text-primary"
          >
            Your account
          </Link>
          <Button variant="secondary" size="sm" onClick={logout}>
            Sign out
          </Button>
        </div>
      </div>
    </main>
  );
}
