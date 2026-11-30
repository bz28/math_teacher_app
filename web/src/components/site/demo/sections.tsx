import Link from "next/link";
import type { ReactNode } from "react";
import { DEMO_EMAIL, DEMO_MINUTES, MAIL_LINK } from "./constants";

/** One band of the page under the hero; bands alternate white and mint.
 *  `labelledBy` is the id of the band's own h2, so the landmark's name is
 *  the heading people see. */
export function Band({ tint, labelledBy, children }: { tint?: boolean; labelledBy: string; children: ReactNode }) {
  return (
    <section aria-labelledby={labelledBy} className={tint ? "bg-paper-2" : "bg-white"}>
      <div className="mx-auto flex max-w-[1200px] flex-col gap-9 px-4 py-16 md:px-8 md:py-20">{children}</div>
    </section>
  );
}

const H2 = "site-h2 !text-[32px] md:!text-[40px]";

/** No school is named: the proof stands on what the pilot measured. */
const PROOF = [
  { big: "99%", body: "of AI-written homework problems kept by teachers, without edits to the problem." },
  { big: "12.8% → 5.1%", body: "handwriting misreads after this fall’s reading fixes, measured on real student pages." },
  { big: "Every grade", body: "is seen and approved by the teacher. Nothing posts to students on its own." },
];

export function DemoProof() {
  return (
    <Band labelledBy="demo-proof">
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
        <h2 id="demo-proof" className={H2}>What teachers in the pilot saw</h2>
        <span className="text-[15px] text-ink-soft">Pilot with high school math classes, fall 2026</span>
      </div>
      {/* Three across only once each nowrap figure fits its column. */}
      <div className="grid border-t-2 border-ink lg:grid-cols-3">
        {PROOF.map((p) => (
          <div key={p.big} className="flex flex-col gap-2.5 pb-2 pr-8 pt-7">
            <span className="whitespace-nowrap font-[family-name:var(--font-site-display)] text-[44px] font-extrabold leading-none tracking-[-0.03em] tabular-nums lg:text-[40px] xl:text-[48px]">
              {p.big}
            </span>
            <p className="m-0 max-w-[30em] text-base leading-normal text-[#33413A]">{p.body}</p>
          </div>
        ))}
      </div>
    </Band>
  );
}

const ICON = "h-6 w-6 text-veradic";
const svg = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, className: ICON } as const;

/** Each line is a claim the Trust page already makes (web/src/app/(legal)/trust). */
const PRIVACY = [
  {
    title: "FERPA school official",
    body: "We act under the district’s direction; education records stay under its control.",
    icon: <svg {...svg}><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /><path d="m9 12 2 2 4-4" /></svg>,
  },
  {
    title: "Never trains AI",
    body: "Student work, chats, and grades are never used to train models, ours or anyone’s.",
    icon: <svg {...svg}><circle cx="12" cy="12" r="10" /><path d="M4.929 4.929 19.07 19.071" /></svg>,
  },
  {
    title: "We sign your DPA",
    body: "Including the National DPA template, NY Ed Law §2-d, SOPIPA, and SOPPA addenda.",
    icon: <svg {...svg}><path d="M14.364 13.634a2 2 0 0 0-.506.854l-.837 2.87a.5.5 0 0 0 .62.62l2.87-.837a2 2 0 0 0 .854-.506l4.013-4.009a1 1 0 0 0-3.004-3.004z" /><path d="M14.487 7.858A1 1 0 0 1 14 7V2" /><path d="M20 19.645V20a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l2.516 2.516" /><path d="M8 18h1" /></svg>,
  },
  {
    title: "Scoped access",
    body: "Teachers see only their sections; students see only their own work.",
    icon: <svg {...svg}><rect width="18" height="11" x="3" y="11" rx="2" ry="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></svg>,
  },
];

export function DemoPrivacy() {
  return (
    <Band tint labelledBy="demo-privacy">
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
        <h2 id="demo-privacy" className={H2}>Student data stays the district&rsquo;s.</h2>
        <Link href="/trust" className={`${MAIL_LINK} whitespace-nowrap text-base`}>
          Read the Trust page &rarr;
        </Link>
      </div>
      <ul className="m-0 grid list-none gap-7 p-0 sm:grid-cols-2 lg:grid-cols-4">
        {PRIVACY.map((p) => (
          <li key={p.title} className="flex flex-col gap-2">
            {p.icon}
            <b className="text-lg">{p.title}</b>
            <p className="m-0 text-[15.5px] leading-normal text-[#33413A]">{p.body}</p>
          </li>
        ))}
      </ul>
    </Band>
  );
}

const FAQ: { q: string; a: ReactNode }[] = [
  {
    q: "Who should come?",
    a: "Whoever grades the homework, and whoever would approve a pilot. Teachers book alone all the time; add your admin to the invite whenever you like.",
  },
  {
    q: "Do I need to prepare anything?",
    a: "No. A chapter or topic you’re teaching makes it concrete. If you’d like to see grading on real handwriting, bring a page of your own worked answers, not a student’s.",
  },
  {
    q: "Is this a sales pitch?",
    a: `It’s the product, run live on your material. If it isn’t a fit, you’ll know in ${DEMO_MINUTES} minutes, and so will we.`,
  },
  {
    q: "Need a different time, or a later date?",
    a: (
      <>
        Email{" "}
        <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>{" "}
        with a few times that suit you, and we&rsquo;ll write back within one school day.
      </>
    ),
  },
];

export function DemoFaq() {
  return (
    <Band tint labelledBy="demo-faq">
      <h2 id="demo-faq" className={H2}>Before you book</h2>
      <dl className="m-0 border-t-[1.5px] border-hairline">
        {FAQ.map((f) => (
          <div key={f.q} className="flex flex-col gap-2 border-b-[1.5px] border-hairline py-5">
            <dt className="text-lg font-bold">{f.q}</dt>
            <dd className="m-0 max-w-[46em] text-base leading-[1.55] text-[#33413A]">{f.a}</dd>
          </div>
        ))}
      </dl>
    </Band>
  );
}
