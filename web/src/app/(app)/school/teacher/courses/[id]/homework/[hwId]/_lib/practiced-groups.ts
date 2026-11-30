/** One period's students split into who has practiced a set and who
 *  hasn't, as the set page's who-practiced panel shows them. Each group
 *  is labeled with what it is, so a row of names never reads as the
 *  other group. */

export interface GroupStudent {
  id: string;
  name: string;
}

export interface StudentGroup {
  key: "practiced" | "not_yet";
  /** "Practiced" or "Not yet"; shown with the count, e.g. "Not yet (14)". */
  label: string;
  students: GroupStudent[];
  /** "Not yet" — who to nudge — starts open; "Practiced" starts closed. */
  defaultOpen: boolean;
  /** "Not yet" chips are muted, so the two groups never look alike. */
  muted: boolean;
}

/** The period's groups, in order: Practiced, then Not yet. An empty group
 *  is left out — everyone practiced shows no "Not yet" row, nobody
 *  practiced shows no "Practiced" row, an empty period shows neither. */
export function practicedGroups(section: {
  practiced_students: GroupStudent[];
  not_yet: GroupStudent[];
}): StudentGroup[] {
  const groups: StudentGroup[] = [
    { key: "practiced", label: "Practiced", students: section.practiced_students, defaultOpen: false, muted: false },
    { key: "not_yet", label: "Not yet", students: section.not_yet, defaultOpen: true, muted: true },
  ];
  return groups.filter((g) => g.students.length > 0);
}

const CHIP = "rounded-[--radius-pill] border px-2.5 py-0.5 text-[12px] font-medium text-text-secondary";

/** A student chip's classes. Muted is a dashed outline with no fill; the
 *  text stays text-secondary, since text-muted fails AA at 12px. */
export function chipClass(muted: boolean): string {
  return muted ? `${CHIP} border-dashed border-border` : `${CHIP} border-border-light bg-bg-subtle`;
}
