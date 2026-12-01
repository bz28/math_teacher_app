"use client";

import Cal, { getCalApi } from "@calcom/embed-react";
import { useEffect, useRef, useState } from "react";
import { contact, type ContactLead, type LeadOutcome } from "@/lib/api";
import type { CalLink } from "./cal-link";
import { CARD, DEMO_EMAIL, DEMO_MINUTES, MAIL_LINK } from "./constants";
import { DemoForm, roleLabel } from "./demo-form";

/** If Cal.com's calendar hasn't shown by then (blocked, offline, down), we
 *  fall back to emailing them: their request already reached us. */
const EMBED_TIMEOUT_MS = 8000;

/** Where they are survives a reload in the same tab, so coming back to the
 *  page doesn't ask them to send the request (and us the lead) again. */
const SAVED = "veradic-demo-booking";

type Booked = { start: string; end: string };
/** Where the card goes once a lead is in: the calendar, or one of its ends. */
type After = "time" | "other_times" | "calendar_failed";
type Step =
  // back: where "Edit details" came from, and goes back to once sent.
  | { at: "details"; lead?: ContactLead; back?: After }
  | { at: "time"; lead: ContactLead }
  // opened: reached by clicking the email link, so their mail app should
  // have just opened (not after a reload or an edit).
  | { at: "other_times"; lead: ContactLead; opened?: boolean }
  // The calendar didn't draw in time; we swapped on our own, maybe while
  // they read further down, so the card must not pull the page back up.
  | { at: "calendar_failed"; lead: ContactLead }
  | { at: "booked"; lead: ContactLead; booked: Booked };

function loadSaved(): Step | null {
  try {
    const v = JSON.parse(sessionStorage.getItem(SAVED) ?? "null") as Step | null;
    return v && v.lead && ["details", "time", "other_times", "calendar_failed", "booked"].includes(v.at) ? v : null;
  } catch {
    return null;
  }
}

/** Tell the team how the calendar ended. Best effort: the lead they
 *  already have says to follow up if nothing comes after it. */
function report(lead: ContactLead, outcome: LeadOutcome["outcome"], booked?: Booked) {
  contact
    .reportOutcome({
      contact_name: lead.contact_name,
      contact_email: lead.contact_email,
      school_name: lead.school_name,
      outcome,
      start_time: booked?.start ?? null,
    })
    .catch(() => {});
}

/**
 * Book a demo with a calendar on the page: step 1 sends the lead (so it is
 * never lost, whatever happens next), step 2 is Cal.com's inline embed
 * prefilled with their name, email, and answers. Every way step 2 can end
 * gets its own card naming their email and what happens next, and a second
 * email tells the team which it was. Cal.com sends the invite, reminders,
 * and reschedule links.
 */
export function DemoBooking({ link }: { link: CalLink }) {
  // Lives across every step, so a swap they didn't cause (the calendar
  // failing) is announced even when focus stays where they moved on to: a
  // live region that appears already filled often goes unread.
  const [news, setNews] = useState("");
  return (
    <>
      <BookingSteps link={link} onNews={setNews} />
      <p role="status" className="sr-only">{news}</p>
    </>
  );
}

