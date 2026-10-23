"use client";

import { useApiAuth } from "@/lib/use-api-auth";
import { createApiClient } from "@/lib/api-client";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import { CitationChip, type CitationData } from "@/components/compliance/CitationChip";
import { CheckCircle2, Code2, Copy, FileText, Lock, UploadCloud, XCircle, AlertTriangle } from "lucide-react";

type RuleSummary = { rule_id: string; version: string; domain: string; title: string; status: string; pack_slug: string };
type CheckResult = {
  outcome: string;
  rule_id: string;
  applied_rule_version: string;
  matched_condition?: string;
  calculation?: Record<string, unknown>;
  trace?: Array<Record<string, unknown>>;
  citations?: CitationData[];
  missing_evidence?: string[];
  warnings?: string[];
  confidence?: number;
  disclaimer?: string;
};

const API_ROOT = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8001";

export default function CheckPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const { toast } = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const [rules, setRules] = useState<RuleSummary[]>([]);
  const [ruleId, setRuleId] = useState("");
  const [inputsJson, setInputsJson] = useState("{}");
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [compareVersion, setCompareVersion] = useState("");
  const [result, setResult] = useState<CheckResult | null>(null);
  const [loadingRules, setLoadingRules] = useState(true);
  const [checking, setChecking] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState<Record<string, unknown> | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api.get<{ rules: RuleSummary[] }>("/v1/rules")
      .then((response) => {
        const rows = response.rules ?? [];
        setRules(rows);
        if (rows[0]) setRuleId(rows[0].rule_id);
      })
      .catch(() => toast({ title: "Rules could not be loaded", description: "Check the Rule Pack registry and API connection.", variant: "destructive" }))
      .finally(() => setLoadingRules(false));
  }, [api, toast]);

  const runCheck = async () => {
    if (!ruleId || checking) return;
    let inputs: Record<string, unknown>;
    try {
      inputs = JSON.parse(inputsJson);
      if (!inputs || Array.isArray(inputs) || typeof inputs !== "object") throw new Error("Inputs must be a JSON object");
    } catch (error) {
      toast({ title: "Invalid inputs", description: error instanceof Error ? error.message : "Enter a valid JSON object.", variant: "destructive" });
      return;
    }
    setChecking(true);
    setResult(null);
    try {
      const response = await api.post<CheckResult>("/v1/compliance/check", {
        rule_id: ruleId,
        inputs,
        as_of: asOf || undefined,
        compare_to_version: compareVersion || undefined,
      });
      setResult(response);
      toast({ title: "Compliance check complete", description: `Rule ${response.rule_id} evaluated by the deterministic engine.` });
    } catch {
      // The API client surfaces the error details in its toast.
    } finally {
      setChecking(false);
    }
  };

  const uploadDocument = async (file?: File) => {
    if (!file || uploading) return;
    setUploading(true);
    setUploadResult(null);
    try {
      const token = await getToken();
      const body = new FormData();
      body.append("file", file);
      const response = await fetch(`${API_ROOT}/v1/documents`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        body,
        cache: "no-store",
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload?.detail ?? "Document processing failed");
      setUploadResult(payload);
      toast({ title: "Document processed locally", description: `${payload.record_count ?? 0} records extracted.` });
    } catch (error) {
      toast({ title: "Document processing failed", description: error instanceof Error ? error.message : "Check the local API and file format.", variant: "destructive" });
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const copySnippet = async () => {
    const snippet = `curl -X POST ${API_ROOT}/v1/compliance/check -H "Content-Type: application/json" -d '${JSON.stringify({ rule_id: ruleId, inputs: JSON.parse(inputsJson || "{}"), as_of: asOf })}'`;
    try {
      await navigator.clipboard.writeText(snippet);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
      toast({ title: "Request copied" });
    } catch {
      toast({ title: "Copy failed", description: "Clipboard access is unavailable in this browser.", variant: "destructive" });
    }
  };

  const outcome = result?.outcome?.toLowerCase() ?? "";
  const OutcomeIcon = outcome === "true" || outcome === "eligible" ? CheckCircle2 : outcome === "false" || outcome === "blocked" ? XCircle : AlertTriangle;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div><h1 className="text-xl font-bold tracking-tight text-[#0A2540]">Compliance Check</h1><p className="mt-1 text-xs text-[#425466]">Evaluate active rules with the deterministic engine.</p></div>
      </div>

      <div className="flex items-center gap-2 rounded-lg border border-emerald-500/15 bg-emerald-500/5 px-4 py-2 text-xs font-medium text-emerald-800">
        <Lock className="h-4 w-4" /> Rule evaluation runs locally; this check does not call an LLM.
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
          <h2 className="text-sm font-semibold">Rule inputs</h2>
          <label className="mt-3 block text-xs font-medium text-[#425466]">Active rule</label>
          <select className="mt-1 w-full rounded-lg border border-black/[0.08] bg-white px-3 py-2 text-sm" value={ruleId} onChange={(event) => setRuleId(event.target.value)} disabled={loadingRules || rules.length === 0}>
            {rules.map((rule) => <option key={rule.rule_id} value={rule.rule_id}>{rule.title} · {rule.rule_id}</option>)}
          </select>
          {!loadingRules && rules.length === 0 && <p className="mt-2 text-xs text-amber-700">No active rules are available. Publish or activate a Rule Pack first.</p>}
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="text-xs font-medium text-[#425466]">As of date<input type="date" className="mt-1 block w-full rounded-lg border border-black/[0.08] bg-white px-3 py-2 text-sm" value={asOf} onChange={(event) => setAsOf(event.target.value)} /></label>
            <label className="text-xs font-medium text-[#425466]">Compare to version (optional)<input className="mt-1 block w-full rounded-lg border border-black/[0.08] bg-white px-3 py-2 text-sm" value={compareVersion} onChange={(event) => setCompareVersion(event.target.value)} placeholder="e.g. 1.0.0" /></label>
          </div>
          <label className="mt-3 block text-xs font-medium text-[#425466]">Inputs (JSON)<textarea className="mt-1 min-h-36 w-full rounded-lg border border-black/[0.08] bg-[#F6F9FC] p-3 font-mono text-xs" value={inputsJson} onChange={(event) => setInputsJson(event.target.value)} spellCheck={false} /></label>
          <Button className="mt-3 bg-[#635BFF] hover:bg-[#5548e8]" onClick={runCheck} disabled={checking || loadingRules || !ruleId}><CheckCircle2 className="mr-1.5 h-4 w-4" />{checking ? "Evaluating…" : "Run compliance check"}</Button>
        </Card>

        <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
          <div className="flex items-center gap-2 text-sm font-semibold"><UploadCloud className="h-4 w-4 text-[#635BFF]" />Process a local document</div>
          <p className="mt-1 text-xs text-[#425466]">Extract and validate GST invoice JSON or payroll CSV files locally.</p>
          <input ref={fileInput} className="mt-3 block w-full text-xs" type="file" accept=".json,.csv,application/json,text/csv" onChange={(event) => void uploadDocument(event.target.files?.[0])} />
          {uploading && <div className="mt-3 text-xs text-[#425466]">Processing document…</div>}
          {uploadResult && <div className="mt-3 max-h-72 space-y-2 overflow-auto rounded-lg bg-[#F6F9FC] p-3 text-xs">
            <div className="font-medium">{String(uploadResult.record_count ?? 0)} extracted record(s) · {uploadResult.is_valid ? "Validation passed" : "Needs review"}</div>
            {Array.isArray(uploadResult.records) && uploadResult.records.length > 0 && <pre className="overflow-auto whitespace-pre-wrap text-[11px]">{JSON.stringify(uploadResult.records, null, 2)}</pre>}
            {Array.isArray(uploadResult.validation_errors) && uploadResult.validation_errors.length > 0 && <ul className="list-disc space-y-1 pl-4 text-red-700">{uploadResult.validation_errors.map((message, index) => <li key={index}>{String(message)}</li>)}</ul>}
            {Array.isArray(uploadResult.validation_warnings) && uploadResult.validation_warnings.length > 0 && <ul className="list-disc space-y-1 pl-4 text-amber-700">{uploadResult.validation_warnings.map((message, index) => <li key={index}>{String(message)}</li>)}</ul>}
            {(!Array.isArray(uploadResult.records) || uploadResult.records.length === 0) && uploadResult.is_valid === false && <p className="text-[#425466]">No structured records were extracted.</p>}
          </div>}
          <div className="mt-4 border-t border-black/[0.06] pt-3">
            <Button size="sm" variant="outline" onClick={copySnippet} disabled={!ruleId}><Code2 className="mr-1.5 h-3.5 w-3.5" />{copied ? "Copied" : "Copy API request"}<Copy className="ml-1.5 h-3 w-3" /></Button>
          </div>
        </Card>
      </div>

      {result && <Card className="rounded-xl border border-black/[0.06] bg-white p-4">
        <div className="flex items-center gap-3"><OutcomeIcon className="h-6 w-6 text-[#635BFF]" /><div><h2 className="text-base font-semibold">Result: {result.outcome}</h2><p className="text-xs text-[#425466]">{result.rule_id} · version {result.applied_rule_version} · confidence {result.confidence ?? "—"}</p></div></div>
        {result.matched_condition && <p className="mt-3 text-sm"><span className="font-medium">Matched condition:</span> {result.matched_condition}</p>}
        {result.calculation && <><h3 className="mt-4 text-xs font-semibold uppercase text-[#425466]">Calculation</h3><pre className="mt-1 max-h-52 overflow-auto rounded-lg bg-[#F6F9FC] p-3 text-[11px]">{JSON.stringify(result.calculation, null, 2)}</pre></>}
        {!!result.missing_evidence?.length && <div className="mt-3 text-sm text-amber-700">Missing evidence: {result.missing_evidence.join(", ")}</div>}
        {!!result.warnings?.length && <ul className="mt-3 list-disc pl-5 text-xs text-amber-700">{result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
        {!!result.trace?.length && <><h3 className="mt-4 text-xs font-semibold uppercase text-[#425466]">Evaluation trace</h3><div className="mt-1 space-y-1">{result.trace.map((step, index) => <pre key={index} className="overflow-auto rounded bg-[#F6F9FC] px-3 py-2 text-[10px]">{JSON.stringify(step)}</pre>)}</div></>}
        {!!result.citations?.length && <><h3 className="mt-4 text-xs font-semibold uppercase text-[#425466]">Citations</h3><div className="mt-2 flex flex-wrap gap-2">{result.citations.map((citation, index) => <CitationChip key={index} citation={citation} />)}</div></>}
        <p className="mt-4 text-[11px] italic text-[#425466]">{result.disclaimer ?? "Not tax advice. Verify with a Chartered Accountant."}</p>
      </Card>}
      <div className="flex items-center gap-2 text-[11px] text-[#425466]"><FileText className="h-3.5 w-3.5" />Official values and outcomes come from active Rule Packs with citations.</div>
    </div>
  );
}
