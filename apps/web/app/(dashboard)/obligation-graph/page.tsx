"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */

import { useApiAuth } from "@/lib/use-api-auth";
import { useCallback, useEffect, useMemo, useState } from "react";
import { createApiClient } from "@/lib/api-client";
import { KGVisualization } from "@/components/graph/KGVisualization";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";

type GraphNode = {
  node_id: string;
  domain: string;
  title: string;
  description: string;
  regulation_id: string;
  threshold_type: string;
  threshold_value: unknown;
  due_date_rule: string;
  version: number;
  source_portal: string;
  applies_to_business_types?: string[];
  applies_to_states?: string[];
};

type GraphEdge = { source: string; target: string; edge_type?: string };

const DOMAIN_BADGE_COLORS: Record<string, string> = {
  GST: "bg-blue-500/10 text-blue-600 border-blue-500/20",
  PF: "bg-emerald-500/15 text-emerald-600 border-emerald-500/20",
  ESI: "bg-teal-500/15 text-teal-300 border-teal-500/20",
  FSSAI: "bg-[#635BFF]/10 text-[#7A73FF] border-black/[0.06]",
  PT: "bg-purple-500/15 text-purple-300 border-purple-500/20",
  TDS: "bg-red-500/15 text-red-600 border-red-500/20",
};

const BUSINESS_TYPES = ["all", "food_business", "it_services", "manufacturing", "retail", "healthcare", "logistics"];
const STATES = ["all", "MH", "KA", "GJ", "WB", "TN"];
const EMPTY_NODE_IDS: string[] = [];

