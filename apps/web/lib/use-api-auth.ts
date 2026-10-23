"use client";

import { useCallback } from "react";

/**
 * Demo-mode auth. Clerk is optional: when no publishable key is set,
 * API calls go through without a Bearer token (backend already allows this).
 */
export function useApiAuth() {
  const getToken = useCallback(async () => null, []);
  return { getToken, isSignedIn: false };
}
