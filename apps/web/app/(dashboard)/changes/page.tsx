"use client";

/**
 * /changes — Alias route for the Regulatory Change Center.
 * Re-exports the compliance-feed page so both /compliance-feed
 * and /changes point to the same hero workspace.
 */
import ComplianceFeedPage from "../compliance-feed/page";

export default function ChangesPage() {
  return <ComplianceFeedPage />;
}
