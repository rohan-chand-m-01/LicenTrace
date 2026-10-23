"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */

import { useApiAuth } from "@/lib/use-api-auth";
import { useEffect, useMemo, useState } from "react";
import { createApiClient } from "@/lib/api-client";
import { useWebSocket } from "@/hooks/useWebSocket";
import { useAuditTrail } from "@/hooks/useAuditTrail";
import { useComplianceAlerts } from "@/hooks/useComplianceAlerts";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfidenceScore } from "@/components/compliance/ConfidenceScore";
import { AgentStatusPanel } from "@/components/agents/AgentStatusPanel";
import { Eye, Zap, ClipboardCheck, TrendingUp, AlertTriangle, CheckCircle2, Shield, ArrowUpRight } from "lucide-react";
import Link from "next/link";

type BusinessRow = {
  id: string;
  name: string;
  business_type?: string;
  state?: string;
  gst_registered?: boolean;
  pf_registered?: boolean;
  esi_registered?: boolean;
  fssai_registered?: boolean;
  pt_state?: string | null;
  total?: number;
  pending?: number;
  overdue?: number;
  compliant?: number;
  health_score?: number;
  last_updated?: string;
};

const AGENT_COLORS: Record<string, string> = {
  irda: "text-[#635BFF]",
  drca: "text-[#00D4FF]",
  coce: "text-[#FF6B00]",
  caal: "text-[#7A00FF]",
  hitl: "text-[#D100D1]",
  gst: "text-[#0A2540]",
  payroll: "text-[#FF5E62]",
};

function getAgentColor(name: string): string {
  const key = name.toLowerCase().split(/[\s_-]/)[0];
  return AGENT_COLORS[key] ?? "text-[#425466]";
}

