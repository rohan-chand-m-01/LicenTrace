"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */

import { useApiAuth } from "@/lib/use-api-auth";
import { useEffect, useMemo, useState } from "react";
import { createApiClient } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";

type Business = { id: string; name: string };

const DOMAIN_COLORS: Record<string, { bg: string; border: string; text: string; dot: string }> = {
  PF: { bg: "from-emerald-500/10 to-emerald-500/[0.02]", border: "border-emerald-500/15", text: "text-emerald-600", dot: "bg-emerald-500" },
  ESI: { bg: "from-teal-500/10 to-teal-500/[0.02]", border: "border-teal-500/15", text: "text-teal-400", dot: "bg-teal-400" },
  PT: { bg: "from-purple-500/10 to-purple-500/[0.02]", border: "border-purple-500/15", text: "text-purple-600", dot: "bg-purple-400" },
  TDS: { bg: "from-red-500/10 to-red-500/[0.02]", border: "border-red-500/15", text: "text-red-600", dot: "bg-red-400" },
};

function countdown(dueDate: string | null | undefined): string {
  if (!dueDate) return "—";
  const diff = Math.ceil((new Date(dueDate).getTime() - Date.now()) / (1000 * 60 * 60 * 24));
  if (diff < 0) return `${Math.abs(diff)}d overdue`;
  if (diff === 0) return "Due today";
  return `${diff}d remaining`;
}

function countdownColor(dueDate: string | null | undefined): string {
  if (!dueDate) return "text-[#425466]";
  const diff = Math.ceil((new Date(dueDate).getTime() - Date.now()) / (1000 * 60 * 60 * 24));
  if (diff < 0) return "text-red-600";
  if (diff <= 3) return "text-amber-600";
  return "text-emerald-600";
}