function BookingSteps({ link, onNews }: { link: CalLink; onNews: (news: string) => void }) {
  const [step, setStep] = useState<Step>({ at: "details" });
  // Restored from a reload: show it as it was, without moving focus or scroll.
  const [restored, setRestored] = useState(false);

  useEffect(() => {
    const saved = loadSaved();
    if (saved) {
      // sessionStorage only exists in the browser, so this can't be the
      // initial state without a hydration mismatch.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setStep(saved);
      setRestored(true);
    }
  }, []);
  useEffect(() => {
    try {
      if (step.lead) sessionStorage.setItem(SAVED, JSON.stringify(step));
      else sessionStorage.removeItem(SAVED);
    } catch {
      // Private mode or storage full: a reload just starts over.
    }
  }, [step]);

  const go = (next: Step) => {
    setRestored(false);
    setStep(next);
  };
  const focus = restored ? "none" : "scroll";

  if (step.at === "details") {
    const back = step.back ?? "time";
    return (
      <DemoForm
        // Remount on restore: the form reads `initial` only when it mounts.
        key={restored ? "restored" : "live"}
        initial={step.lead}
        autoFocus={Boolean(step.lead) && !restored}
        submitLabel={back === "time" ? "Choose a time →" : "Save details"}
        nextStep={back === "time" ? "calendar" : "send_times"}
        onSent={(lead) => go({ at: back, lead })}
        steps={<Steps current={1} />}
        footnote={
          <>
            {back === "time"
              ? "Next you’ll pick a time on our calendar."
              : "We’ll reply to the address above."}{" "}
            Rather write?{" "}
            <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>
          </>
        }
      />
    );
  }
  const edit = () => go({ at: "details", lead: step.lead, back: step.at === "booked" ? undefined : step.at });
  if (step.at === "other_times") {
    return (
      <SendUsTimes
        lead={step.lead}
        focus={focus}
        justOpened={Boolean(step.opened) && !restored}
        onCalendar={() => go({ at: "time", lead: step.lead })}
        onEdit={edit}
      />
    );
  }
  if (step.at === "calendar_failed") {
    return <SendUsTimes lead={step.lead} focus={restored ? "none" : "keep"} calendarFailed onEdit={edit} />;
  }
  if (step.at === "booked") {
    return <DemoBooked lead={step.lead} booked={step.booked} focus={focus} onStartOver={() => go({ at: "details" })} />;
  }
  const lead = step.lead;
  return (
    <PickATime
      lead={lead}
      link={link}
      focus={focus}
      onBooked={(booked) => {
        report(lead, "booked", booked);
        go({ at: "booked", lead, booked });
      }}
      onEmailInstead={(auto) => {
        report(lead, auto ? "calendar_failed" : "wants_other_times");
        if (auto) onNews(`The calendar didn’t load. Email us times that work for you, and we’ll reply to ${lead.contact_email}.`);
        go(auto ? { at: "calendar_failed", lead } : { at: "other_times", lead, opened: true });
      }}
      onEdit={edit}
    />
  );
}

/** How a new card takes focus: "scroll" brings it into view; "keep" is a
 *  swap they didn't ask for, so it leaves the page where it is and takes
 *  focus only if focus was lost with the old card (not if they've moved on
 *  down the page); "none" doesn't move focus at all (restored on reload). */
type Focus = "scroll" | "keep" | "none";

function useFocusOnShow(focus: Focus) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (focus === "none") return;
    if (focus === "keep" && document.activeElement && document.activeElement !== document.body) return;
    ref.current?.focus({ preventScroll: focus === "keep" });
  }, [focus]);
  return ref;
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
  focus,
}: {
  lead: ContactLead;
  link: CalLink;
  onBooked: (b: Booked) => void;
  onEmailInstead: (auto: boolean) => void;
  onEdit: () => void;
  focus: Focus;
}) {
  // The form (and the button that had focus) is gone: focus the new step.
  const heading = useFocusOnShow(focus);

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
            handlers.current.onBooked({ start: new Date(startTime).toISOString(), end: new Date(endTime).toISOString() });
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
        Times shown are the next two weeks. None of these work, or need a later date?{" "}
        {/* Opens their mail app with the email to us written; the card
            then shows the address to copy, in case no mail app opened. */}
        <a href={timesMailto(lead)} onClick={() => onEmailInstead(false)} className={MAIL_LINK}>
          Email us times that work
        </a>
        . Your request already reached us.
      </p>
    </div>
  );
}

function DemoBooked({ lead, booked, focus, onStartOver }: {
  lead: ContactLead;
  booked: Booked;
  focus: Focus;
  onStartOver: () => void;
}) {
  const heading = useFocusOnShow(focus);
  const start = new Date(booked.start);
  const day = start.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  const time = (d: Date) => d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  // formatToParts, not the formatted string's last word: some locales put the zone first.
  const zone = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" })
    .formatToParts(start)
    .find((p) => p.type === "timeZoneName")?.value;
  const row = "flex items-center gap-3 text-[17px]";
  const icon = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, className: "h-5 w-5 flex-none text-veradic" } as const;
  return (
    <div data-testid="demo-card" className={CARD}>
      {/* The live region is just the news, not the card's buttons and links. */}
      <div role="status" className="flex items-center gap-3">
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
          {time(start)} – {time(new Date(booked.end))} {zone}
        </li>
        <li className={row}>
          <svg {...icon}><path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5" /><rect x="2" y="6" width="14" height="12" rx="2" /></svg>
          Google Meet &middot; link in the invite
        </li>
      </ul>
      <p className="m-0 mt-5 border-t border-hairline pt-4 text-[15px] leading-normal text-ink-soft">
        Cal.com is emailing the invite to <b className="text-ink">{lead.contact_email}</b>, with the Meet link and a
        link to reschedule. Bringing your admin? Forward the invite to them.
      </p>
      <p className="m-0 mt-3 text-sm leading-normal text-ink-soft">
        No invite in a few minutes? Check spam, or write to{" "}
        <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>.{" "}
        Booking for someone else?{" "}
        <button type="button" onClick={onStartOver} className={`${MAIL_LINK} bg-transparent p-0`}>Start over</button>
      </p>
    </div>
  );
}

