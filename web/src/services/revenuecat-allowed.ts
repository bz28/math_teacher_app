/** A school's account is the school's record: RevenueCat never learns its
 *  user (no appUserId, no email). A school's subscription goes through the
 *  school's contract, not here. */
export function revenueCatAllowed(user: { school_id: string | null }): boolean {
  return !user.school_id;
}
