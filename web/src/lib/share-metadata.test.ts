// node --experimental-strip-types --test src/lib/share-metadata.test.ts
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
// Next's own resolver for og:url and canonical, so the test checks what
// Next renders rather than a copy of its rules.
import resolveUrl from "next/dist/lib/metadata/resolvers/resolve-url.js";
import { SITE_URL } from "./seo.ts";
import { SELF_CANONICAL, siteOpenGraph, siteTwitter } from "./share-metadata.ts";

const { resolveAbsoluteUrlWithPathname } = resolveUrl as unknown as {
  resolveAbsoluteUrlWithPathname: (
    url: string,
    metadataBase: URL,
    pathname: string,
    ctx: { trailingSlash: boolean },
  ) => string;
};

const APP_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "app");

function resolveFor(url: string, pathname: string): string {
  return resolveAbsoluteUrlWithPathname(url, new URL(SITE_URL), pathname, { trailingSlash: false });
}

/** Every page.tsx / layout.tsx outside the signed-in (app) group. */
function marketingRouteFiles(dir = APP_DIR): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name === "(app)") continue;
      out.push(...marketingRouteFiles(full));
    } else if (name === "page.tsx" || name === "layout.tsx") {
      out.push(full);
    }
  }
  return out;
}

describe("site share defaults", () => {
  // The pages the audit found sharing the homepage's link, plus the others
  // that inherit the root layout's defaults.
  for (const path of ["/privacy", "/terms", "/support", "/trust", "/demo", "/for-districts", "/subjects/math"]) {
    it(`resolve og:url and canonical to ${path} itself`, () => {
      assert.equal(resolveFor(siteOpenGraph.url, path), `${SITE_URL}${path}`);
      assert.equal(resolveFor(SELF_CANONICAL, path), `${SITE_URL}${path}`);
    });
  }

  it("carry no page-specific copy, which every page would inherit", () => {
    assert.equal("title" in siteOpenGraph, false);
    assert.equal("description" in siteOpenGraph, false);
    assert.equal("title" in siteTwitter, false);
    assert.equal("description" in siteTwitter, false);
  });
});

describe("route share metadata", () => {
  it("the root layout uses the page-relative defaults, not the homepage URL", () => {
    const src = readFileSync(join(APP_DIR, "layout.tsx"), "utf8");
    assert.match(src, /openGraph: siteOpenGraph,/);
    assert.match(src, /twitter: siteTwitter,/);
    assert.match(src, /canonical: SELF_CANONICAL,/);
  });

  // Next replaces a parent's openGraph/twitter whole when a segment sets
  // its own, dropping siteName, the large card and the parent's image.
  for (const file of marketingRouteFiles()) {
    const rel = relative(APP_DIR, file);
    const src = readFileSync(file, "utf8");
    if (rel === "layout.tsx") continue;

    if (/\bopenGraph\s*:/.test(src)) {
      it(`${rel} keeps the site defaults and ships its own share image`, () => {
        assert.match(src, /openGraph\s*:\s*(siteOpenGraph\b|\(?\s*\{\s*\.\.\.siteOpenGraph\b)/);
        assert.ok(
          existsSync(join(dirname(file), "opengraph-image.tsx")) || /\n    images:/.test(src),
          `${rel} sets openGraph, so the root opengraph-image no longer applies; add an opengraph-image.tsx beside it`,
        );
      });
    }
    if (/\btwitter\s*:/.test(src)) {
      it(`${rel} keeps the site twitter defaults`, () => {
        assert.match(src, /twitter\s*:\s*(siteTwitter\b|\(?\s*\{\s*\.\.\.siteTwitter\b)/);
      });
    }
  }
});
