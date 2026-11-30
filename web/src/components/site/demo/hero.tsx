import type { ReactNode } from "react";
import { LogoMark } from "@/components/landing/board/logo-mark";
import { DEMO_MINUTES } from "./constants";

/** What the call shows: one short phrase per part of the product. */
const SEE = [
  { title: "Problem generation", body: "homework from your topic, with worked solutions, checked before you see it." },
  { title: "Grading", body: "handwritten work graded in minutes; you approve every grade." },
  { title: "Integrity & tutoring", body: "a quick check that students understand their own work, and help when they’re stuck." },
];

/**
 * The sun band: the pitch on the left, the booking card on the right. On a
 * phone the card comes right after the headline, before the list, so the
 * one thing to do is on the first screen.
 */
export function DemoHero({ card }: { card: ReactNode }) {
  return (
    <section className="bg-sun">
      <div className="mx-auto grid max-w-[1200px] grid-cols-[minmax(0,1fr)] items-start gap-x-[72px] gap-y-10 px-4 pb-20 pt-12 md:px-8 md:pb-24 md:pt-14 lg:grid-cols-[minmax(0,1fr)_minmax(0,520px)] lg:grid-rows-[auto_1fr]">
        <div className="flex flex-col gap-6 lg:col-start-1 lg:row-start-1">
          <p className="m-0 text-sm font-extrabold uppercase tracking-[0.1em] text-veradic-dark">
            For math teachers, departments, and districts
          </p>
          <h1 className="site-h1">See Veradic for your class.</h1>
          <p className="m-0 max-w-[34em] text-lg leading-[1.55] text-[#2E3B34] md:text-xl">
            A {DEMO_MINUTES}-minute video call. Bring a topic you&rsquo;re teaching if you like.
          </p>
          <p className="m-0 max-w-[34em] text-base font-bold leading-normal">
            Every grade is approved by the teacher before students see it.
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
                On Google Meet, at a time that suits you, after school included
              </span>
            </div>
          </div>

          <div>
            <h2 className="m-0 text-sm font-extrabold uppercase tracking-[0.08em]">What you&rsquo;ll see</h2>
            <ul className="m-0 mt-3 list-none border-t-[1.5px] border-ink/25 p-0">
              {SEE.map((x) => (
                <li key={x.title} className="border-b-[1.5px] border-ink/10 py-3.5 text-base text-[#2E3B34]">
                  <b className="text-[17px] text-ink">{x.title}:</b> {x.body}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