export default function DashboardPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const ws = useWebSocket({ url: process.env.NEXT_PUBLIC_WS_URL || "ws://localhost:8001/ws/retrigger" });

  const [businesses, setBusinesses] = useState<BusinessRow[] | null>(null);
  const [stats, setStats] = useState<{
    hitl_pending?: number;
    regulation_changes_24h?: number;
    total_alerts?: number;
    total_obligations?: number;
    caal_entries?: number;
    graph_nodes?: number;
  } | null>(null);

  const { entries, fetchLedger } = useAuditTrail();
  const firstBusinessId = businesses?.[0]?.id;
  const { alerts, unreadCount, refresh: refreshAlerts } = useComplianceAlerts(firstBusinessId, ws.lastEvent);

  const refresh = async () => {
    const [biz, st] = await Promise.all([api.get<BusinessRow[]>("/compliance/businesses"), api.get<any>("/admin/stats")]);
    setBusinesses(biz);
    setStats(st as any);
    await fetchLedger({ page: 1, pageSize: 20 });
    await refreshAlerts();
  };

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!ws.lastEvent) return;
    if (ws.lastEvent.event === "regulation_change" || ws.lastEvent.event === "hitl_escalation") {
      refresh();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ws.lastEvent]);

  const overdueCount = (businesses ?? []).reduce((acc, b) => acc + (b.overdue ?? 0), 0);
  const pendingCount = (businesses ?? []).reduce((acc, b) => acc + (b.pending ?? 0), 0);
  const compliantCount = (businesses ?? []).reduce((acc, b) => acc + (b.compliant ?? 0), 0);
  const healthAvg =
    businesses && businesses.length > 0
      ? businesses.reduce((acc, b) => acc + (b.health_score ?? 100), 0) / businesses.length
      : 0;

  return (
    <div className="space-y-6">
      {/* Welcome Banner */}
      <div className="relative overflow-hidden rounded-2xl bg-gradient-to-r from-[#635BFF] to-[#7A73FF] p-6 shadow-lg shadow-[#635BFF]/10 animate-fade-in-up">
        <div className="absolute inset-0 opacity-10">
          <div className="absolute inset-0 bg-[repeating-linear-gradient(45deg,rgba(255,255,255,0.04)_0px,rgba(255,255,255,0.04)_1px,transparent_1px,transparent_30px)]" />
        </div>
        <div className="relative flex items-center justify-between">
          <div>
            <h1 className="text-[22px] font-bold text-white">Welcome to your compliance workspace</h1>
            <p className="text-[14px] text-white/70 mt-1">Monitor obligations, review regulatory updates, and manage filing readiness from one workspace.</p>
          </div>
          <Link href="/obligation-graph" className="inline-flex items-center gap-2 px-5 py-2.5 bg-white/15 backdrop-blur-sm border border-white/20 text-white text-[13px] font-semibold rounded-full hover:bg-white/25 transition-all">
            View obligations <ArrowUpRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* ─── ROW 1: Agent Status Panel ─── */}
      <div className="animate-fade-in-up">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-[15px] font-semibold text-[#0A2540]">Agent Status</h2>
          <div className="flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-dot-pulse" />
            <span className="text-[12px] text-[#425466]">
              {ws.lastEvent ? `Last: ${ws.lastEvent.event}` : "Awaiting events…"}
            </span>
          </div>
        </div>
        <AgentStatusPanel />
      </div>

      {/* ─── ROW 2: KPI Cards ─── */}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-4 animate-fade-in-up stagger-1">
        {/* Health Score */}
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5 relative overflow-hidden hover:-translate-y-1 hover:shadow-lg hover:shadow-black/[0.04] transition-all duration-300 group">
          <div className="flex items-center gap-3 mb-3">
            <div className="h-9 w-9 rounded-xl bg-emerald-500/10 flex items-center justify-center">
              <CheckCircle2 className="h-4.5 w-4.5 text-emerald-600" />
            </div>
            <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">Compliance Health</div>
          </div>
          <ConfidenceScore score={(healthAvg ?? 0) / 100} size="lg" />
          <div className="mt-2 text-[12px] text-[#425466]">
            avg across {businesses?.length ?? 0} businesses
          </div>
        </Card>

        {/* Active Obligations */}
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5 relative overflow-hidden hover:-translate-y-1 hover:shadow-lg hover:shadow-black/[0.04] transition-all duration-300 group">
          <div className="flex items-center gap-3 mb-3">
            <div className="h-9 w-9 rounded-xl bg-[#635BFF]/10 flex items-center justify-center">
              <TrendingUp className="h-4.5 w-4.5 text-[#635BFF]" />
            </div>
            <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">Active Obligations</div>
          </div>
          <div className="text-3xl font-bold text-[#0A2540]">{pendingCount + overdueCount}</div>
          <div className="mt-2 flex items-center gap-3 text-[12px]">
            <span className="text-amber-600 font-medium">pending {pendingCount}</span>
            <span className="text-[#425466]">•</span>
            <span className="text-red-500 font-medium">overdue {overdueCount}</span>
            <span className="text-[#425466]">•</span>
            <span className="text-emerald-600 font-medium">done {compliantCount}</span>
          </div>
        </Card>

        {/* HITL Queue */}
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5 relative overflow-hidden hover:-translate-y-1 hover:shadow-lg hover:shadow-black/[0.04] transition-all duration-300 group">
          <div className="flex items-center gap-3 mb-3">
            <div className="h-9 w-9 rounded-xl bg-[#FF6B00]/10 flex items-center justify-center">
              <Shield className="h-4.5 w-4.5 text-[#FF6B00]" />
            </div>
            <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">HITL Queue</div>
          </div>
          <div className="text-3xl font-bold text-[#0A2540]">{stats?.hitl_pending ?? 0}</div>
          <div className="mt-2">
            {stats?.hitl_pending && stats.hitl_pending > 0 ? (
              <span className="text-[12px] font-medium text-[#FF6B00] flex items-center gap-1.5">
                <AlertTriangle className="h-3 w-3" />
                Requires Attention
              </span>
            ) : (
              <span className="text-[12px] font-medium text-emerald-600">✓ All clear</span>
            )}
          </div>
        </Card>

        {/* Regulation Changes */}
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5 relative overflow-hidden hover:-translate-y-1 hover:shadow-lg hover:shadow-black/[0.04] transition-all duration-300">
          <div className="flex items-center gap-3 mb-3">
            <div className="h-9 w-9 rounded-xl bg-[#7A00FF]/10 flex items-center justify-center">
              <Zap className="h-4.5 w-4.5 text-[#7A00FF]" />
            </div>
            <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">Reg Changes (24h)</div>
          </div>
          <div className="text-3xl font-bold text-[#0A2540]">{stats?.regulation_changes_24h ?? 0}</div>
          <div className="mt-2 text-[12px] text-[#425466]">via IRDA watcher</div>
        </Card>
      </div>

      {/* ─── ROW 3: Feed + Activity ─── */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3 animate-fade-in-up stagger-2">
        {/* Compliance Feed */}
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5 lg:col-span-2">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h3 className="text-[15px] font-semibold text-[#0A2540]">Live Compliance Feed</h3>
              <div className="mt-0.5 text-[12px] text-[#425466]">{unreadCount} unread alerts</div>
            </div>
            <Link href="/compliance-feed" className="text-[13px] font-medium text-[#635BFF] hover:text-[#7A73FF] transition-colors inline-flex items-center gap-1">
              View all <ArrowUpRight className="h-3 w-3" />
            </Link>
          </div>
          <div className="space-y-2 max-h-[320px] overflow-y-auto pr-2">
            {!businesses ? (
              <div className="space-y-2">
                <Skeleton className="h-12 w-full bg-[#F6F9FC]" />
                <Skeleton className="h-12 w-full bg-[#F6F9FC]" />
                <Skeleton className="h-12 w-full bg-[#F6F9FC]" />
              </div>
            ) : alerts.length === 0 ? (
              <div className="text-[14px] text-[#425466] text-center py-8">No regulatory changes have been detected yet.</div>
            ) : (
              alerts.slice(0, 10).map((a, idx) => (
                <div
                  key={a.id}
                  className="rounded-xl border border-black/[0.04] bg-[#F6F9FC]/50 p-3.5 hover:bg-[#F6F9FC] transition-colors animate-fade-in-up"
                  style={{ animationDelay: `${idx * 50}ms` }}
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="text-[14px] font-medium text-[#0A2540]">{a.title ?? "Alert"}</div>
                    <Badge
                      className={
                        a.is_read
                          ? "bg-[#F0F2F5] text-[#425466] border-black/[0.04] text-[10px]"
                          : "bg-[#635BFF]/10 text-[#635BFF] border-[#635BFF]/15 text-[10px]"
                      }
                    >
                      {a.is_read ? "read" : "unread"}
                    </Badge>
                  </div>
                  <div className="mt-1 text-[13px] text-[#425466] line-clamp-1">{a.message}</div>
                  <div className="mt-1.5 text-[10px] font-mono text-[#425466]">{a.created_at}</div>
                </div>
              ))
            )}
          </div>
        </Card>

        {/* Agent Activity Log */}
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-[15px] font-semibold text-[#0A2540]">Agent Activity (CAAL)</h3>
            <Link href="/audit-trail" className="text-[13px] font-medium text-[#635BFF] hover:text-[#7A73FF] transition-colors inline-flex items-center gap-1">
              Full trail <ArrowUpRight className="h-3 w-3" />
            </Link>
          </div>
          <div className="space-y-1.5 max-h-[320px] overflow-y-auto pr-2 font-mono text-[11px]">
            {entries.length === 0 ? (
              <div className="space-y-2">
                <Skeleton className="h-8 w-full bg-[#F6F9FC]" />
                <Skeleton className="h-8 w-full bg-[#F6F9FC]" />
                <Skeleton className="h-8 w-full bg-[#F6F9FC]" />
              </div>
            ) : (
              entries.map((e) => (
                <div key={e.id} className="rounded-lg border border-black/[0.04] bg-[#F6F9FC]/50 px-3 py-2">
                  <div className="text-[#425466] text-[10px]">{e.timestamp}</div>
                  <div className="mt-0.5">
                    <span className={getAgentColor(e.agent_name)}>[{e.agent_name}]</span>{" "}
                    <span className="text-[#0A2540]/70">{e.action_type}</span>{" "}
                    {e.business_id && (
                      <span className="text-[#425466] text-[10px]">{String(e.business_id).slice(0, 8)}…</span>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </Card>
      </div>

      {/* ─── ROW 4: Business Table ─── */}
      <Card className="bg-white border border-black/[0.06] rounded-2xl p-5 animate-fade-in-up stagger-3">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h3 className="text-[15px] font-semibold text-[#0A2540]">Business Compliance Table</h3>
            <div className="mt-0.5 text-[12px] text-[#425466]">{businesses?.length ?? 0} businesses</div>
          </div>
        </div>
        <div className="overflow-x-auto">
          {!businesses ? (
            <Skeleton className="h-24 w-full bg-[#F6F9FC]" />
          ) : (
            <table className="w-full text-[13px]">
              <thead className="text-left text-[11px] font-semibold text-[#425466] uppercase tracking-wider">
                <tr className="border-b border-black/[0.04]">
                  <th className="py-3 pr-4">Business</th>
                  <th className="pr-4">Type</th>
                  <th className="pr-4">State</th>
                  <th className="pr-2">GST</th>
                  <th className="pr-2">PF</th>
                  <th className="pr-2">FSSAI</th>
                  <th className="pr-2">PT</th>
                  <th className="pr-4">Obligations</th>
                  <th className="pr-4 min-w-[160px]">Health</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {businesses.map((b) => {
                  const health = Math.round(b.health_score ?? 0);
                  const healthColor =
                    health > 80 ? "bg-emerald-500" : health > 50 ? "bg-amber-500" : "bg-red-500";
                  return (
                    <tr key={b.id} className="border-b border-black/[0.03] hover:bg-[#F6F9FC]/50 transition-colors">
                      <td className="py-3 pr-4 font-medium text-[#0A2540]">{b.name}</td>
                      <td className="pr-4 text-[#425466] text-[12px]">{b.business_type}</td>
                      <td className="pr-4 text-[#425466] text-[12px] font-mono">{b.state}</td>
                      <td className="pr-2">{b.gst_registered ? <span className="text-emerald-600">✓</span> : <span className="text-[#425466]">—</span>}</td>
                      <td className="pr-2">{b.pf_registered ? <span className="text-emerald-600">✓</span> : <span className="text-[#425466]">—</span>}</td>
                      <td className="pr-2">{b.fssai_registered ? <span className="text-emerald-600">✓</span> : <span className="text-[#425466]">—</span>}</td>
                      <td className="pr-2">{b.pt_state ? <span className="text-emerald-600">✓</span> : <span className="text-[#425466]">—</span>}</td>
                      <td className="pr-4 font-mono text-[11px]">
                        <span className="text-emerald-600">{b.compliant ?? 0}</span>
                        <span className="text-[#425466]"> / </span>
                        <span className="text-amber-600">{b.pending ?? 0}</span>
                        <span className="text-[#425466]"> / </span>
                        <span className="text-red-500">{b.overdue ?? 0}</span>
                      </td>
                      <td className="pr-4 min-w-[160px]">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-1.5 rounded-full bg-[#F0F2F5] overflow-hidden">
                            <div className={`h-full rounded-full ${healthColor} transition-all duration-500`} style={{ width: `${health}%` }} />
                          </div>
                          <span className="font-mono text-[11px] text-[#425466] w-8 text-right">{health}%</span>
                        </div>
                      </td>
                      <td>
                        <div className="flex items-center gap-1">
                          <Link href={`/obligation-graph`}>
                            <Button size="sm" variant="ghost" className="h-7 w-7 p-0 text-[#425466] hover:text-[#635BFF]">
                              <Eye className="h-3.5 w-3.5" />
                            </Button>
                          </Link>
                          <Link href={`/compliance-feed`}>
                            <Button size="sm" variant="ghost" className="h-7 w-7 p-0 text-[#425466] hover:text-[#635BFF]">
                              <Zap className="h-3.5 w-3.5" />
                            </Button>
                          </Link>
                          <Link href={`/gst-filing`}>
                            <Button size="sm" variant="ghost" className="h-7 w-7 p-0 text-[#425466] hover:text-[#635BFF]">
                              <ClipboardCheck className="h-3.5 w-3.5" />
                            </Button>
                          </Link>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </Card>

      {/* ─── ROW 5: Quick Stats ─── */}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-3 animate-fade-in-up stagger-4">
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5">
          <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">GST Readiness Avg</div>
          <div className="mt-2 text-2xl font-bold text-[#0A2540]">
            {businesses
              ? `${Math.round(
                  (businesses.filter((b) => b.gst_registered).reduce((a, b) => a + (b.health_score ?? 0), 0) /
                    Math.max(businesses.filter((b) => b.gst_registered).length, 1))
                )}%`
              : "—"}
          </div>
          <div className="mt-1 text-[12px] text-[#425466]">
            {businesses?.filter((b) => b.gst_registered).length ?? 0} GST-registered businesses
          </div>
        </Card>
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5">
          <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">PF Due Dates (Month)</div>
          <div className="mt-2 text-2xl font-bold text-[#0A2540]">
            {businesses?.filter((b) => b.pf_registered).length ?? 0}
          </div>
          <div className="mt-1 text-[12px] text-[#425466]">
            businesses with PF obligations this month
          </div>
        </Card>
        <Card className="bg-white border border-black/[0.06] rounded-2xl p-5">
          <div className="text-[12px] font-semibold text-[#425466] uppercase tracking-wider">CAAL Entries</div>
          <div className="mt-2 text-2xl font-bold text-[#0A2540]">{stats?.caal_entries ?? entries.length}</div>
          <div className="mt-1 text-[12px] text-[#425466]">total audit ledger entries</div>
        </Card>
      </div>
    </div>
  );
}
