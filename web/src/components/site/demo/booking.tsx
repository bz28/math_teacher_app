"use client";

import Cal, { getCalApi } from "@calcom/embed-react";
import { useEffect, useRef, useState } from "react";
import type { ContactLead } from "@/lib/api";
import type { CalLink } from "./cal-link";
import { CARD, DEMO_EMAIL, MAIL_LINK } from "./constants";
import { DemoForm, DemoSent, roleLabel } from "./demo-form";

/** If Cal.com's calendar hasn't shown by then (blocked, offline, down), we
 *  fall back to emailing them: their request already reached us. */
const EMBED_TIMEOUT_MS = 8000;

type Booked = { start: Date; end: Date };
type Step =
  | { at: "details"; lead?: ContactLead }
  | { at: "time"; lead: ContactLead }
  // auto: the calendar didn't load and we swapped on our own, maybe while
  // they read further down, so the card must not pull the page back up.
  | { at: "email"; lead: ContactLead; auto: boolean }
  | { at: "booked"; lead: ContactLead; booked: Booked };

/**
 * Book a demo with a calendar on the page: step 1 sends the lead (so it is
 * never lost, whatever happens next), step 2 is Cal.com's inline embed
 * prefilled with their name, email, and answers, and when Cal.com says the
 * booking went through we show our own confirmation. Cal.com sends the
 * invite, reminders, and reschedule links.
 */
export function DemoBooking({ link }: { link: CalLink }) {
  const [step, setStep] = useState<Step>({ at: "details" });

  if (step.at === "details") {
    return (
      <DemoForm
        initial={step.lead}
        autoFocus={Boolean(step.lead)}
        submitLabel="Choose a time →"
        onSent={(lead) => setStep({ at: "time", lead })}
        steps={<Steps current={1} />}
        footnote={
          <>
            Next you&rsquo;ll pick a time on our calendar. Rather write?{" "}
            <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>
          </>
        }
      />
    );
  }
  if (step.at === "email") return <DemoSent lead={step.lead} keepScroll={step.auto} />;
  if (step.at === "booked") return <DemoBooked lead={step.lead} booked={step.booked} />;
  return (
    <PickATime
      lead={step.lead}
      link={link}
      onBooked={(booked) => setStep({ at: "booked", lead: step.lead, booked })}
      onEmailInstead={(auto) => setStep({ at: "email", lead: step.lead, auto })}
      onEdit={() => setStep({ at: "details", lead: step.lead })}
    />
  );
}

function Steps({ current, done }: { current: 1 | 2; done?: string }) {
  const dot = "inline-flex h-[22px] w-[22px] flex-none items-center justify-center rounded-full text-xs font-extrabold";
  return (
    <ol aria-label="Booking steps" className="m-0 mb-4 flex list-none items-center gap-2.5 p-0 text-[13px] font-bold text-ink-soft">
      <li className="flex min-w-0 items-center gap-2.5" aria-current={current === 1 ? "step" : undefined}>
        <span className={`${dot} ${current === 1 ? "bg-veradic text-white" : "bg-[#EAF5EE] text-veradic-dark"}`}>
          {current === 1 ? "1" : "✓"}
        </span>
        <span className="truncate">{done ?? "Your details"}</span>
      </li>
      <li aria-hidden="true" className="h-[1.5px] w-7 flex-none bg-hairline" />
      <li className="flex flex-none items-center gap-2.5" aria-current={current === 2 ? "step" : undefined}>
        <span className={`${dot} ${current === 2 ? "bg-veradic text-white" : "bg-[#EFF6F1] text-ink-soft"}`}>2</span>
        Pick a time
      </li>
    </ol>
  );
}

