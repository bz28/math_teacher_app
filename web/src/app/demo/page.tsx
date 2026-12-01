"use client";

import { useState } from "react";
import { SkipToMainLink } from "@/components/shared/skip-to-main-link";
import { Navbar } from "@/components/landing/navbar";
import { Footer } from "@/components/landing/footer";
import { BringYourAdmin } from "@/components/site/demo/bring-admin";
import { DEMO_EMAIL, MAIL_LINK } from "@/components/site/demo/constants";
import { DemoBooking } from "@/components/site/demo/booking";
import { parseCalLink } from "@/components/site/demo/cal-link";
import { DemoForm, DemoSent } from "@/components/site/demo/demo-form";
import { DemoHero } from "@/components/site/demo/hero";
import { DemoPrivacy } from "@/components/site/demo/sections";
import type { ContactLead } from "@/lib/api";

/**
 * Book a demo: the page answers the buyer before they book. The hero says
 * what the call shows; under it, where student data stays and a note a
 * teacher can send their admin.
 *
 * The form sends a contact lead (POST /contact/lead, api/routes/contact.py),
 * which emails the team; the team then emails back to set a time. A failed
 * send says so (DemoForm) rather than thanking them for a request we never got.
 *
 * With NEXT_PUBLIC_CALCOM_LINK set (the Cal.com booking link, e.g.
 * https://cal.com/veradic/demo), the card goes on to a calendar and they
 * book the call on the page (DemoBooking). Unset or unparseable, it stays
 * the request form and the email promise.
 */
const CAL_LINK = parseCalLink(process.env.NEXT_PUBLIC_CALCOM_LINK ?? "");

export default function DemoPage() {
  const [sent, setSent] = useState<ContactLead | null>(null);

  return (
    <div className="site site-page flex min-h-full flex-1 flex-col">
      <SkipToMainLink />
      <Navbar />
      <main id="main-content" className="flex-1">
        <DemoHero
          card={
            CAL_LINK ? <DemoBooking link={CAL_LINK} /> : sent ? <DemoSent lead={sent} /> : (
              <DemoForm
                submitLabel="Book a demo"
                nextStep="email"
                onSent={setSent}
                footnote={
                  <>
                    We&rsquo;ll email you within one school day to set a time. Rather write to us?{" "}
                    <a href={`mailto:${DEMO_EMAIL}`} className={MAIL_LINK}>{DEMO_EMAIL}</a>
                  </>
                }
              />
            )
          }
        />
        <DemoPrivacy />
        <BringYourAdmin />
      </main>
      <Footer />
    </div>
  );
}
