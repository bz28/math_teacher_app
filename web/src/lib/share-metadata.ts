import type { Metadata } from "next";

/**
 * Site-wide link-preview defaults, for the root layout and for every page
 * that writes its own share copy.
 *
 * Two Next.js rules shape this:
 * - A URL starting with "./" in `openGraph.url` or `alternates.canonical`
 *   resolves against the page being rendered, so the root layout can give
 *   every page its own og:url and canonical instead of the homepage's.
 * - A segment that sets `openGraph` or `twitter` replaces its parent's
 *   object whole, including the parent's opengraph-image. A page that sets
 *   its own share copy spreads these defaults first and ships an
 *   opengraph-image file next to it.
 *
 * Keep page-specific copy (title, description) out of here: anything set
 * in the root layout appears on every page that doesn't override it.
 */
export const siteOpenGraph = {
  url: "./",
  siteName: "Veradic AI",
  locale: "en_US",
  type: "website",
} satisfies Metadata["openGraph"];

export const siteTwitter = {
  card: "summary_large_image",
  creator: "@veradicai",
  site: "@veradicai",
} satisfies Metadata["twitter"];

/** The page's own URL, for `alternates.canonical`. */
export const SELF_CANONICAL = "./";
