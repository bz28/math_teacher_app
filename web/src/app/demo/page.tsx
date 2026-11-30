"use client";

import { useState } from "react";
import { SkipToMainLink } from "@/components/shared/skip-to-main-link";
import { Navbar } from "@/components/landing/navbar";
import { Footer } from "@/components/landing/footer";
import { BringYourAdmin } from "@/components/site/demo/bring-admin";
import { DEMO_EMAIL, MAIL_LINK } from "@/components/site/demo/constants";
import { DemoForm, DemoSent } from "@/components/site/demo/demo-form";
import { DemoHero } from "@/components/site/demo/hero";
import { DemoFaq, DemoPrivacy, DemoProof } from "@/components/site/demo/sections";
import type { ContactLead } from "@/lib/api";

/**
 * Book a demo: the page answers the buyer before they book. The hero says
 * what the call is, minute by minute; under it, what the pilot measured,
 * where student data stays, a note a teacher can send their admin, and the
 * questions people ask first.
 *
 * The form sends a contact lead (POST /contact/lead, api/routes/contact.py),
 * which emails the team; the team then emails back to set a time. A failed
 * send says so (DemoForm) rather than thanking them for a request we never got.
 */
export default function DemoPage() {
  const [sent, setSent] = useState<ContactLead | null>(null);

  return (
    <div className="site site-page flex min-h-full flex-1 flex-col">
      <SkipToMainLink />
      <Navbar />
      <main id="main-content" className="flex-1">
        <DemoHero
          card={
            sent ? <DemoSent lead={sent} /> : (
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
            )
          }
        />
        <DemoProof />
        <DemoPrivacy />
        <BringYourAdmin />
        <DemoFaq />
      </main>
      <Footer />
    </div>
  );
}
