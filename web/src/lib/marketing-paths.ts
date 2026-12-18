// Analytics may run only on the public marketing site, never on a page a
// student or teacher uses inside the product: our privacy policy promises
// that, and the 1EdTech privacy rubric scores any tracking on student
// surfaces as a fail. This is an allowlist, so a new product route is
// untracked by default; add a path here only if it is public marketing.
const MARKETING_PREFIXES = [
  "/for-districts",
  "/demo",
  "/subjects",
  "/privacy",
  "/student-privacy",
  "/terms",
  "/trust",
  "/support",
];

export function isMarketingPath(pathname: string): boolean {
  if (pathname === "/") return true;
  return MARKETING_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}