/** An email to us, written for them: who they are, and a blank bullet for
 *  the days and times that work, whatever date they need. */
export function timesMailto(lead: ContactLead): string {
  const school = lead.school_name.trim();
  const subject = school ? `Scheduling a Veradic demo, ${school}` : "Scheduling a Veradic demo";
  const body = [
    "Hi Veradic team,",
    "",
    "I'd like to set up a demo. These days and times work for me:",
    "",
    "- ",
    "",
    [lead.contact_name, school].filter(Boolean).join(", "),
  ].join("\n");
  return `mailto:${DEMO_EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

/**
 * The calendar won't do: none of its times work (they chose to email us,
 * and their mail app should have opened) or it didn't load. Either way
 * their request is in; they send us times, and we confirm by email. The
 * address and a Copy button cover a browser with no mail app (Gmail on
 * the web).
 */
function SendUsTimes({
  lead,
  focus,
  calendarFailed = false,
  justOpened = false,
  onCalendar,
  onEdit,
}: {
  lead: ContactLead;
  focus: Focus;
  calendarFailed?: boolean;
  /** They just clicked the email link, so their mail app should be open. */
  justOpened?: boolean;
  onCalendar?: () => void;
  onEdit: () => void;
}) {
  const heading = useFocusOnShow(focus);
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const first = lead.contact_name.split(/\s+/)[0];
  const link = `${MAIL_LINK} bg-transparent p-0`;
  const mailto = timesMailto(lead);

  async function copy() {
    try {
      await navigator.clipboard.writeText(DEMO_EMAIL);
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  }

  return (
    <div data-testid="demo-card" className={CARD}>
      {/* The live region is just the news, not the card's buttons and links. */}
      {/* The calendar failing is announced by DemoBooking's own region. */}
      <div role={calendarFailed ? undefined : "status"}>
        <h2 ref={heading} tabIndex={-1} className="m-0 text-[28px] font-black leading-[1.1] tracking-[-0.02em] outline-none">
          {calendarFailed ? "The calendar didn’t load." : `Send us times that work, ${first}.`}
        </h2>
        <p className="m-0 mt-3 text-lg leading-relaxed text-ink-soft">
          {calendarFailed && <>Your request still reached us, {first}. </>}
          {justOpened ? (
            <>Your email app should have opened with a message to us. Add a few times that work for you, any date, and send it. We&rsquo;ll reply to </>
          ) : (
            <>Email us a few times that work for you, any date, and we&rsquo;ll reply to </>
          )}
          <b className="text-ink">{lead.contact_email}</b> to confirm your {DEMO_MINUTES}-minute demo.
        </p>
      </div>
      <a
        href={mailto}
        className="mt-5 inline-flex items-center gap-2 rounded-[6px] bg-veradic px-[18px] py-3 text-[15px] font-extrabold text-white transition-colors hover:bg-veradic-dark"
      >
        {justOpened ? "Open the email again" : "Email us your times"}
      </a>
      <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-[15px] text-ink-soft">
        <span>
          {justOpened ? "Didn’t open?" : "No email app?"} Email <b className="text-ink">{DEMO_EMAIL}</b>
        </span>
        <button
          type="button"
          onClick={copy}
          className="rounded-[6px] border-[1.5px] border-ink bg-white px-3 py-1 text-sm font-extrabold text-ink transition-colors hover:bg-ink hover:text-white"
        >
          {copied === "yes" ? "Copied" : "Copy address"}
        </button>
      </div>
      <p aria-live="polite" className="m-0 mt-1 min-h-[1.25em] text-sm text-ink-soft">
        {copied === "yes" && "The address is on your clipboard."}
        {copied === "no" && "Couldn’t copy here. Select the address and copy it by hand."}
      </p>
      <p className="m-0 mt-2 flex flex-wrap gap-x-5 gap-y-2 text-sm">
        {onCalendar && (
          <button type="button" onClick={onCalendar} className={link}>Back to the calendar</button>
        )}
        <button type="button" onClick={onEdit} className={link}>Wrong email? Edit your details</button>
      </p>
    </div>
  );
}
