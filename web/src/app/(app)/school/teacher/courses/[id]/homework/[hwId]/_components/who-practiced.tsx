"use client";

import { useState } from "react";
import type { PracticedSection } from "@/lib/api";
import { practicedGroups, type StudentGroup } from "../_lib/practiced-groups";

/**
 * Who has practiced a published set, per period: "11 of 25 in Period 1
 * practiced", then two labeled rows of names — "Practiced (11)" and
 * "Not yet (14)", the second open by default with muted chips — so a row
 * of names always says which group it is. Ungraded and teacher-only: no
 * scores, no outcomes.
 */
export function WhoPracticed({ sections }: { sections: PracticedSection[] }) {
  if (sections.length === 0) return null;
  return (
    <section
      aria-label="Who practiced"
      className="mt-4 rounded-[--radius-md] border border-border-light bg-surface px-4 py-3"
    >
      <ul className="space-y-2">
        {sections.map((s) => (
          <PeriodLine key={s.section_id} section={s} />
        ))}
      </ul>
      <p className="mt-2 text-xs text-text-muted">
        Counts students who opened the set and answered at least one problem.
        Practice isn&apos;t graded.
      </p>
    </section>
  );
}

function PeriodLine({ section }: { section: PracticedSection }) {
  const groups = practicedGroups(section);
  return (
    <li>
      <p className="text-sm text-text-primary">
        {section.students === 0 ? (
          <>No students in {section.section_name} yet</>
        ) : (
          <>
            <span className="font-semibold tabular-nums">
              {section.practiced} of {section.students}
            </span>{" "}
            in {section.section_name} practiced
          </>
        )}
      </p>
      {groups.length > 0 && (
        <div className="mt-1.5 space-y-1.5">
          {groups.map((g) => (
            <GroupRow key={g.key} sectionId={section.section_id} group={g} />
          ))}
        </div>
      )}
    </li>
  );
}

function GroupRow({ sectionId, group }: { sectionId: string; group: StudentGroup }) {
  const [open, setOpen] = useState(group.defaultOpen);
  const listId = `${group.key}-${sectionId}`;
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((o) => !o)}
        className="text-xs font-semibold text-text-secondary hover:text-text-primary focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
      >
        {group.label} <span className="tabular-nums">({group.students.length})</span>{" "}
        <span aria-hidden>{open ? "▴" : "▾"}</span>
      </button>
      {open && (
        <ul id={listId} aria-label={group.label} className="mt-1 flex flex-wrap gap-1.5">
          {group.students.map((st) => (
            <li
              key={st.id}
              className={
                group.muted
                  ? "rounded-[--radius-pill] border border-dashed border-border-light px-2.5 py-0.5 text-[12px] font-medium text-text-muted"
                  : "rounded-[--radius-pill] border border-border-light bg-bg-subtle px-2.5 py-0.5 text-[12px] font-medium text-text-secondary"
              }
            >
              {st.name}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
