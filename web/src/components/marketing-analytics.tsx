"use client";

import Script from "next/script";
import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";
import { isMarketingPath } from "@/lib/marketing-paths";

function onMarketingPage<E extends { url: string }>(event: E): E | null {
  return isMarketingPath(new URL(event.url).pathname) ? event : null;
}

/** Google's documented per-property switch: while true, gtag sends nothing. */
function setGaDisabled(gaId: string, disabled: boolean): void {
  (window as unknown as Record<string, boolean>)[`ga-disable-${gaId}`] = disabled;
}

let gaGuarded = false;

/**
 * Keeps Google Analytics switched off on every page that isn't public
 * marketing, at the moment the URL changes and before GA can react to it.
 * GA logs a page view from its own history listeners (pushState,
 * replaceState, and popstate for Back and Forward), so no React render or
 * effect can be early enough. Installed once, before the GA script loads
 * (it loads after hydration): our pushState wrapper runs inside GA's, and
 * our popstate listener is registered first, so the switch is always set
 * for the new URL by the time GA sees it.
 */
function installGaGuard(gaId: string): void {
  if (gaGuarded || typeof window === "undefined") return;
  gaGuarded = true;
  const sync = () => setGaDisabled(gaId, !isMarketingPath(window.location.pathname));
  for (const method of ["pushState", "replaceState"] as const) {
    const original = window.history[method].bind(window.history);
    window.history[method] = (...args: Parameters<History["pushState"]>) => {
      original(...args);
      sync();
    };
  }
  window.addEventListener("popstate", sync);
  sync();
}

/**
 * Vercel Analytics, Speed Insights and Google Analytics, limited to the
 * public marketing pages (see isMarketingPath). The scripts stay loaded
 * across client-side navigation, so each one is gated per event:
 * Vercel's drop anything outside marketing in beforeSend, and Google's
 * documented `ga-disable-<id>` switch follows every URL change (installGaGuard).
 */
export function MarketingAnalytics({ vercel, gaId }: { vercel: boolean; gaId?: string }) {
  if (gaId) installGaGuard(gaId);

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
            {`window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','${gaId}');`}
          </Script>
        </>
      )}
    </>
  );
}
