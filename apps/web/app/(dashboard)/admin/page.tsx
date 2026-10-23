"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useApiAuth } from "@/lib/use-api-auth";
import { createApiClient } from "@/lib/api-client";
import { useToast } from "@/hooks/use-toast";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { RefreshCw, ExternalLink } from "lucide-react";

const PORTAL_NAMES: Record<string, string> = { gstn_mock: "GSTN", epfo_mock: "EPFO", fssai_mock: "FSSAI", pt_states_mock: "State PT" };

export default function AdminPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const { toast } = useToast();
  const [stats, setStats] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [dpdp, setDpdp] = useState<any>(null);
  const [poll, setPoll] = useState<any>(null);
  const [syntheticManifest, setSyntheticManifest] = useState<any>(null);
  const [syntheticConfig, setSyntheticConfig] = useState({ seed: 42, vendors: 15, invoices: 25, employees: 10 });
  const [generatingSynthetic, setGeneratingSynthetic] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [st, businessRows, dp, synthetic, pollState] = await Promise.all([
        api.get("/admin/stats"),
        api.get<any[]>("/admin/users"),
        api.get("/admin/dpdp/stats"),
        api.get<any>("/demo/synthetic"),
        api.get("/admin/scraping-health"),
      ]);
      setStats(st); setUsers(businessRows ?? []); setDpdp(dp); setSyntheticManifest(synthetic); setPoll(pollState);
    } catch {
      toast({ title: "Admin data could not be loaded", description: "Check the API connection and retry.", variant: "destructive" });
    } finally {
      setLoading(false);
    }
  }, [api, toast]);

  useEffect(() => { void load(); }, [load]);

  const refreshSources = async () => {
    setRefreshing(true);
    try {
      const state = await api.post<any>("/admin/refresh-sources");
      setPoll(state);
      const sources = Object.values(state.last_result?.poll_statuses ?? []) as any[];
      const responding = sources.filter((source) => source.status === "ok").length;
      toast({ title: "Source check complete", description: `${responding} of ${sources.length} configured sources responded.` });
    } catch {
      toast({ title: "Source check failed", description: "Check API and regulatory source connectivity.", variant: "destructive" });
    } finally {
      setRefreshing(false);
    }
  };

  const reseed = async () => {
    try {
      await api.post("/admin/seed");
      toast({ title: "Business data loaded", description: "The local workspace has been refreshed from the seed files." });
      await load();
    } catch {
      toast({ title: "Could not load business data", variant: "destructive" });
    }
  };

  const resetWorkspace = async () => {
    if (!window.confirm("Reset stored obligations, alerts, and consent flags for every business in this local workspace?")) return;
    try {
      await api.post("/admin/reset-demo");
      toast({ title: "Compliance workspace reset", description: "Obligations, alerts, and consent flags were reset." });
      await load();
    } catch {
      toast({ title: "Workspace reset failed", variant: "destructive" });
    }
  };

  const regenerateSynthetic = async () => {
    if (generatingSynthetic) return;
    setGeneratingSynthetic(true);
    try {
      const manifest = await api.post<any>("/demo/synthetic/generate", syntheticConfig);
      setSyntheticManifest(manifest);
      toast({ title: "Synthetic dataset generated", description: `${manifest.counts?.invoices ?? 0} invoices · ${manifest.counts?.vendors ?? 0} vendors · seed ${manifest.seed}` });
    } catch {
      toast({ title: "Dataset generation failed", description: "Check generator availability and the requested record counts.", variant: "destructive" });
    } finally {
      setGeneratingSynthetic(false);
    }
  };

  const pollStatuses = poll?.last_result?.poll_statuses ?? {};

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><h1 className="text-xl font-bold tracking-tight text-[#0A2540]">Settings & Admin</h1><p className="mt-1 text-xs text-[#425466]">Manage regulatory connections, generated fixtures, and local business records.</p></div><Button variant="outline" onClick={load} disabled={loading}><RefreshCw className="mr-1.5 h-3.5 w-3.5" />Reload</Button></div>

      <Card className="rounded-2xl border border-black/[0.06] bg-white p-5">
        <div className="flex items-center justify-between gap-3"><div><h2 className="text-sm font-semibold">Regulatory source connections</h2><p className="mt-1 text-xs text-[#425466]">Live checks use the portal URLs configured in the local environment.</p></div><Button onClick={refreshSources} disabled={refreshing}><RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />{refreshing ? "Checking…" : "Refresh sources"}</Button></div>
        <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-4">{Object.entries(pollStatuses).map(([key, value]: [string, any]) => <div key={key} className="rounded-lg border border-black/[0.06] p-3"><div className="flex items-center justify-between gap-2"><span className="text-xs font-semibold">{PORTAL_NAMES[key] ?? key}</span><Badge className={value.status === "ok" ? "border-emerald-500/20 bg-emerald-500/10 text-emerald-700" : "border-red-500/20 bg-red-500/10 text-red-700"}>{value.status}</Badge></div><div className="mt-1 text-[10px] text-[#425466]">{value.regulations_count ?? 0} regulations · {value.latency_ms ?? "—"} ms</div><a className="mt-2 inline-flex items-center gap-1 text-[10px] text-[#635BFF] hover:underline" href={value.url} target="_blank" rel="noreferrer">Open source <ExternalLink className="h-3 w-3" /></a></div>)}{!loading && !Object.keys(pollStatuses).length && <div className="text-xs text-[#425466]">No source checks recorded yet.</div>}</div>
        <div className="mt-2 text-[10px] text-[#425466]">Last checked: {poll?.last_poll_at ? new Date(poll.last_poll_at).toLocaleString("en-IN") : "—"}</div>
      </Card>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">{[["Businesses", stats?.total_businesses], ["Obligations", stats?.total_obligations], ["HITL Pending", stats?.hitl_pending], ["Alerts", stats?.total_alerts], ["CAAL Entries", stats?.caal_entries]].map(([label, value]) => <Card key={String(label)} className="rounded-2xl border border-black/[0.06] bg-white p-4"><div className="text-[10px] uppercase text-[#425466]">{label}</div><div className="mt-1 text-xl font-mono font-semibold">{value ?? "—"}</div></Card>)}</div>

      <Card className="rounded-2xl border border-black/[0.06] bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="text-sm font-semibold">Synthetic data management</h2><p className="mt-1 text-xs text-[#425466]">Generate repeatable local fixtures. Compliance calculations remain deterministic.</p></div><Badge className="border-emerald-500/20 bg-emerald-500/10 text-emerald-700">LOCAL · SYNTHETIC</Badge></div>
        <div className="mt-4 grid grid-cols-2 items-end gap-3 md:grid-cols-5">{(["seed", "vendors", "invoices", "employees"] as const).map((field) => <label key={field} className="text-[9px] uppercase text-[#425466]">{field}<Input type="number" min={field === "seed" ? undefined : 1} max={field === "invoices" ? 5000 : 1000} className="mt-1 h-8 text-xs" value={syntheticConfig[field]} onChange={(event) => setSyntheticConfig((current) => ({ ...current, [field]: Number(event.target.value) }))} /></label>)}<Button onClick={regenerateSynthetic} disabled={generatingSynthetic}><RefreshCw className={`mr-1 h-3.5 w-3.5 ${generatingSynthetic ? "animate-spin" : ""}`} />{generatingSynthetic ? "Generating…" : "Generate dataset"}</Button></div>
        {syntheticManifest?.counts && <div className="mt-3 text-[10px] text-[#425466]">Current dataset: {syntheticManifest.counts.vendors} vendors · {syntheticManifest.counts.invoices} invoices · {syntheticManifest.counts.payslips} employees · seed {syntheticManifest.seed} · Great Generator {syntheticManifest.generator?.version}</div>}
        <div className="mt-2 text-[10px] text-[#425466]">Synthetic data is not anonymized production data. Do not use real business records as generator input.</div>
      </Card>

      <Card className="rounded-2xl border border-black/[0.06] bg-white p-5"><div className="flex items-center justify-between gap-3"><div><h2 className="text-sm font-semibold">Business workspace</h2><p className="mt-1 text-xs text-[#425466]">{users.length} businesses connected to this local workspace.</p></div><div className="flex gap-2"><Button variant="outline" onClick={reseed}>Load seed data</Button><Button variant="destructive" onClick={resetWorkspace}>Reset compliance data</Button></div></div><div className="mt-4 overflow-x-auto"><table className="w-full text-sm"><thead className="text-left text-[10px] uppercase text-[#425466]"><tr><th className="py-2 pr-3">Name</th><th className="pr-3">Type</th><th className="pr-3">State</th><th className="pr-2">GST</th><th className="pr-2">PF</th><th className="pr-2">FSSAI</th><th>PT</th></tr></thead><tbody>{users.map((user) => <tr key={user.id} className="border-t border-black/[0.04]"><td className="py-2 pr-3 font-medium">{user.name}</td><td className="pr-3 text-xs text-[#425466]">{user.business_type}</td><td className="pr-3 text-xs text-[#425466]">{user.state}</td><td>{user.gst_registered ? "✓" : "—"}</td><td>{user.pf_registered ? "✓" : "—"}</td><td>{user.fssai_registered ? "✓" : "—"}</td><td>{user.pt_state ? "✓" : "—"}</td></tr>)}</tbody></table></div></Card>

      <Card className="rounded-2xl border border-black/[0.06] bg-white p-5"><h2 className="text-sm font-semibold">DPDP status</h2><div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3">{[["Vault tokens", dpdp?.vault_tokens_count ?? 0], ["Consent given", dpdp?.consent_given_count ?? 0], ["Last breach check", dpdp?.last_breach_check_at ? new Date(dpdp.last_breach_check_at).toLocaleString("en-IN") : "—"]].map(([label, value]) => <div key={String(label)} className="rounded-lg border border-black/[0.06] bg-[#F6F9FC]/50 p-3"><div className="text-[10px] uppercase text-[#425466]">{label}</div><div className="mt-1 font-mono text-sm">{value}</div></div>)}</div></Card>
      <p className="text-[11px] italic text-[#425466]">Not tax advice. Verify with a Chartered Accountant.</p>
    </div>
  );
}
