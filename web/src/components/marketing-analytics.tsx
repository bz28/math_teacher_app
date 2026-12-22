"use client";

import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";
import { isMarketingPath } from "@/lib/marketing-paths";

function onMarketingPage<E extends { url: string }>(event: E): E | null {
  return isMarketingPath(new URL(event.url).pathname) ? event : null;
}

/**
 * Vercel Analytics and Speed Insights, limited to the public marketing
 * pages (see isMarketingPath). Both stay loaded across client-side
 * navigation, so each event is gated in beforeSend: anything outside
 * marketing is dropped. No other analytics run anywhere in the product.
 */
export function MarketingAnalytics({ vercel }: { vercel: boolean }) {
  if (!vercel) return null;
  return (
    <>
      <Analytics beforeSend={onMarketingPage} />
      <SpeedInsights beforeSend={onMarketingPage} />
    </>
  );
}
