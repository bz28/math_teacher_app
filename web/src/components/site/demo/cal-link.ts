export type CalLink = { origin: string; calLink: string };

/** "https://cal.com/veradic/demo" → the origin and the path Cal.com's
 *  embed takes ("veradic/demo"). Anything else (unset, not a URL, no
 *  path) is null, and the page keeps the request form. */
export function parseCalLink(url: string): CalLink | null {
  try {
    const u = new URL(url);
    const calLink = u.pathname.replace(/^\/+|\/+$/g, "");
    return calLink ? { origin: u.origin, calLink } : null;
  } catch {
    return null;
  }
}
