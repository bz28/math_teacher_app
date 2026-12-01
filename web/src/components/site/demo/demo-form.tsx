"use client";

import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";
import { SiteInput, SiteSubmit } from "@/components/site/form";
import { ApiError, contact, type ContactLead as DemoLead } from "@/lib/api";
import { CARD, DEMO_EMAIL, DEMO_MINUTES, MAIL_LINK } from "./constants";

type Role = DemoLead["role"];

const ROLES: { value: Role; label: string }[] = [
  { value: "teacher", label: "Teacher" },
  { value: "department_head", label: "Department head" },
  { value: "school_leader", label: "School leader" },
  { value: "district_leader", label: "District leader" },
];

export function roleLabel(role: Role): string {
  return ROLES.find((r) => r.value === role)?.label ?? role;
}

function sameDetails(a: DemoLead, b: DemoLead): boolean {
  return a.contact_name === b.contact_name && a.contact_email === b.contact_email
    && a.school_name === b.school_name && a.role === b.role && (a.topic ?? null) === (b.topic ?? null);
}

/** A mailto that carries what they typed, so a failed send costs them
 *  nothing: their mail app opens with the request already written. */
export function leadMailto(lead: DemoLead | null): string {
  const subject = "Book a demo";
  const lines = lead
    ? [
        `Name: ${lead.contact_name}`,
        `Email: ${lead.contact_email}`,
        `School or district: ${lead.school_name}`,
        `I'm a: ${roleLabel(lead.role)}`,
        lead.topic ? `Teaching next: ${lead.topic}` : "",
      ].filter(Boolean)
    : [];
  const body = ["I'd like to book a demo.", "", ...lines].join("\n");
  return `mailto:${DEMO_EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

/**
 * Step 1 of booking: who they are. Sends the lead (POST /contact/lead,
 * api/routes/contact.py), which emails the team, and hands it to
 * `onSent` only once the API said it took it. A failed send keeps what
 * they typed and says so, with a retry and a way to email it instead —
 * never a "Thank you" for a request we didn't get.
 */
export function DemoForm({
  submitLabel,
  footnote,
  onSent,
  nextStep,
  steps,
  initial,
  autoFocus = false,
}: {
  submitLabel: string;
  /** What they see after sending, so the team's email says what to expect. */
  nextStep: DemoLead["next_step"];
  footnote: ReactNode;
  onSent: (lead: DemoLead) => void;
  /** The step indicator above the title, when booking has a second step. */
  steps?: ReactNode;
  /** What they sent before, when they come back to edit it. */
  initial?: DemoLead;
  /** Focus the title on mount: when they come back to edit, the button that
   *  had focus is gone. */
  autoFocus?: boolean;
}) {
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (autoFocus) title.current?.focus();
  }, [autoFocus]);
  const [form, setForm] = useState({
    contact_name: initial?.contact_name ?? "",
    contact_email: initial?.contact_email ?? "",
    school_name: initial?.school_name ?? "",
    topic: initial?.topic ?? "",
  });
  const [role, setRole] = useState<Role | null>(initial?.role ?? null);
  const [submitting, setSubmitting] = useState(false);
  // A second click or Enter before React re-renders the disabled button
  // must not send a second lead.
  const inFlight = useRef(false);
  // `invalid`: the API refused the details (422), so the same send can't
  // succeed and "try again" would be a false promise.
  const [failed, setFailed] = useState<{ lead: DemoLead; invalid: boolean } | null>(null);

  const set = (key: keyof typeof form) => (e: ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [key]: e.target.value });

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!role || inFlight.current) return; // the radios are required; the browser stops this first
    const lead: DemoLead = {
      contact_name: form.contact_name.trim(),
      contact_email: form.contact_email.trim(),
      school_name: form.school_name.trim(),
      role,
      topic: form.topic.trim() || null,
      next_step: nextStep,
      edited: Boolean(initial),
    };
    // Back from the calendar with nothing changed: the team already has
    // these details, so don't email them again.
    if (initial && sameDetails(initial, lead)) {
      onSent(initial);
      return;
    }
    inFlight.current = true;
    setSubmitting(true);
    setFailed(null);
    try {
      await contact.submitLead(lead);
      onSent(lead);
    } catch (err) {
      setFailed({ lead, invalid: err instanceof ApiError && err.status === 422 });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} aria-labelledby="demo-form-title" className={CARD}>
      {steps}
      <h2 id="demo-form-title" ref={title} tabIndex={-1} className="outline-none m-0 mb-6 text-[28px] font-black leading-[1.1] tracking-[-0.02em]">
        Book a {DEMO_MINUTES}-minute demo
      </h2>
      <div className="flex flex-col gap-[18px]">
        {/* pattern: required alone lets whitespace through, which trims to "" and the API refuses. */}
        <SiteInput label="Your name" name="name" autoComplete="name" required maxLength={200} pattern=".*\S.*" title="Enter your name"
          value={form.contact_name} onChange={set("contact_name")} placeholder="Jordan Rivera" />
        <SiteInput label="Work email" type="email" name="email" autoComplete="email" required
          value={form.contact_email} onChange={set("contact_email")} placeholder="jrivera@yourdistrict.org" />
        <SiteInput label="School or district" name="organization" autoComplete="organization" required maxLength={200} pattern=".*\S.*" title="Enter your school or district"
          value={form.school_name} onChange={set("school_name")} placeholder="Lincoln High School" />
        <fieldset className="m-0 border-0 p-0">
          <legend className="p-0 text-[15px] font-bold text-ink">I&rsquo;m a&hellip;</legend>
          <div className="mt-2 grid grid-cols-2 gap-2">
            {ROLES.map((r) => (
              <label
                key={r.value}
                className="flex cursor-pointer items-center rounded-[6px] border-[1.5px] border-[#8A919C] bg-[#FBFAF6] px-3 py-[11px] text-[15px] font-semibold text-ink transition-colors hover:border-ink has-[:checked]:border-veradic has-[:checked]:bg-[#EAF5EE] has-[:checked]:text-veradic-dark has-[:checked]:shadow-[inset_0_0_0_1px_var(--color-veradic)] has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-veradic"
              >
                <input
                  type="radio"
                  name="role"
                  value={r.value}
                  checked={role === r.value}
                  onChange={() => setRole(r.value)}
                  required
                  className="sr-only"
                />
                {r.label}
              </label>
            ))}
          </div>
        </fieldset>
        <div>
          <label htmlFor="topic" className="block text-[15px] font-bold text-ink">
            What are you teaching next?{" "}
            <span className="font-medium text-ink-soft">(optional)</span>
          </label>
          <input
            id="topic"
            name="topic"
            maxLength={300}
            value={form.topic}
            onChange={set("topic")}
            placeholder="Algebra 2, ch. 5: quadratic functions"
            className="mt-2 block w-full rounded-[6px] border-[1.5px] border-[#8A93A0] bg-[#FBFAF6] px-3.5 py-3 text-base font-medium text-ink transition-colors placeholder:font-normal placeholder:text-[#646D79] focus:border-veradic"
          />
        </div>
      </div>
      <div className="mt-7">
        <SiteSubmit loading={submitting}>
          {submitting ? "Sending…" : failed && !failed.invalid ? "Try again" : submitLabel}
        </SiteSubmit>
      </div>
      {failed && (
        <p role="alert" className="m-0 mt-4 rounded-[6px] border-[1.5px] border-redpen bg-[#FDF1EF] px-4 py-3 text-[15px] leading-normal text-ink">
          {failed.invalid ? (
            <><b>We couldn&rsquo;t accept those details.</b> Check your email address and fix it, or{" "}</>
          ) : (
            <><b>That didn&rsquo;t send.</b> Your details are still here, so try again, or{" "}</>
          )}
          <a href={leadMailto(failed.lead)} className={MAIL_LINK}>
            email it to {DEMO_EMAIL}
          </a>{" "}
          instead.
        </p>
      )}
      <p className="m-0 mt-4 text-sm leading-normal text-ink-soft">{footnote}</p>
    </form>
  );
}

/** Shown in place of the form once the lead is sent. role="status" so it is announced. */
export function DemoSent({ lead, keepScroll = false }: { lead: DemoLead; keepScroll?: boolean }) {
  // The form, and the button that had focus, are gone: move focus here so
  // keyboard users aren't lost, and so the (shorter) card scrolls into view
  // for someone who had scrolled down to the submit button.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus({ preventScroll: keepScroll }), [keepScroll]);
  return (
    <div role="status" className={CARD}>
      <h2 ref={heading} tabIndex={-1} className="m-0 outline-none text-[28px] font-black leading-[1.1] tracking-[-0.02em]">
        Got it, {lead.contact_name.split(/\s+/)[0]}.
      </h2>
      <p className="m-0 mt-3 text-lg leading-relaxed text-ink-soft">
        Within one school day, we&rsquo;ll email <b className="text-ink">{lead.contact_email}</b> a few
        times for your {DEMO_MINUTES}-minute demo. Reply with the one that suits you.
      </p>
      <p className="m-0 mt-4 text-sm leading-normal text-ink-soft">
        Wrong address, or something to add? Write to{" "}
        <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>.
      </p>
    </div>
  );
}
