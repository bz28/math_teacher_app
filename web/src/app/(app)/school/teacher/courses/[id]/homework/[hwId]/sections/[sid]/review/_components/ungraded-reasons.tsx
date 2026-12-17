// Ungraded work the "Grade with AI" button won't touch — said once,
// under it, so the count beside it reads as complete rather than
// quietly short. Each row names its own reason. Work waiting on the
// student to confirm its reading has its own card, with names and a
// Nudge (UnconfirmedStudents).
export function UngradedReasons({
  flagged,
  cantAiGrade,
  tooLong,
}: {
  flagged: number;
  cantAiGrade: number;
  tooLong: number;
}) {
  const reasons = [
    flagged > 0 && `${flagged} flagged as misread — grade from the photo`,
    cantAiGrade > 0 && `${cantAiGrade} can’t be AI-graded — no readable work`,
    tooLong > 0 && `${tooLong} too long for AI — grade by hand`,
  ].filter(Boolean);
  if (reasons.length === 0) return null;
  return <p className="text-[11.5px] text-text-muted">{reasons.join(" · ")}</p>;
}
