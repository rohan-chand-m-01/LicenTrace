"use client";

import { useMemo, useState } from "react";
import { useApiAuth } from "@/lib/use-api-auth";
import { createApiClient } from "@/lib/api-client";
import { useToast } from "@/hooks/use-toast";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Play, Gauge, CheckCircle2, XCircle, Clock, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";

type BenchmarkResult = {
  total_cases: number;
  passed: number;
  failed: number;
  pass_rate: number;
  throughput_checks_per_sec: number;
  elapsed_ms: number;
  domains: Record<string, { total: number; passed: number; failed: number }>;
  disclaimer?: string;
};

const DOMAIN_COLORS: Record<string, string> = {
  gst: "bg-blue-500/10 text-blue-700 border-blue-500/20",
  income_tax_tds: "bg-red-500/10 text-red-700 border-red-500/20",
  payroll_pf: "bg-emerald-500/10 text-emerald-700 border-emerald-500/20",
  payroll_esic: "bg-teal-500/10 text-teal-700 border-teal-500/20",
  professional_tax: "bg-purple-500/10 text-purple-700 border-purple-500/20",
};

export default function BenchPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const { toast } = useToast();
  const [running, setRunning] = useState(false);
  const [results, setResults] = useState<BenchmarkResult | null>(null);

  const runBenchmark = async () => {
    if (running) return;
    setRunning(true);
    try {
      const result = await api.post<BenchmarkResult>("/v1/benchmarks/run", { benchmark_id: "india_compliance_bench" });
      setResults(result);
      toast({ title: "Benchmark complete", description: `${result.passed} of ${result.total_cases} cases passed.` });
    } catch {
      toast({ title: "Benchmark failed", description: "The benchmark could not complete. Check Rule Pack availability and retry.", variant: "destructive" });
    } finally {
      setRunning(false);
    }
  };

  const passRate = results ? `${(results.pass_rate * 100).toFixed(1)}%` : "—";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0A2540]">India Compliance Benchmark</h1>
          <p className="mt-1 text-xs text-[#425466]">Runs the checked-in benchmark cases against currently active deterministic Rule Packs.</p>
        </div>
        <Button onClick={runBenchmark} disabled={running} className="bg-[#635BFF] hover:bg-[#5548e8]">
          <Play className={cn("mr-1.5 h-4 w-4", running && "animate-pulse")} />
          {running ? "Running…" : "Run benchmark"}
        </Button>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Card className="rounded-xl border border-black/[0.06] p-4"><div className="flex items-center gap-2 text-[10px] uppercase text-[#425466]"><Gauge className="h-4 w-4" />Total cases</div><div className="mt-2 text-2xl font-bold font-mono">{results?.total_cases ?? "—"}</div></Card>
        <Card className="rounded-xl border border-black/[0.06] p-4"><div className="flex items-center gap-2 text-[10px] uppercase text-[#425466]"><CheckCircle2 className="h-4 w-4 text-emerald-600" />Passed</div><div className="mt-2 text-2xl font-bold font-mono text-emerald-700">{results?.passed ?? "—"}</div></Card>
        <Card className="rounded-xl border border-black/[0.06] p-4"><div className="flex items-center gap-2 text-[10px] uppercase text-[#425466]"><XCircle className="h-4 w-4 text-red-600" />Pass rate</div><div className="mt-2 text-2xl font-bold font-mono text-[#635BFF]">{passRate}</div></Card>
        <Card className="rounded-xl border border-black/[0.06] p-4"><div className="flex items-center gap-2 text-[10px] uppercase text-[#425466]"><Clock className="h-4 w-4 text-amber-600" />Elapsed</div><div className="mt-2 text-2xl font-bold font-mono text-amber-700">{results ? `${results.elapsed_ms} ms` : "—"}</div></Card>
      </div>

      <Card className="rounded-xl border border-black/[0.06] p-4">
        <div className="flex items-center gap-2 text-sm font-semibold"><TrendingUp className="h-4 w-4 text-[#635BFF]" />Per-domain results</div>
        {results ? (
          <div className="mt-3 space-y-2">
            {Object.entries(results.domains).map(([domain, counts]) => {
              const rate = counts.total ? counts.passed / counts.total : 0;
              return <div key={domain} className="flex items-center gap-3 text-xs">
                <span className={cn("w-36 rounded-full border px-2.5 py-1 font-medium", DOMAIN_COLORS[domain] ?? "border-black/[0.08] bg-[#F6F9FC] text-[#425466]")}>{domain.replace(/_/g, " ")}</span>
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#F6F9FC]"><div className="h-full rounded-full bg-emerald-500" style={{ width: `${rate * 100}%` }} /></div>
                <span className="w-24 text-right font-mono text-[#425466]">{counts.passed}/{counts.total} · {Math.round(rate * 100)}%</span>
              </div>;
            })}
          </div>
        ) : <div className="mt-3 py-8 text-center text-sm text-[#425466]">Run the benchmark to see measured results.</div>}
        {results && <div className="mt-4 flex items-center justify-between border-t border-black/[0.06] pt-3 text-xs text-[#425466]"><span>{results.failed} failed cases</span><span>{results.throughput_checks_per_sec.toLocaleString()} checks/sec</span></div>}
      </Card>
      <p className="text-[11px] italic text-[#425466]">Not tax advice. Verify with a Chartered Accountant.</p>
    </div>
  );
}