export default function PayrollPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const { toast } = useToast();
  const [businesses, setBusinesses] = useState<Business[]>([]);
  const [selected, setSelected] = useState("");
  const [current, setCurrent] = useState<any>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [traceOpen, setTraceOpen] = useState(false);
  const [traceContent, setTraceContent] = useState<any>(null);
  const [computing, setComputing] = useState(false);

  useEffect(() => {
    api.get<Business[]>("/admin/users").then((rows) => {
      setBusinesses(rows);
      if (rows[0]) setSelected(rows[0].id);
    }).catch(() => toast({ title: "Businesses could not be loaded", variant: "destructive" }));
  }, [api, toast]);

  useEffect(() => {
    if (!selected) return;
    Promise.all([
      api.get(`/payroll/${selected}/current-month`),
      api.get<any[]>(`/payroll/${selected}/history`),
    ]).then(([currentMonth, rows]) => { setCurrent(currentMonth); setHistory(rows ?? []); })
      .catch(() => toast({ title: "Payroll data could not be loaded", variant: "destructive" }));
  }, [api, selected, toast]);

  const compute = async () => {
    if (!selected) return;
    setComputing(true);
    try {
      const res = await api.post(`/payroll/${selected}/compute`);
      setCurrent(res);
      const h = await api.get<any[]>(`/payroll/${selected}/history`);
      setHistory(h ?? []);
      toast({ title: "Payroll computed", description: "Obligations recalculated using the configured rules." });
    } catch {
      // The API client shows the request error.
    } finally {
      setComputing(false);
    }
  };

  const markPaid = async (domain: string) => {
    if (!selected || !current) return;
    try {
      await api.post(`/payroll/${selected}/${domain.toLowerCase()}/status`, { status: "paid" });
      setCurrent(await api.get(`/payroll/${selected}/current-month`));
      toast({ title: `${domain} payment recorded`, description: "The current period status has been updated." });
    } catch {
      // The API client shows the request error.
    }
  };

  const showTrace = (domain: string) => {
    setTraceContent({ domain, period: current?.period, amount: current?.[`${domain.toLowerCase()}_amount`], due_date: current?.[`${domain.toLowerCase()}_due_date`], status: current?.[`${domain.toLowerCase()}_status`] });
    setTraceOpen(true);
  };

  const obligations = [
    { name: "PF", amount: current?.pf_amount, due: current?.pf_due_date, status: current?.pf_status },
    { name: "ESI", amount: current?.esi_amount, due: current?.esi_due_date, status: current?.esi_status },
    { name: "PT", amount: current?.pt_amount, due: current?.pt_due_date, status: current?.pt_status },
    { name: "TDS", amount: current?.tds_amount, due: current?.tds_due_date, status: current?.tds_status },
  ];

  return (
    <div className="space-y-5 animate-fade-in-up">
      {/* ─── Selectors ─── */}
      <Card className="bg-white border border-black/[0.06] rounded-2xl p-4 flex items-center gap-4">
        <div>
          <label className="text-[10px] font-mono text-[#425466] tracking-widest uppercase">Business</label>
          <select
            className="mt-1 block bg-[#F6F9FC] border border-black/[0.06] rounded-lg px-3 py-2 text-sm font-mono"
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
          >
            {businesses.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
        <Button
          className="ml-auto bg-blue-500 hover:bg-blue-600 shadow-[0_0_12px_rgba(59,130,246,0.2)]"
          onClick={compute}
          disabled={computing}
        >
          {computing ? "Computing…" : "⚡ Compute Payroll"}
        </Button>
      </Card>

      {/* ─── Obligation Cards ─── */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        {obligations.map(({ name, amount, due, status }) => {
          const colors = DOMAIN_COLORS[name] ?? DOMAIN_COLORS.PF;
          const isPaid = status === "paid";
          return (
            <Card key={name} className={`border bg-gradient-to-br ${colors.bg} ${colors.border} p-5 relative overflow-hidden`}>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className={`h-2 w-2 rounded-full ${colors.dot}`} />
                  <span className="text-sm font-semibold">{name}</span>
                </div>
                <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full ${
                  isPaid ? "bg-emerald-500/15 text-emerald-600" :
                  status === "overdue" ? "bg-red-500/15 text-red-600" :
                  "bg-white/[0.06] text-[#425466]"
                }`}>
                  {status ?? "pending"}
                </span>
              </div>
              <div className={`mt-3 text-2xl font-mono font-semibold ${colors.text}`}>
                ₹{amount ?? "—"}
              </div>
              <div className="mt-2 text-[11px] font-mono text-[#425466]">
                due: {due ?? "—"}
              </div>
              <div className={`mt-1 text-[11px] font-mono font-semibold ${countdownColor(due)}`}>
                {countdown(due)}
              </div>
              <div className="mt-4 flex items-center gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-[11px] text-[#425466] hover:text-[#425466] h-7 px-2"
                  onClick={() => showTrace(name)}
                >
                  Trace
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-[11px] text-emerald-600/60 hover:text-emerald-600 h-7 px-2"
                  onClick={() => markPaid(name)}
                  disabled={!current || isPaid}
                >
                  Mark Paid
                </Button>
              </div>
            </Card>
          );
        })}
      </div>

      {/* ─── History ─── */}
      <Card className="bg-white border border-black/[0.06] rounded-2xl p-5">
        <div className="text-[10px] font-mono text-[#425466] tracking-widest uppercase">6-Month History</div>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-[10px] font-mono text-[#425466] tracking-wider uppercase">
              <tr>
                <th className="py-2 pr-4">Period</th>
                <th className="pr-4"><span className="text-emerald-600">PF</span></th>
                <th className="pr-4"><span className="text-teal-400">ESI</span></th>
                <th className="pr-4"><span className="text-purple-600">PT</span></th>
                <th><span className="text-red-600">TDS</span></th>
              </tr>
            </thead>
            <tbody>
              {history.map((r, idx) => (
                <tr key={idx} className="border-t border-black/[0.04]">
                  <td className="py-2 pr-4 font-mono text-[#425466]">{r.period}</td>
                  <td className="pr-4 font-mono">{r.pf_amount ?? "—"}</td>
                  <td className="pr-4 font-mono">{r.esi_amount ?? "—"}</td>
                  <td className="pr-4 font-mono">{r.pt_amount ?? "—"}</td>
                  <td className="font-mono">{r.tds_amount ?? "—"}</td>
                </tr>
              ))}
              {history.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-6 text-center text-[#425466] text-sm">No history data. Click &quot;Compute Payroll&quot; to generate.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {/* ─── Trace Modal ─── */}
      <Dialog open={traceOpen} onOpenChange={setTraceOpen}>
        <DialogContent className="bg-[#0d1117] text-[#0A2540] border-black/[0.06] shadow-2xl max-w-lg">
          <DialogHeader>
            <DialogTitle>Computation Trace — {traceContent?.domain}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 mt-2">
            <pre className="max-h-72 overflow-auto rounded-lg border border-black/[0.06] bg-[#F6F9FC]/50 p-3 text-xs">{JSON.stringify(traceContent, null, 2)}</pre>
          </div>
          <div className="mt-2 text-[10px] font-mono text-[#425466]">
            Computed by Rail B (deterministic rule engine) — no LLM involved
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
