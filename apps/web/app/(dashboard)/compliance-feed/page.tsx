"use client";

import { useApiAuth } from "@/lib/use-api-auth";
import { createApiClient } from "@/lib/api-client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Activity, ExternalLink, RefreshCw, ShieldCheck } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useToast } from "@/hooks/use-toast";

type PortalStatus = {
  status: string;
  url?: string;
  regulations_count?: number;
  latency_ms?: number;
  timestamp?: string;
  error?: string;
};

type PollState = {
  last_poll_at?: string | null;
  last_result?: { poll_statuses?: Record<string, PortalStatus>; changes_detected?: number } | null;
};

type RegulationDelta = {
  id: string;
  portal_name: string;
  detected_at?: string;
  delta_summary?: Record<string, unknown>;
  changed_regulation_ids?: string[];
  affected_business_count?: number;
  processed?: boolean;
};

const PORTAL_LABELS: Record<string, string> = {
  gstn_mock: "GSTN",
  epfo_mock: "EPFO",
  fssai_mock: "FSSAI",
  pt_states_mock: "State PT",
};

function formatDate(value?: string | null) {
  if (!value) return "Not checked yet";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("en-IN");
}

export default function ComplianceFeedPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const { toast } = useToast();
  const [poll, setPoll] = useState<PollState | null>(null);
  const [deltas, setDeltas] = useState<RegulationDelta[]>([]);
  const [selectedDelta, setSelectedDelta] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [pollState, deltaRows] = await Promise.all([
        api.get<PollState>("/admin/scraping-health"),
        api.get<RegulationDelta[]>("/admin/deltas"),
      ]);
      setPoll(pollState);
      setDeltas(deltaRows ?? []);
      setSelectedDelta((current) => current ?? deltaRows?.[0]?.id ?? null);
    } catch {
      setError("Could not load regulatory source status. Check the API connection and retry.");
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => { void load(); }, [load]);

  const refreshSources = async () => {
    if (refreshing) return;
    setRefreshing(true);
    setError(null);
    try {
      const state = await api.post<PollState>("/admin/refresh-sources");
      setPoll(state);
      const latestDeltas = await api.get<RegulationDelta[]>("/admin/deltas");
      setDeltas(latestDeltas ?? []);
      setSelectedDelta((current) => current ?? latestDeltas?.[0]?.id ?? null);
      const details = state.last_result;
      const failed = Object.values(details?.poll_statuses ?? {}).filter((source) => source.status !== "ok").length;
      toast({
        title: failed === 0 ? "Regulatory sources refreshed" : "Source refresh completed with errors",
        description: `${Object.keys(details?.poll_statuses ?? {}).length - failed} sources responding${details?.changes_detected ? ` · ${details.changes_detected} changes detected` : " · no new changes"}`,
        variant: failed === 0 ? undefined : "destructive",
      });
    } catch {
      setError("Source refresh failed. Existing source results are still shown.");
      toast({ title: "Source refresh failed", description: "Check the API and source connection, then retry.", variant: "destructive" });
    } finally {
      setRefreshing(false);
    }
  };

  const portalStatuses = poll?.last_result?.poll_statuses ?? {};
  const selected = deltas.find((delta) => delta.id === selectedDelta) ?? null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0A2540]">Regulatory Change Center</h1>
          <p className="mt-1 text-sm text-[#425466]">Live status from configured regulatory sources and detected changes.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={() => void load()} disabled={loading || refreshing}>
            <Activity className="mr-1.5 h-4 w-4" /> Reload status
          </Button>
          <Button onClick={refreshSources} disabled={refreshing || loading} className="bg-[#635BFF] hover:bg-[#5548e8]">
            <RefreshCw className={`mr-1.5 h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
            {refreshing ? "Checking sources…" : "Refresh sources"}
          </Button>
        </div>
      </div>

      {error && <div role="alert" className="rounded-lg border border-red-500/20 bg-red-500/5 px-4 py-3 text-sm text-red-700">{error}</div>}

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-black/[0.06] bg-white px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-medium">
          <ShieldCheck className="h-4 w-4 text-emerald-600" />
          {Object.values(portalStatuses).filter((source) => source.status === "ok").length} of {Object.keys(portalStatuses).length} sources responding
        </div>
        <div className="text-xs text-[#425466]">Last checked: {formatDate(poll?.last_poll_at)}</div>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
        {Object.entries(portalStatuses).map(([key, source]) => (
          <Card key={key} className="rounded-xl border border-black/[0.06] bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">{PORTAL_LABELS[key] ?? key.replace(/_/g, " ")}</h2>
              <Badge className={source.status === "ok" ? "border-emerald-500/20 bg-emerald-500/10 text-emerald-700" : "border-red-500/20 bg-red-500/10 text-red-700"}>
                {source.status}
              </Badge>
            </div>
            <div className="mt-3 space-y-1 text-xs text-[#425466]">
              <div>{source.regulations_count ?? 0} regulations available</div>
              {source.latency_ms != null && <div>{source.latency_ms} ms response</div>}
              {source.error && <div className="text-red-600">{source.error}</div>}
              <div>Checked {formatDate(source.timestamp)}</div>
            </div>
            {source.url && <a className="mt-3 inline-flex items-center gap-1 text-xs text-[#635BFF] hover:underline" href={source.url} target="_blank" rel="noreferrer">Open source <ExternalLink className="h-3 w-3" /></a>}
          </Card>
        ))}
        {!loading && Object.keys(portalStatuses).length === 0 && (
          <Card className="rounded-xl border border-dashed border-black/[0.08] bg-white p-6 text-sm text-[#425466] md:col-span-2 xl:col-span-4">No source checks have been recorded yet. Refresh sources to run the first check.</Card>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold">Detected changes</h2>
              <p className="mt-0.5 text-xs text-[#425466]">{deltas.length} recorded changes</p>
            </div>
            <Link href="/registry" className="text-xs font-medium text-[#635BFF] hover:underline">Review Rule Packs</Link>
          </div>
          <div className="mt-3 max-h-[520px] space-y-2 overflow-y-auto">
            {deltas.map((delta) => (
              <button
                type="button"
                key={delta.id}
                onClick={() => setSelectedDelta(delta.id)}
                className={`w-full rounded-lg border p-3 text-left transition-colors ${selectedDelta === delta.id ? "border-[#635BFF]/30 bg-[#635BFF]/[0.04]" : "border-black/[0.06] hover:bg-[#F6F9FC]"}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold">{PORTAL_LABELS[delta.portal_name] ?? delta.portal_name}</span>
                  <span className="text-[10px] text-[#425466]">{formatDate(delta.detected_at)}</span>
                </div>
                <div className="mt-1 text-xs text-[#425466]">{delta.changed_regulation_ids?.length ?? 0} regulations changed · {delta.affected_business_count ?? 0} businesses affected</div>
              </button>
            ))}
            {!loading && deltas.length === 0 && <div className="py-8 text-center text-sm text-[#425466]">No regulatory changes have been detected yet.</div>}
          </div>
        </Card>

        <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
          <h2 className="text-sm font-semibold">Change details</h2>
          {selected ? (
            <div className="mt-3 space-y-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge>{PORTAL_LABELS[selected.portal_name] ?? selected.portal_name}</Badge>
                <span className="text-xs text-[#425466]">{formatDate(selected.detected_at)}</span>
                <Badge className={selected.processed ? "border-emerald-500/20 bg-emerald-500/10 text-emerald-700" : "border-amber-500/20 bg-amber-500/10 text-amber-700"}>{selected.processed ? "processed" : "pending"}</Badge>
              </div>
              <div><span className="font-medium">Affected businesses:</span> {selected.affected_business_count ?? 0}</div>
              <div>
                <div className="mb-1 font-medium">Changed regulation IDs</div>
                <div className="flex flex-wrap gap-1.5">
                  {(selected.changed_regulation_ids ?? []).map((id) => <Badge key={id} variant="secondary" className="font-mono">{id}</Badge>)}
                  {!selected.changed_regulation_ids?.length && <span className="text-xs text-[#425466]">No regulation IDs recorded.</span>}
                </div>
              </div>
              {selected.delta_summary && <pre className="max-h-64 overflow-auto rounded-lg bg-[#F6F9FC] p-3 text-[11px]">{JSON.stringify(selected.delta_summary, null, 2)}</pre>}
            </div>
          ) : (
            <div className="mt-8 text-center text-sm text-[#425466]">Select a detected change to inspect its recorded details.</div>
          )}
        </Card>
      </div>

      <p className="text-[11px] italic text-[#425466]">Not tax advice. Verify with a Chartered Accountant.</p>
    </div>
  );
}
