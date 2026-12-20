/** RevenueCat never learns who a student is, or anyone whose account
 *  belongs to a school (no appUserId, no email). Every student is in a
 *  teacher's class, so the school's record even before their class has a
 *  school; a school's subscription goes through its contract, not here. */
export function revenueCatAllowed(user: { school_id: string | null; role: string }): boolean {
  return !user.school_id && user.role !== "student";
}