export default function ObligationGraphPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const [graph, setGraph] = useState<{ nodes: GraphNode[]; edges: GraphEdge[] } | null>(null);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [highlightRecent, setHighlightRecent] = useState<boolean>(true);
  const [recentNodeIds, setRecentNodeIds] = useState<string[]>([]);
  const [businessType, setBusinessType] = useState("all");
  const [stateFilter, setStateFilter] = useState("all");
  const [domains, setDomains] = useState<Record<string, boolean>>({
    GST: true, PF: true, ESI: true, FSSAI: true, PT: true, TDS: true,
  });

  useEffect(() => {
    api.get<{ nodes: GraphNode[]; edges: GraphEdge[] }>("/knowledge/graph").then(setGraph);
  }, [api]);

  useEffect(() => {
    const loadRecent = async () => {
      try {
        const deltas = await api.get<any[]>("/admin/deltas");
        const changedRegs = new Set<string>();
        for (const d of deltas ?? []) {
          for (const rid of (d.changed_regulation_ids ?? []) as string[]) changedRegs.add(rid);
        }
        const ids =
          (graph?.nodes ?? [])
            .filter((n) => changedRegs.has(n.regulation_id))
            .map((n) => n.node_id) ?? [];
        setRecentNodeIds(ids);
      } catch {
        setRecentNodeIds([]);
      }
    };
    loadRecent();
  }, [api, graph?.nodes]);

  const filteredNodes = useMemo(() => (graph?.nodes ?? []).filter((n) => {
    if (domains[n.domain] === false) return false;
    if (businessType !== "all" && n.applies_to_business_types && !n.applies_to_business_types.includes(businessType)) return false;
    if (stateFilter !== "all" && n.applies_to_states && n.applies_to_states.length > 0 && !n.applies_to_states.includes(stateFilter) && !n.applies_to_states.includes("ALL")) return false;
    return true;
  }), [graph?.nodes, domains, businessType, stateFilter]);
  const filteredEdges = useMemo(() => {
    const filteredSet = new Set(filteredNodes.map((n) => n.node_id));
    return (graph?.edges ?? []).filter((e) => filteredSet.has(e.source) && filteredSet.has(e.target));
  }, [graph?.edges, filteredNodes]);
  const selectNode = useCallback((node: any) => setSelected(node as GraphNode), []);

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[280px_1fr] animate-fade-in-up">
      {/* ─── Sidebar ─── */}
      <Card className="bg-white border border-black/[0.06] rounded-2xl p-4 space-y-4">
        <div>
          <div className="text-xs font-semibold text-[#425466] tracking-wider uppercase">Domain Filters</div>
          <div className="mt-3 space-y-2">
            {Object.keys(domains).map((d) => (
              <label key={d} className="flex items-center justify-between text-sm group cursor-pointer">
                <span className="flex items-center gap-2">
                  <Badge className={`${DOMAIN_BADGE_COLORS[d] ?? "bg-white/10 text-[#425466]"} text-[10px] px-1.5`}>{d}</Badge>
                </span>
                <input
                  type="checkbox"
                  checked={domains[d]}
                  onChange={(e) => setDomains((prev) => ({ ...prev, [d]: e.target.checked }))}
                  className="accent-blue-500"
                />
              </label>
            ))}
          </div>
        </div>

        <Separator className="bg-white/[0.06]" />

        <div>
          <div className="text-xs font-semibold text-[#425466] tracking-wider uppercase">Business Type</div>
          <select
            className="mt-2 w-full bg-[#F6F9FC] border border-black/[0.06] rounded-lg px-2.5 py-1.5 text-xs font-mono"
            value={businessType}
            onChange={(e) => setBusinessType(e.target.value)}
          >
            {BUSINESS_TYPES.map((t) => (
              <option key={t} value={t}>{t === "all" ? "All Types" : t.replace(/_/g, " ")}</option>
            ))}
          </select>
        </div>

        <div>
          <div className="text-xs font-semibold text-[#425466] tracking-wider uppercase">State</div>
          <select
            className="mt-2 w-full bg-[#F6F9FC] border border-black/[0.06] rounded-lg px-2.5 py-1.5 text-xs font-mono"
            value={stateFilter}
            onChange={(e) => setStateFilter(e.target.value)}
          >
            {STATES.map((s) => (
              <option key={s} value={s}>{s === "all" ? "All States" : s}</option>
            ))}
          </select>
        </div>

        <Separator className="bg-white/[0.06]" />

        <div>
          <div className="text-xs font-semibold text-[#425466] tracking-wider uppercase">Graph Stats</div>
          <div className="mt-2 space-y-1 text-xs text-[#425466]">
            <div>{filteredNodes.length} obligations · {filteredEdges.length} relationships</div>
            <div>{Object.values(domains).filter(Boolean).length} domains shown</div>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-x-2 gap-y-1.5 text-[11px] text-[#425466]">
            {[["#667085", "Depends on"], ["#059669", "Triggers"], ["#D97706", "Updates"], ["#DC2626", "Invalidates"]].map(([color, label]) => (
              <div key={label} className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ backgroundColor: color }} />{label}</div>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between text-xs">
          <span className="text-[#425466]">Highlight changes</span>
          <input type="checkbox" checked={highlightRecent} onChange={(e) => setHighlightRecent(e.target.checked)} className="accent-blue-500" />
        </div>

        <Separator className="bg-white/[0.06]" />

        <div>
          <div className="text-xs font-semibold text-[#425466] tracking-wider uppercase">Node Detail</div>
          {!selected ? (
            <div className="mt-2 text-[11px] text-[#425466]">Click a node to inspect.</div>
          ) : (
            <div className="mt-3 space-y-2">
              <div className="flex items-center justify-between">
                <Badge className={`${DOMAIN_BADGE_COLORS[selected.domain] ?? "bg-white/10 text-[#425466]"} text-[10px]`}>{selected.domain}</Badge>
                <span className="font-mono text-[10px] text-[#425466]">v{selected.version}</span>
              </div>
              <div className="text-sm font-semibold">{selected.title}</div>
              <div className="text-[11px] text-[#425466] leading-relaxed">{selected.description}</div>
              <div className="text-[10px] font-mono text-[#425466] space-y-0.5">
                <div>reg: {selected.regulation_id}</div>
                <div>portal: {selected.source_portal}</div>
                <div>threshold: {selected.threshold_type}</div>
                <div>due: {selected.due_date_rule}</div>
              </div>
            </div>
          )}
        </div>
      </Card>

      {/* ─── Graph ─── */}
      <div>
        <KGVisualization
          nodes={filteredNodes as any}
          edges={filteredEdges}
          onNodeClick={selectNode}
          highlightedNodeIds={highlightRecent ? recentNodeIds : EMPTY_NODE_IDS}
        />
      </div>
    </div>
  );
}
