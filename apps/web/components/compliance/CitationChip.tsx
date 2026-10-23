"use client";

import { useState } from "react";
import { FileText, Quote, ExternalLink, CheckCircle2, AlertTriangle } from "lucide-react";
import { cn } from "@/lib/utils";

export type CitationData = {
  source_title: string;
  issuing_authority: string;
  notification_number?: string;
  quote_span?: string;
  page?: string | number;
  url?: string;
  verification_status?: "verified" | "needs_human_review" | "rejected" | "unverified";
  similarity?: number;
};

/**
 * Interactive CitationChip + PDF Quote Viewer.
 * Clicking a citation opens a source notification preview and
 * highlights the exact verbatim quote_span and page.
 */
export function CitationChip({ citation }: { citation: CitationData }) {
  const [expanded, setExpanded] = useState(false);

  const status = citation.verification_status ?? "unverified";
  const statusIcon = {
    verified: <CheckCircle2 className="h-3 w-3 text-emerald-500" />,
    needs_human_review: <AlertTriangle className="h-3 w-3 text-amber-500" />,
    rejected: <AlertTriangle className="h-3 w-3 text-red-500" />,
    unverified: <Quote className="h-3 w-3 text-[#425466]" />,
  }[status];

  const statusColor = {
    verified: "border-emerald-500/20 bg-emerald-500/5 text-emerald-700",
    needs_human_review: "border-amber-500/20 bg-amber-500/5 text-amber-700",
    rejected: "border-red-500/20 bg-red-500/5 text-red-700",
    unverified: "border-black/[0.06] bg-[#F6F9FC] text-[#425466]",
  }[status];

  return (
    <div className="space-y-2">
      {/* Chip */}
      <button
        onClick={() => setExpanded((v) => !v)}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-all hover:shadow-sm",
          statusColor
        )}
      >
        {statusIcon}
        <span className="max-w-[200px] truncate">
          {citation.notification_number || citation.source_title}
        </span>
        {citation.page != null && (
          <span className="font-mono text-[9px] opacity-60">p.{citation.page}</span>
        )}
        {citation.similarity != null && (
          <span className="font-mono text-[9px] opacity-60">
            {Math.round(citation.similarity * 100)}%
          </span>
        )}
      </button>

      {/* Expanded viewer */}
      {expanded && (
        <div className="rounded-xl border border-black/[0.06] bg-white p-4 shadow-lg animate-fade-in-up">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-[#425466]" />
              <div>
                <div className="text-sm font-semibold text-[#0A2540]">
                  {citation.source_title}
                </div>
                <div className="text-[11px] text-[#425466]">
                  {citation.issuing_authority}
                  {citation.notification_number && ` · ${citation.notification_number}`}
                </div>
              </div>
            </div>
            {citation.url && (
              <a
                href={citation.url}
                target="_blank"
                rel="noreferrer"
                className="rounded-lg border border-black/[0.06] p-1.5 hover:bg-[#F6F9FC] transition-colors"
              >
                <ExternalLink className="h-3.5 w-3.5 text-[#425466]" />
              </a>
            )}
          </div>

          {/* Quote span highlight */}
          {citation.quote_span && (
            <div className="mt-3 rounded-lg border-l-2 border-[#635BFF]/40 bg-[#635BFF]/[0.03] p-3">
              <div className="mb-1 flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-[#635BFF]">
                <Quote className="h-3 w-3" />
                Verbatim quote {citation.page != null && `(Page ${citation.page})`}
              </div>
              <div className="text-sm italic leading-relaxed text-[#0A2540]">
                &ldquo;{citation.quote_span}&rdquo;
              </div>
            </div>
          )}

          {/* Verification status */}
          {status !== "unverified" && (
            <div className="mt-3 flex items-center gap-2 text-[11px]">
              <span className="font-mono text-[#425466]">Verification:</span>
              <span
                className={cn(
                  "rounded-full px-2 py-0.5 font-medium",
                  status === "verified" && "bg-emerald-500/10 text-emerald-600",
                  status === "needs_human_review" && "bg-amber-500/10 text-amber-600",
                  status === "rejected" && "bg-red-500/10 text-red-600"
                )}
              >
                {status.replace(/_/g, " ")}
                {citation.similarity != null && ` (${Math.round(citation.similarity * 100)}% match)`}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * List of citation chips — useful for showing all citations in a rule.
 */
export function CitationChipList({ citations }: { citations: CitationData[] }) {
  if (!citations.length) {
    return (
      <div className="text-[11px] text-[#425466] italic">
        No citations attached.
      </div>
    );
  }
  return (
    <div className="flex flex-wrap gap-2">
      {citations.map((c, i) => (
        <CitationChip key={i} citation={c} />
      ))}
    </div>
  );
}
