"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useApiAuth } from "@/lib/use-api-auth";
import { createApiClient } from "@/lib/api-client";
import { useToast } from "@/hooks/use-toast";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { CheckCircle2, Download, GitBranch, ShieldCheck } from "lucide-react";

type Rule = { rule_id: string; pack_slug: string; version: string; domain: string; jurisdiction?: string; title: string; status: string; effective_from?: string };
type RuleDetail = Rule & { effective_to?: string; thresholds?: Array<Record<string, unknown>>; citations?: Array<Record<string, unknown>>; inputs?: Array<Record<string, unknown>> };
type Version = { version: string; content_id: string; published_at?: string; title?: string };

const domainColors: Record<string, string> = {
  gst: "bg-blue-500/10 text-blue-700 border-blue-500/20",
  income_tax_tds: "bg-red-500/10 text-red-700 border-red-500/20",
  payroll_pf: "bg-emerald-500/10 text-emerald-700 border-emerald-500/20",
  payroll_esic: "bg-teal-500/10 text-teal-700 border-teal-500/20",
  professional_tax: "bg-purple-500/10 text-purple-700 border-purple-500/20",
};

export default function RegistryPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const { toast } = useToast();
  const [rules, setRules] = useState<Rule[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<RuleDetail | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [filterDomain, setFilterDomain] = useState("all");
  const [filterText, setFilterText] = useState("");
  const [integrity, setIntegrity] = useState<Record<string, unknown> | null>(null);
  const [diff, setDiff] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);

  const loadRules = useCallback(async () => {
    setLoading(true);
    try {
      const response = await api.get<{ rules: Rule[] }>("/v1/rules");
      const rows = response.rules ?? [];
      setRules(rows);
      setSelectedId((current) => rows.some((rule) => rule.rule_id === current) ? current : rows[0]?.rule_id ?? "");
    } catch {
      toast({ title: "Rule Packs could not be loaded", description: "Check the API connection and try again.", variant: "destructive" });
    } finally {
      setLoading(false);
    }
  }, [api, toast]);

  useEffect(() => { void loadRules(); }, [loadRules]);

  useEffect(() => {
    if (!selectedId) { setDetail(null); setVersions([]); return; }
    let cancelled = false;
    Promise.all([
      api.get<RuleDetail>(`/v1/rules/${encodeURIComponent(selectedId)}`),
      api.get<{ versions: Version[] }>(`/v1/rules/${encodeURIComponent(selectedId)}/versions`),
    ]).then(([rule, versionRows]) => {
      if (!cancelled) { setDetail(rule); setVersions(versionRows.versions ?? []); setDiff(null); }
    }).catch(() => {
      if (!cancelled) toast({ title: "Rule details could not be loaded", variant: "destructive" });
    });
    return () => { cancelled = true; };
  }, [api, selectedId, toast]);

  const filtered = rules.filter((rule) => {
    const matchesDomain = filterDomain === "all" || rule.domain === filterDomain;
    const query = filterText.trim().toLowerCase();
    const matchesQuery = !query || `${rule.title} ${rule.rule_id} ${rule.pack_slug}`.toLowerCase().includes(query);
    return matchesDomain && matchesQuery;
  });
  const domains = Array.from(new Set(rules.map((rule) => rule.domain))).sort();

  const verifyIntegrity = async () => {
    try {
      const result = await api.get<Record<string, unknown>>("/v1/rules/integrity");
      setIntegrity(result);
      toast({ title: result.ok ? "Rule Pack integrity verified" : "Integrity issues found", description: `${result.checked ?? 0} stored packs checked.`, variant: result.ok ? undefined : "destructive" });
    } catch {
      toast({ title: "Integrity check failed", variant: "destructive" });
    }
  };

  const viewDiff = async () => {
    if (versions.length < 2 || !detail) {
      toast({ title: "No version diff available", description: "This rule has fewer than two published versions." });
      return;
    }
    const [from, to] = [versions[versions.length - 2].version, versions[versions.length - 1].version];
    try {
      const result = await api.get<{ diff: Record<string, unknown> }>(`/v1/rules/${encodeURIComponent(detail.rule_id)}/diff?from_version=${encodeURIComponent(from)}&to_version=${encodeURIComponent(to)}`);
      setDiff({ from, to, ...result.diff });
    } catch {
      toast({ title: "Could not load version diff", variant: "destructive" });
    }
  };

  const exportRule = () => {
    if (!detail) return;
    const blob = new Blob([JSON.stringify(detail, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${detail.rule_id}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><h1 className="text-xl font-bold tracking-tight text-[#0A2540]">Rule Pack Registry</h1><p className="mt-1 text-xs text-[#425466]">Live rules, versions, citations, and content integrity from the local registry.</p></div>
        <div className="flex gap-2"><Button variant="outline" onClick={loadRules} disabled={loading}>Reload registry</Button><Link href="/obligation-graph" className="inline-flex items-center gap-1 rounded-md border border-black/[0.08] px-3 py-2 text-xs hover:bg-[#F6F9FC]"><GitBranch className="h-3.5 w-3.5" />Dependency graph</Link></div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
          <div className="flex flex-wrap gap-2">
            <input aria-label="Search rules" className="min-w-48 flex-1 rounded-lg border border-black/[0.08] px-3 py-2 text-xs" value={filterText} onChange={(event) => setFilterText(event.target.value)} placeholder="Search rules…" />
            <select aria-label="Filter by domain" className="rounded-lg border border-black/[0.08] bg-white px-3 py-2 text-xs" value={filterDomain} onChange={(event) => setFilterDomain(event.target.value)}>
              <option value="all">All domains</option>{domains.map((domain) => <option key={domain} value={domain}>{domain.replace(/_/g, " ")}</option>)}
            </select>
          </div>
          <div className="mt-3 max-h-[640px] space-y-2 overflow-y-auto">
            {filtered.map((rule) => <button type="button" key={rule.rule_id} onClick={() => setSelectedId(rule.rule_id)} className={`w-full rounded-lg border p-3 text-left ${selectedId === rule.rule_id ? "border-[#635BFF]/30 bg-[#635BFF]/[0.04]" : "border-black/[0.06] hover:bg-[#F6F9FC]"}`}>
              <div className="flex items-center justify-between gap-2"><span className="text-sm font-semibold">{rule.title}</span><Badge className={domainColors[rule.domain] ?? ""}>{rule.status}</Badge></div>
              <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] font-mono text-[#425466]"><span>{rule.rule_id}</span><span>{rule.domain}</span><span>{rule.jurisdiction}</span><span>v{rule.version}</span></div>
            </button>)}
            {!loading && filtered.length === 0 && <div className="py-10 text-center text-sm text-[#425466]">{rules.length ? "No rules match these filters." : "No active Rule Packs are published in the registry."}</div>}
          </div>
        </Card>

        <div className="space-y-3">
          <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
            <div className="flex items-center justify-between gap-2"><h2 className="text-sm font-semibold">Rule details</h2>{detail && <Badge>{detail.status}</Badge>}</div>
            {detail ? <>
              <div className="mt-3 text-sm font-medium">{detail.title}</div>
              <dl className="mt-3 space-y-2 text-xs">
                <div className="flex justify-between gap-3"><dt className="text-[#425466]">Rule ID</dt><dd className="font-mono text-right">{detail.rule_id}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-[#425466]">Pack</dt><dd className="font-mono">{detail.pack_slug}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-[#425466]">Version</dt><dd className="font-mono">{detail.version}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-[#425466]">Jurisdiction</dt><dd>{detail.jurisdiction ?? "—"}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-[#425466]">Effective from</dt><dd>{detail.effective_from ?? "—"}</dd></div>
              </dl>
              {!!detail.thresholds?.length && <div className="mt-3"><div className="text-[10px] font-semibold uppercase text-[#425466]">Thresholds</div><pre className="mt-1 max-h-36 overflow-auto rounded bg-[#F6F9FC] p-2 text-[10px]">{JSON.stringify(detail.thresholds, null, 2)}</pre></div>}
              {!!detail.citations?.length && <div className="mt-3"><div className="text-[10px] font-semibold uppercase text-[#425466]">Citations</div><pre className="mt-1 max-h-36 overflow-auto rounded bg-[#F6F9FC] p-2 text-[10px]">{JSON.stringify(detail.citations, null, 2)}</pre></div>}
            </> : <p className="mt-3 text-xs text-[#425466]">Select a rule to view its current details.</p>}
          </Card>

          <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
            <h2 className="text-sm font-semibold">Published versions</h2>
            <div className="mt-2 space-y-1">{versions.map((version) => <div key={version.content_id} className="flex items-center justify-between gap-2 rounded bg-[#F6F9FC] px-2 py-1.5 text-[10px] font-mono"><span>{version.version}</span><span className="truncate text-[#425466]">{version.content_id}</span></div>)}{!versions.length && <div className="text-xs text-[#425466]">No version history is available.</div>}</div>
          </Card>

          <div className="grid grid-cols-1 gap-2">
            <Button variant="outline" onClick={viewDiff} disabled={!detail}><GitBranch className="mr-2 h-3.5 w-3.5" />View latest version diff</Button>
            <Button variant="outline" onClick={verifyIntegrity}><ShieldCheck className="mr-2 h-3.5 w-3.5" />Verify registry integrity</Button>
            <Button variant="outline" onClick={exportRule} disabled={!detail}><Download className="mr-2 h-3.5 w-3.5" />Export selected rule JSON</Button>
          </div>
          {diff && <Card className="rounded-xl border border-black/[0.06] bg-white p-3"><div className="text-xs font-semibold">Version diff</div><pre className="mt-2 max-h-56 overflow-auto text-[10px]">{JSON.stringify(diff, null, 2)}</pre></Card>}
          {integrity && <Card className={`rounded-xl border p-3 ${integrity.ok ? "border-emerald-500/20 bg-emerald-500/5" : "border-red-500/20 bg-red-500/5"}`}><div className="flex items-center gap-2 text-xs font-semibold">{integrity.ok ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : <ShieldCheck className="h-4 w-4 text-red-600" />}{integrity.ok ? "Registry integrity verified" : "Integrity issues detected"}</div><div className="mt-1 text-[10px] text-[#425466]">{String(integrity.checked ?? 0)} objects checked</div>{Array.isArray(integrity.corrupt) && integrity.corrupt.length > 0 && <pre className="mt-2 overflow-auto text-[10px]">{JSON.stringify(integrity.corrupt, null, 2)}</pre>}</Card>}
        </div>
      </div>
      <p className="text-[11px] italic text-[#425466]">Not tax advice. Verify with a Chartered Accountant.</p>
    </div>
  );
}
