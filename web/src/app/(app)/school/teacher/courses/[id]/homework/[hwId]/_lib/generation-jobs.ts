/**
 * The ids of generation jobs still writing problems for a homework, kept
 * in sessionStorage under `hw-gen-<homework id>`. The new-homework and
 * new-practice wizards hand their jobs over this way; the homework page
 * shows their progress, and the question review page polls them to grow
 * its queue and to hold "Publish homework" until they finish. Generate
 * more on the homework page adds its jobs here too, and the homework page
 * takes a job out once the server says it finished.
 *
 * Every write reads the stored list first: the page may not have loaded
 * every stored job yet, and a write of only what it tracks would drop the
 * others.
 */
export function generationJobsKey(assignmentId: string): string {
  return `hw-gen-${assignmentId}`;
}

/** Parses the stored list; null for anything that isn't a list of ids. */
export function parseGenerationJobs(raw: string | null): string[] | null {
  if (raw === null) return null;
  try {
    const parsed = JSON.parse(raw) as unknown;
    return Array.isArray(parsed) && parsed.every((x) => typeof x === "string")
      ? parsed
      : null;
  } catch {
    return null;
  }
}

/** The stored list with `jobId` added once. */
export function withGenerationJob(raw: string | null, jobId: string): string {
  const ids = parseGenerationJobs(raw) ?? [];
  return JSON.stringify(ids.includes(jobId) ? ids : [...ids, jobId]);
}

/** The stored list without `jobIds`; null when nothing is left (remove the key). */
export function withoutGenerationJobs(raw: string | null, jobIds: string[]): string | null {
  const ids = (parseGenerationJobs(raw) ?? []).filter((id) => !jobIds.includes(id));
  return ids.length > 0 ? JSON.stringify(ids) : null;
}

/** Adds a job started on the homework page ("Generate more"). */
export function rememberGenerationJob(assignmentId: string, jobId: string): void {
  const key = generationJobsKey(assignmentId);
  try {
    sessionStorage.setItem(key, withGenerationJob(sessionStorage.getItem(key), jobId));
  } catch {
    // Storage full or blocked: the banner just won't survive leaving.
  }
}

/** Takes jobs that finished (or no longer exist) out of the stored list. */
export function forgetGenerationJobs(assignmentId: string, jobIds: string[]): void {
  if (jobIds.length === 0) return;
  const key = generationJobsKey(assignmentId);
  try {
    const next = withoutGenerationJobs(sessionStorage.getItem(key), jobIds);
    if (next === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, next);
  } catch {
    // Storage blocked: nothing was stored to forget.
  }
}