function PickATime({
  lead,
  link,
  onBooked,
  onEmailInstead,
  onEdit,
}: {
  lead: ContactLead;
  link: CalLink;
  onBooked: (b: Booked) => void;
  onEmailInstead: (auto: boolean) => void;
  onEdit: () => void;
}) {
  // The form (and the button that had focus) is gone: focus the new step.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);

  // Callbacks change identity each render; the listeners read the latest.
  const handlers = useRef({ onBooked, onEmailInstead });
  useEffect(() => {
    handlers.current = { onBooked, onEmailInstead };
  });

  useEffect(() => {
    let ready = false;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      if (!ready && !cancelled) handlers.current.onEmailInstead(true);
    }, EMBED_TIMEOUT_MS);
    getCalApi().then((cal) => {
      if (cancelled) return;
      cal("ui", {
        theme: "light",
        hideEventTypeDetails: true,
        layout: "month_view",
        styles: { branding: { brandColor: "#0F6B4C" } },
      });
      cal("on", { action: "linkReady", callback: () => { ready = true; } });
      cal("on", { action: "linkFailed", callback: () => { if (!cancelled) handlers.current.onEmailInstead(true); } });
      cal("on", {
        action: "bookingSuccessfulV2",
        callback: (e) => {
          const { startTime, endTime } = e.detail.data;
          if (!cancelled && startTime && endTime) {
            handlers.current.onBooked({ start: new Date(startTime), end: new Date(endTime) });
          }
        },
      });
    });
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, []);

  // Prefilled so they never type twice; the answers ride along as notes,
  // which the organizer sees on the booking.
  const notes = [
    `School or district: ${lead.school_name}`,
    `Role: ${roleLabel(lead.role)}`,
    lead.topic ? `Teaching next: ${lead.topic}` : "",
  ].filter(Boolean).join("\n");

  return (
    <div className={CARD}>
      <Steps current={2} done={`${lead.contact_name} · ${lead.school_name}`} />
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 ref={heading} tabIndex={-1} className="m-0 text-[28px] font-black leading-[1.1] tracking-[-0.02em] outline-none">
          Pick a time
        </h2>
        <button type="button" onClick={onEdit} className={`${MAIL_LINK} bg-transparent p-0 text-[15px]`}>
          Edit details
        </button>
      </div>
      <Cal
        calLink={link.calLink}
        calOrigin={link.origin}
        config={{ name: lead.contact_name, email: lead.contact_email, notes, layout: "month_view", theme: "light" }}
        className="min-h-[420px] w-full overflow-auto"
        data-testid="cal-embed"
      />
      <p className="m-0 mt-4 text-sm leading-normal text-ink-soft">
        Times shown are the next two weeks. For a date not shown, or later, email{" "}
        <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>.{" "}
        None of these work?{" "}
        <button type="button" onClick={() => onEmailInstead(false)} className={`${MAIL_LINK} bg-transparent p-0`}>
          Email me some times instead
        </button>
        . Your request already reached us.
      </p>
    </div>
  );
}

function DemoBooked({ lead, booked }: { lead: ContactLead; booked: Booked }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const day = booked.start.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  const time = (d: Date) => d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  // formatToParts, not the formatted string's last word: some locales put the zone first.
  const zone = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" })
    .formatToParts(booked.start)
    .find((p) => p.type === "timeZoneName")?.value;
  const row = "flex items-center gap-3 text-[17px]";
  const icon = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, className: "h-5 w-5 flex-none text-veradic" } as const;
  return (
    <div role="status" className={CARD}>
      <div className="flex items-center gap-3">
        <span aria-hidden="true" className="flex h-9 w-9 flex-none items-center justify-center rounded-full bg-[#EAF5EE] font-extrabold text-veradic-dark">✓</span>
        <h2 ref={heading} tabIndex={-1} className="m-0 text-[28px] font-black leading-[1.1] tracking-[-0.02em] outline-none">
          Demo booked
        </h2>
      </div>
      <ul className="m-0 mt-5 flex list-none flex-col gap-3 p-0">
        <li className={row}>
          <svg {...icon}><rect x="3" y="4" width="18" height="18" rx="2" /><path d="M16 2v4M8 2v4M3 10h18" /></svg>
          <b>{day}</b>
        </li>
        <li className={row}>
          <svg {...icon}><circle cx="12" cy="12" r="10" /><path d="M12 6v6l4 2" /></svg>
          {time(booked.start)} – {time(booked.end)} {zone}
        </li>
        <li className={row}>
          <svg {...icon}><path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5" /><rect x="2" y="6" width="14" height="12" rx="2" /></svg>
          Google Meet &middot; link in the invite
        </li>
      </ul>
      <p className="m-0 mt-5 border-t border-hairline pt-4 text-[15px] leading-normal text-ink-soft">
        The invite is on its way to <b className="text-ink">{lead.contact_email}</b>. Bringing your admin? Forward
        the invite. Need another time? Use the reschedule link in it.
      </p>
    </div>
  );
}
