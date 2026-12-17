// A question's method tags (api/core/method_requirements.py): what it
// restricts about HOW it's answered. Pure helpers, free of path aliases
// so method-tags.test.ts runs on plain Node.
import type { GradeBreakdownEntry, MethodCheck, MethodTag, MethodTagType } from "./api.ts";

/** The four types, in the order "+ Add" offers them. */
export const METHOD_TAG_TYPES: readonly MethodTagType[] = [
  "no_solving",
  "required_method",
  "exact_form",
  "show_prove",
];

/** The type in plain words, as a chip shows it. */
export const METHOD_TAG_LABEL: Record<MethodTagType, string> = {
  no_solving: "Without solving",
  required_method: "Required method",
  exact_form: "Exact form",
  show_prove: "Show or prove",
};

/** One line under each choice in the "+ Add" menu. */
export const METHOD_TAG_HINT: Record<MethodTagType, string> = {
  no_solving: "Decide without working it out",
  required_method: "Use the method the question names",
  exact_form: "Answer in a stated form, like exact or simplified",
  show_prove: "Support the answer with reasoning",
};

/** The question's words a chip quotes; empty when they only repeat the
 *  type's own label ("Without solving" "without solving"). */
export function shownPhrase(tag: Pick<MethodTag, "type" | "phrase">): string {
  const phrase = tag.phrase.replace(/\s+/g, " ").trim();
  return phrase.toLowerCase() === METHOD_TAG_LABEL[tag.type].toLowerCase() ? "" : phrase;
}

/** The chip's text: the type, then the question's own words in quotes. */
export function methodTagText(tag: Pick<MethodTag, "type" | "phrase">): string {
  const phrase = shownPhrase(tag);
  return phrase ? `${METHOD_TAG_LABEL[tag.type]} “${phrase}”` : METHOD_TAG_LABEL[tag.type];
}

/** A new tag from "+ Add". Required method needs the wording she typed
 *  (null without it): its phrase IS the requirement. The other types
 *  stand on their own, so a phrase is optional. */
export function newMethodTag(type: MethodTagType, phrase = ""): Pick<MethodTag, "type" | "phrase"> | null {
  const p = phrase.replace(/\s+/g, " ").trim();
  if (type === "required_method" && !p) return null;
  return { type, phrase: p };
}

/** Types "+ Add" still offers: a question holds one tag of each type
 *  (api/core/method_requirements.normalize_tags keeps the first). */
export function addableTypes(tags: Pick<MethodTag, "type">[]): MethodTagType[] {
  const have = new Set(tags.map((t) => t.type));
  return METHOD_TAG_TYPES.filter((t) => !have.has(t));
}

/** The whole list as the PATCH takes it. */
export function tagsForSave(tags: Pick<MethodTag, "type" | "phrase">[]): { type: MethodTagType; phrase: string }[] {
  return tags.map((t) => ({ type: t.type, phrase: t.phrase }));
}

export type MethodReviewReason = "not_followed" | "unclear";

/** Why a problem's method checks want her eyes (mirrors
 *  api/core/grading_methods.needs_review): any "no" beats any "unclear". */
export function methodReviewReason(checks: MethodCheck[] | null | undefined): MethodReviewReason | null {
  const states = new Set((checks ?? []).map((c) => c.followed));
  if (states.has("no")) return "not_followed";
  if (states.has("unclear")) return "unclear";
  return null;
}

/** The same over a whole submission's breakdown. */
export function submissionMethodReason(
  breakdown: GradeBreakdownEntry[] | null | undefined,
): MethodReviewReason | null {
  let out: MethodReviewReason | null = null;
  for (const e of breakdown ?? []) {
    const r = methodReviewReason(e.method_checks);
    if (r === "not_followed") return r;
    out ??= r;
  }
  return out;
}

export const METHOD_REASON_TEXT: Record<MethodReviewReason, string> = {
  not_followed: "Method not followed",
  unclear: "Method unclear",
};

/** The review ledger's line for a check that isn't a plain "yes":
 *  "Method: without solving: not followed: <evidence>". */
export function methodCheckLine(check: MethodCheck): string | null {
  if (check.followed === "yes") return null;
  const state = check.followed === "no" ? "not followed" : "unclear";
  const evidence = check.evidence.trim();
  return `Method: ${METHOD_TAG_LABEL[check.type].toLowerCase()}: ${state}${evidence ? `: ${evidence}` : ""}`;
}

/** A class method cost as typed: a whole 0–100, or null. */
export function parsePercent(raw: string): number | null {
  const t = raw.trim();
  if (!/^\d{1,3}$/.test(t)) return null;
  const n = Number(t);
  return n <= 100 ? n : null;
}
