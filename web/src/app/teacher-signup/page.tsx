"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { useAuthStore } from "@/stores/auth";
import { ApiError, hasStoredTokens } from "@/lib/api";
import { teacherSignup } from "@/lib/teacher-trial";
import { AuthShell, AUTH_CARD, AUTH_H1 } from "@/components/site/auth-shell";
import { SiteInput, SitePasswordInput, SiteSubmit } from "@/components/site/form";
import { homePathFor } from "@/lib/home-path";

/**
 * Self-serve teacher signup: a free account with no school contract
 * (api/routes/teacher_signup.py). Two steps on one page: the form, then
 * "check your email" until they click the link, which lands on
 * /verify-email and signs them in.
 *
 * The trial's numbers here mirror the API's defaults (settings.teacher_trial_*);
 * if those change, change the copy with them.
 */
const TRIAL_WEEKS = 6;
const TRIAL_CLASSES = 3;

const PERKS = [
  `Up to ${TRIAL_CLASSES} classes, free for ${TRIAL_WEEKS} weeks`,
  "Every homework graded by your rules, for you to approve",
  "The understanding check for every student",
  "No credit card, no school contract",
];

export default function TeacherSignupPage() {
  const router = useRouter();
  const { user, loading: authLoading } = useAuthStore();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [schoolName, setSchoolName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [resent, setResent] = useState<"idle" | "sending" | "sent">("idle");

  // A signed-in visitor already has an account: send them home rather
  // than let them make a second one.
  useEffect(() => {
    if (!authLoading && user && hasStoredTokens()) router.replace(homePathFor(user.role));
  }, [user, authLoading, router]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      const res = await teacherSignup.start({
        name: name.trim(),
        email: email.trim(),
        password,
        school_name: schoolName.trim() || undefined,
      });
      setSentTo(res.email);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Try again in a moment.");
    } finally {
      setSubmitting(false);
    }
  }

  async function resend() {
    if (!sentTo) return;
    setResent("sending");
    try {
      await teacherSignup.resend(sentTo);
      setResent("sent");
    } catch {
      setResent("idle");
      setError("We couldn't send another email just now. Try again in a minute.");
    }
  }

  return (
    <AuthShell switchPrompt="Already have an account?" switchLabel="Sign in" switchHref="/login">
      <motion.div
        initial={{ opacity: 0, y: 4 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.18, ease: "easeOut" }}
        className={AUTH_CARD}
      >
        {sentTo ? (
          <div role="status">
            <p className="m-0 text-[13px] font-extrabold uppercase tracking-[0.14em] text-veradic">
              One more step
            </p>
            <h1 className={`${AUTH_H1} mt-2`}>Check your email.</h1>
            <p className="m-0 mt-4 text-base leading-[1.55] text-ink-soft">
              We sent a link to <strong className="text-ink">{sentTo}</strong>. Click it to confirm
              your address, and your free account opens.
            </p>
            <p className="m-0 mt-3 text-sm leading-[1.5] text-ink-soft">
              Nothing there? Check spam or promotions, or{" "}
              <button
                type="button"
                onClick={resend}
                disabled={resent !== "idle"}
                className="font-semibold text-veradic underline underline-offset-2 hover:text-veradic-dark disabled:no-underline disabled:opacity-70"
              >
                {resent === "sent" ? "sent: check again" : resent === "sending" ? "sending…" : "send it again"}
              </button>
              .
            </p>
            {error && <p className="m-0 mt-3 text-sm font-semibold text-redpen">{error}</p>}
            <button
              type="button"
              onClick={() => {
                setSentTo(null);
                setResent("idle");
                setError("");
              }}
              className="mt-6 text-sm font-bold text-ink underline underline-offset-4 hover:text-veradic"
            >
              Use a different email
            </button>
          </div>
        ) : (
          <>
            <p className="m-0 text-[13px] font-extrabold uppercase tracking-[0.14em] text-veradic">
              For teachers · free
            </p>
            <h1 className={`${AUTH_H1} mt-2`}>Try Veradic with your classes.</h1>
            <ul className="m-0 mt-4 list-none space-y-1.5 p-0">
              {PERKS.map((p) => (
                <li key={p} className="flex gap-2.5 text-[15px] leading-[1.45] text-ink-soft">
                  <span aria-hidden="true" className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-veradic" />
                  {p}
                </li>
              ))}
            </ul>

            <form onSubmit={handleSubmit} className="mt-6 space-y-5">
              <SiteInput
                label="Name"
                placeholder="First and last name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                maxLength={100}
                autoComplete="name"
              />
              <SiteInput
                label="School email"
                id="email"
                type="email"
                placeholder="you@school.org"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (error) setError("");
                }}
                required
                autoComplete="email"
                hint="We'll send a link here to confirm it's you."
              />
              <SitePasswordInput
                label="Password"
                placeholder="At least 8 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={8}
                autoComplete="new-password"
              />
              <SiteInput
                label="Where do you teach? (optional)"
                id="school-name"
                placeholder="Lincoln High School"
                value={schoolName}
                onChange={(e) => setSchoolName(e.target.value)}
                maxLength={200}
                autoComplete="organization"
              />

              {error && (
                <p className="m-0 text-sm font-semibold text-redpen" role="alert">
                  {error}
                </p>
              )}

              <div className="pt-1">
                <SiteSubmit loading={submitting}>Create my free account</SiteSubmit>
              </div>

              <p className="m-0 text-center text-sm leading-[1.5] text-ink-soft">
                By signing up, you agree to our{" "}
                <Link href="/terms" className="font-semibold text-veradic underline underline-offset-2 hover:text-veradic-dark">
                  Terms of Service
                </Link>{" "}
                and{" "}
                <Link href="/privacy" className="font-semibold text-veradic underline underline-offset-2 hover:text-veradic-dark">
                  Privacy Policy
                </Link>
                .
              </p>
              <p className="m-0 border-t border-hairline pt-4 text-center text-sm leading-[1.5] text-ink-soft">
                Bringing Veradic to a whole school or district?{" "}
                <Link href="/demo" className="font-semibold text-ink underline underline-offset-2 hover:text-veradic">
                  Book a demo
                </Link>
              </p>
            </form>
          </>
        )}
      </motion.div>
    </AuthShell>
  );
}
