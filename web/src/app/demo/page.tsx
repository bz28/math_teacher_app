"use client";

import { useState } from "react";
import { SkipToMainLink } from "@/components/shared/skip-to-main-link";
import { Navbar } from "@/components/landing/navbar";
import { Footer } from "@/components/landing/footer";
import { DemoForm, DemoSent, MAIL_LINK } from "@/components/site/demo/demo-form";
import { DEMO_EMAIL, DEMO_MINUTES } from "@/components/site/demo/constants";
import type { ContactLead } from "@/lib/api";

/**
 * Book a demo, in the notebook design: what the call is on the left, the
 * request form on a white sheet on the right.
 *
 * The form sends a contact lead (POST /contact/lead, api/routes/contact.py),
 * which emails the team; the team then emails back to set a time. There is
 * no calendar step, so the copy says exactly that. A failed send says so
 * (DemoForm) rather than thanking them for a request we never got.
 */

const STEPS = [
  {
    title: "We write homework from your chapter.",
    body: "Problems and worked solutions, checked first.",
  },
  {
    title: "You submit it as a student.",
    body: "See the understanding check from their side.",
  },
  {
    title: "You grade it with your rules.",
    body: "Write a rule, watch the draft grade use it.",
  },
];

export default function DemoPage() {
  const [sent, setSent] = useState<ContactLead | null>(null);

  return (
    <div className="site site-page flex min-h-full flex-1 flex-col">
      <SkipToMainLink />
      <Navbar />
      <main id="main-content" className="flex-1">
        <section className="bg-sun">
      <div className="mx-auto flex max-w-[1200px] flex-wrap items-start gap-x-20 gap-y-14 px-4 pb-20 pt-12 md:px-8 md:pb-28 md:pt-14">
          <div className="min-w-0 flex-[1_1_440px]">
            <h1 className="site-h1">See Veradic on your own chapter.</h1>
            <p className="mt-6 max-w-[30em] text-lg leading-[1.55] text-ink-soft md:text-xl">
              A {DEMO_MINUTES}-minute call with the team that builds it. Bring a chapter
              you&rsquo;re teaching and we&rsquo;ll run it live.
            </p>
            <ol className="m-0 mt-11 flex list-none flex-col gap-[22px] p-0">
              {STEPS.map((s, i) => (
                <li key={s.title} className="flex items-baseline gap-[18px]">
                  {/* The number in red pen. */}
                  <span aria-hidden="true" className="w-[26px] flex-none font-hand text-[32px] leading-none text-redpen">
                    {i + 1}
                  </span>
                  <span className="text-lg leading-normal">
                    <b>{s.title}</b> {s.body}
                  </span>
                </li>
              ))}
            </ol>
          </div>

          <div className="w-full min-w-0 max-w-[520px] flex-[1_1_440px]">
            {sent ? <DemoSent lead={sent} /> : (
              <DemoForm
                submitLabel="Book a demo"
                onSent={setSent}
                footnote={
                  <>
                    We&rsquo;ll email you within one school day to set a time. Rather write to us?{" "}
                    <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>
                  </>
                }
              />
            )}
          </div>
        </div>
    </section>
      </main>
      <Footer />
    </div>
  );
}
