import Link from "next/link";
import type { ReactNode } from "react";
import { MAIL_LINK } from "./constants";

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
