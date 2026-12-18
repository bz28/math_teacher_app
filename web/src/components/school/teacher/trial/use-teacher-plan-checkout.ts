"use client";

import { useState } from "react";
import { billing } from "@/lib/api";

/**
 * Start the paid Teacher plan: the existing Teacher Pro Stripe Checkout
 * (POST /billing/teacher-checkout), which hands back a hosted page to go
 * to. The webhook flips the teacher to pro when they pay.
 */
export function useTeacherPlanCheckout() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setLoading(true);
    setError(null);
    try {
      const { checkout_url } = await billing.teacherCheckout();
      window.location.assign(checkout_url);
    } catch {
      setError("Checkout isn't available right now. Try again in a minute.");
      setLoading(false);
    }
  }

  return { start, loading, error };
}
