"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { ArrowRight, Calendar, FileJson, GitCompare } from "lucide-react";

export type DiffData = {
  identical: boolean;
  added_rules: string[];
  removed_rules: string[];
  changed_rules: string[];
  field_changes: Array<{
    path: string;
    old_value: unknown;
    new_value: unknown;
  }>;
};

/**
 * RuleDiffViewer shows both a semantic field-level diff table
 * (Before vs After, effective date timeline) and a raw JSON diff.
 */
export function RuleDiffViewer({
  diff,
  versionFrom,
  versionTo,
  effectiveDate,
}: {
  diff: DiffData;
  versionFrom: string;
  versionTo: string;
  effectiveDate?: string;
}) {
  const [view, setView] = useState<"semantic" | "json">("semantic");

  const changes = diff.field_changes ?? [];
  const hasChanges = !diff.identical && (changes.length > 0 || diff.added_rules.length > 0 || diff.removed_rules.length > 0);

  return (
    <div className="rounded-xl border border-black/[0.06] bg-white overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-black/[0.04] px-4 py-3">
        <div className="flex items-center gap-2">
          <GitCompare className="h-4 w-4 text-[#635BFF]" />
          <span className="text-sm font-semibold text-[#0A2540]">
            Rule Diff: {versionFrom} → {versionTo}
          </span>
          {effectiveDate && (
            <span className="flex items-center gap-1 text-[11px] text-[#425466]">
              <Calendar className="h-3 w-3" />
              {effectiveDate}
            </span>
          )}
        </div>
        {/* View toggle */}
        <div className="flex items-center gap-1 rounded-lg border border-black/[0.06] p-0.5">
          <button
            onClick={() => setView("semantic")}
            className={cn(
              "rounded px-2.5 py-1 text-[11px] font-medium transition-colors",
              view === "semantic"
                ? "bg-[#635BFF]/10 text-[#635BFF]"
                : "text-[#425466] hover:bg-[#F6F9FC]"
            )}
          >
            Semantic
          </button>
          <button
            onClick={() => setView("json")}
            className={cn(
              "rounded px-2.5 py-1 text-[11px] font-medium transition-colors flex items-center gap-1",
              view === "json"
                ? "bg-[#635BFF]/10 text-[#635BFF]"
                : "text-[#425466] hover:bg-[#F6F9FC]"
            )}
          >
            <FileJson className="h-3 w-3" />
            JSON
          </button>
        </div>
      </div>

      {/* Content */}
      {view === "semantic" ? (
        <div className="p-4 space-y-4">
          {/* Summary badges */}
          <div className="flex flex-wrap gap-2">
            {diff.added_rules.length > 0 && (
              <span className="rounded-full bg-emerald-500/10 px-2.5 py-1 text-[10px] font-semibold text-emerald-600">
                +{diff.added_rules.length} added
              </span>
            )}
            {diff.removed_rules.length > 0 && (
              <span className="rounded-full bg-red-500/10 px-2.5 py-1 text-[10px] font-semibold text-red-600">
                −{diff.removed_rules.length} removed
              </span>
            )}
            {diff.changed_rules.length > 0 && (
              <span className="rounded-full bg-amber-500/10 px-2.5 py-1 text-[10px] font-semibold text-amber-600">
                ⟳{diff.changed_rules.length} changed
              </span>
            )}
            {diff.identical && (
              <span className="rounded-full bg-emerald-500/10 px-2.5 py-1 text-[10px] font-semibold text-emerald-600">
                Identical ✓
              </span>
            )}
          </div>

          {/* Added rules */}
          {diff.added_rules.length > 0 && (
            <div>
              <div className="mb-1.5 text-[10px] font-mono uppercase tracking-wider text-emerald-600/70">Added Rules</div>
              <div className="space-y-1">
                {diff.added_rules.map((r) => (
                  <div key={r} className="rounded-lg bg-emerald-500/5 px-3 py-1.5 text-[11px] font-mono text-emerald-700">
                    + {r}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Removed rules */}
          {diff.removed_rules.length > 0 && (
            <div>
              <div className="mb-1.5 text-[10px] font-mono uppercase tracking-wider text-red-600/70">Removed Rules</div>
              <div className="space-y-1">
                {diff.removed_rules.map((r) => (
                  <div key={r} className="rounded-lg bg-red-500/5 px-3 py-1.5 text-[11px] font-mono text-red-700 line-through">
                    − {r}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Field-level changes table */}
          {changes.length > 0 && (
            <div>
              <div className="mb-1.5 text-[10px] font-mono uppercase tracking-wider text-amber-600/70">Field Changes</div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-[10px] font-mono text-[#425466] tracking-wider uppercase">
                    <tr>
                      <th className="py-1.5 pr-4">Path</th>
                      <th className="pr-4">Before</th>
                      <th className="px-2"></th>
                      <th>After</th>
                    </tr>
                  </thead>
                  <tbody>
                    {changes.map((c, i) => (
                      <tr key={i} className="border-t border-black/[0.03]">
                        <td className="py-2 pr-4 font-mono text-[11px] text-[#425466]">
                          {c.path.split("/").pop() || c.path}
                        </td>
                        <td className="pr-4 font-mono text-[11px] text-red-600 line-through">
                          {String(c.old_value)}
                        </td>
                        <td className="px-2">
                          <ArrowRight className="h-3 w-3 text-[#425466]" />
                        </td>
                        <td className="font-mono text-[11px] text-emerald-600 font-semibold">
                          {String(c.new_value)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {!hasChanges && (
            <div className="py-8 text-center text-sm text-[#425466]">
              No changes between {versionFrom} and {versionTo}.
            </div>
          )}
        </div>
      ) : (
        /* Raw JSON view */
        <div className="max-h-[500px] overflow-auto bg-[#0d1117] p-4">
          <pre className="text-[11px] font-mono text-[#425466]">
            {JSON.stringify(diff, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
