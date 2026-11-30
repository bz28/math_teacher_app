"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import Script from "next/script";
import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";
import { isMarketingPath } from "@/lib/marketing-paths";

function onMarketingPage<E extends { url: string }>(event: E): E | null {
  return isMarketingPath(new URL(event.url).pathname) ? event : null;
}

/** Google's documented per-property switch: while true, gtag sends nothing. */
function setGaDisabled(gaId: string, disabled: boolean): void {
  if (typeof window === "undefined") return;
  (window as unknown as Record<string, boolean>)[`ga-disable-${gaId}`] = disabled;
}

/**
 * Vercel Analytics, Speed Insights and Google Analytics, limited to the
 * public marketing pages (see isMarketingPath). The scripts stay loaded
 * across client-side navigation, so each one is gated per event:
 * Vercel's drop anything outside marketing in beforeSend, and Google's
 * documented `ga-disable-<id>` switch is flipped on every route change.
 */
export function MarketingAnalytics({ vercel, gaId }: { vercel: boolean; gaId?: string }) {
  const pathname = usePathname();
  const tracked = isMarketingPath(pathname);

  // Off eagerly, on lazily. Leaving a marketing page, GA is switched off
  // during render: the app router pushes the new URL during commit, before
  // effects run, and GA's history listener would otherwise log the product
  // page. Arriving on one, it's switched back on only after commit, so a
  // render that suspends or is dropped never leaves GA on for a product URL.
  if (gaId && !tracked) setGaDisabled(gaId, true);
  useEffect(() => {
    if (gaId && tracked) setGaDisabled(gaId, false);
  }, [gaId, tracked]);

  return (
    <>
      {vercel && <Analytics beforeSend={onMarketingPage} />}
      {vercel && <SpeedInsights beforeSend={onMarketingPage} />}
      {gaId && (
        <>
          <Script
            src={`https://www.googletagmanager.com/gtag/js?id=${gaId}`}
            strategy="afterInteractive"
          />
          <Script id="gtag-init" strategy="afterInteractive">
            {`window['ga-disable-${gaId}']=${!tracked};window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','${gaId}');`}
          </Script>
        </>
      )}
    </>
  );
}
