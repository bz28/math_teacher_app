"use client";

import { useEffect, type ReactNode } from "react";
import { useAuthStore } from "@/stores/auth";
import { useEntitlementStore } from "@/stores/entitlements";

export function AuthProvider({ children }: { children: ReactNode }) {
  const loadUser = useAuthStore((s) => s.loadUser);
  const fetchEntitlements = useEntitlementStore((s) => s.fetchEntitlements);

  useEffect(() => {
    let cancelled = false;
    loadUser().then(() => {
      if (cancelled) return;
      if (useAuthStore.getState().user) fetchEntitlements();
    });
    return () => {
      cancelled = true;
    };
  }, [loadUser, fetchEntitlements]);

  // Refresh on tab-foreground so account state stays in sync with
  // changes made while the tab was in the background. Covers:
  //  - A school deactivated while the tab was open → the access-ended
  //    screen replaces the portal on the next focus.
  //  - Admin demote → next focus picks up the new tier.
  //  - Long-idle sessions where the token grant changed elsewhere.
  // Debounced to once every 30s so flipping between tabs doesn't
  // hammer /auth/me — fresh-enough for state checks of this kind.
  useEffect(() => {
    let lastRefresh = Date.now();
    const REFRESH_DEBOUNCE_MS = 30_000;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      if (!useAuthStore.getState().user) return;
      const now = Date.now();
      if (now - lastRefresh < REFRESH_DEBOUNCE_MS) return;
      lastRefresh = now;
      loadUser().then(() => {
        if (useAuthStore.getState().user) fetchEntitlements();
      });
    };
    window.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      window.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [loadUser, fetchEntitlements]);

  return <>{children}</>;
}
