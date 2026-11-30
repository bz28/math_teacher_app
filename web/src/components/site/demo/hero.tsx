import type { ReactNode } from "react";
import { LogoMark } from "@/components/landing/board/logo-mark";
import { DEMO_MINUTES } from "./constants";

/** The call, minute by minute: what the buyer gets for their half hour. */
const AGENDA = [
  { at: "0–3 min", title: "Your class.", body: "What you teach, how you grade now." },
  { at: "3–12", title: "Homework from your chapter.", body: "Problems and worked solutions, checked before you see them." },
  { at: "12–20", title: "Submit it as a student.", body: "A photo of handwritten work, then the understanding check." },
  { at: "20–30", title: "Grade it with your rules.", body: "Approve every grade; see who needs help first. Then your questions." },
];

/**
 * The sun band: the pitch on the left, the booking card on the right. On a
 * phone the card comes right after the headline, before the agenda, so the
 * one thing to do is on the first screen.
 */
export function DemoHero({ card }: { card: ReactNode }) {
  return (
    <section className="bg-sun">
      <div className="mx-auto grid max-w-[1200px] items-start gap-x-[72px] gap-y-10 px-4 pb-20 pt-12 md:px-8 md:pb-24 md:pt-14 lg:grid-cols-[minmax(0,1fr)_minmax(0,520px)] lg:grid-rows-[auto_1fr]">
        <div className="flex flex-col gap-6 lg:col-start-1 lg:row-start-1">
          <p className="m-0 text-sm font-extrabold uppercase tracking-[0.1em] text-veradic-dark">
            For math teachers, departments, and districts
          </p>
          <h1 className="site-h1">See Veradic on your own chapter.</h1>
          <p className="m-0 max-w-[34em] text-lg leading-[1.55] text-[#2E3B34] md:text-xl">
            A {DEMO_MINUTES}-minute video call. Bring a chapter you&rsquo;re teaching; we run the whole loop on it
            live, from homework to grades.
          </p>
        </div>

        <div className="w-full lg:col-start-2 lg:row-span-2 lg:row-start-1">{card}</div>

        <div className="flex flex-col gap-7 lg:col-start-1 lg:row-start-2">
          <div className="flex items-center gap-3.5">
            <span className="flex h-12 w-12 flex-none items-center justify-center rounded-full bg-white text-ink">
              <LogoMark width={26} />
            </span>
            <div className="flex flex-col gap-0.5">
              <b className="text-base">With the team that builds Veradic</b>
              <span className="text-[15px] text-[#2E3B34]">
                Google Meet &middot; times in your time zone, after school included
              </span>
            </div>
          </div>

          <div>
            <h2 className="m-0 text-sm font-extrabold uppercase tracking-[0.08em]">
              What happens in the {DEMO_MINUTES} minutes
            </h2>
            <ol className="m-0 mt-3 list-none border-t-[1.5px] border-ink/25 p-0">
              {AGENDA.map((a) => (
                <li
                  key={a.at}
                  className="grid grid-cols-[76px_1fr] items-baseline gap-4 border-b-[1.5px] border-ink/10 py-3.5 sm:grid-cols-[92px_1fr]"
                >
                  <span className="whitespace-nowrap font-hand text-[22px] text-[#9E2722]">{a.at}</span>
                  <span>
                    <b className="text-[17px]">{a.title}</b>{" "}
                    <span className="text-base text-[#2E3B34]">{a.body}</span>
                  </span>
                </li>
              ))}
            </ol>
          </div>
        </div>
      </div>
    </section>
  );
}
