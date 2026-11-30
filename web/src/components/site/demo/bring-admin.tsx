"use client";

import { useState } from "react";
import { DEMO_MINUTES } from "./constants";
import { Band } from "./sections";

const SUBJECT = `A responsible way to handle AI in our math classes, ${DEMO_MINUTES} minutes?`;
/** The note, in blocks: a paragraph, or a list of points. */
const NOTE: (string | string[])[] = [
  "Hi, students are already using AI on homework, and we can't easily tell who actually understands their work. I've been looking at Veradic, which uses AI responsibly on our side instead:",
  [
    "It checks understanding: after submitting, each student briefly explains their own work, so we see who really gets it and who may have copied.",
    "It helps students who are stuck without handing them the answer.",
    "It saves teacher time: it writes homework from what we're teaching and grades handwritten work. Teachers approve every grade.",
  ],
  "Student data stays ours: they act as a FERPA school official, never train AI on student work, and sign our DPA.",
  `They do a ${DEMO_MINUTES}-minute demo: veradicai.com/demo. Could you join me?`,
];
const BODY = NOTE.map((b) => (typeof b === "string" ? b : b.map((x) => `- ${x}`).join("\n"))).join("\n\n");

const BUTTON =
  "inline-flex items-center gap-2 whitespace-nowrap rounded-[6px] border-[1.5px] border-ink bg-white px-[18px] py-3 text-[15px] font-extrabold text-ink transition-colors hover:bg-ink hover:text-white";
const ICON = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, className: "h-[18px] w-[18px]" } as const;

/**
 * For the teacher whose principal signs: a ready note they send from their
 * own mail app (mailto) or paste anywhere. We never email anyone on their
 * behalf.
 */
export function BringYourAdmin() {
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const text = `Subject: ${SUBJECT}\n\n${BODY}`;
  const mailto = `mailto:?subject=${encodeURIComponent(SUBJECT)}&body=${encodeURIComponent(BODY)}`;

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  }

  return (
    <Band labelledBy="demo-admin">
      <div className="grid items-start gap-10 lg:grid-cols-2 lg:gap-16">
        <div className="flex flex-col gap-[18px]">
          <p className="m-0 text-sm font-extrabold uppercase tracking-[0.1em] text-redpen">Teacher?</p>
          <h2 id="demo-admin" className="site-h2 !text-[32px] md:!text-[40px]">Bring your principal or district lead.</h2>
          <p className="m-0 max-w-[34em] text-lg leading-[1.55] text-[#2E3B34]">
            Schools adopt Veradic for a department or a district, and someone above you usually signs. Send them this
            note, or just add them to the invite once you&rsquo;ve booked.
          </p>
          <div className="flex flex-wrap gap-3">
            <a href={mailto} className={BUTTON}>
              <svg {...ICON}><path d="m22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7" /><rect x="2" y="4" width="20" height="16" rx="2" /></svg>
              Email it to my admin
            </a>
            <button type="button" onClick={copy} className={BUTTON}>
              <svg {...ICON}><rect width="14" height="14" x="8" y="8" rx="2" ry="2" /><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" /></svg>
              {copied === "yes" ? "Copied" : "Copy the note"}
            </button>
          </div>
          <p aria-live="polite" className="m-0 min-h-[1.5em] text-sm text-ink-soft">
            {copied === "yes" && "The note is on your clipboard."}
            {copied === "no" && "Couldn’t copy here. Select the note and copy it by hand."}
          </p>
        </div>
        <figure className="m-0 flex flex-col gap-3 rounded-[10px] border border-hairline bg-white px-7 py-6 text-[15px] leading-[1.55] text-[#22302A]">
          <figcaption className="text-[13px] text-ink-soft">
            Subject: <b className="text-ink">{SUBJECT}</b>
          </figcaption>
          {NOTE.map((b, i) =>
            typeof b === "string" ? (
              <p key={i} className="m-0">{b}</p>
            ) : (
              <ul key={i} className="m-0 flex list-disc flex-col gap-1.5 pl-5">
                {b.map((x) => <li key={x}>{x}</li>)}
              </ul>
            ),
          )}
        </figure>
      </div>
    </Band>
  );
}
