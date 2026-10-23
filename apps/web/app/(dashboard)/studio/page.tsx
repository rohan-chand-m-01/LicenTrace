"use client";

import { useMemo, useState } from "react";
import { useApiAuth } from "@/lib/use-api-auth";
import { createApiClient } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { CheckCircle2, Clipboard, FileCode2, Loader2, PenTool, ShieldCheck, XCircle } from "lucide-react";

type IngestResult = {
  status: string;
  pack_slug: string;
  new_version: string;
  content_id: string;
  repair_iterations: number;
  remaining_errors: string[];
  needs_hitl: boolean;
  disclaimer: string;
  trace_steps: number;
};

export default function StudioPage() {
  const { getToken } = useApiAuth();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const [slug, setSlug] = useState("");
  const [domain, setDomain] = useState("gst");
  const [notification, setNotification] = useState("");
  const [version, setVersion] = useState("1.0.0");
  const [sourceText, setSourceText] = useState("");
  const [clause, setClause] = useState("");
  const [draft, setDraft] = useState<IngestResult | null>(null);
  const [validation, setValidation] = useState<unknown>(null);
  const [busy, setBusy] = useState<"draft" | "validate" | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  const draftRule = async () => {
    if (!slug.trim() || !clause.trim()) {
      setError("Enter a rule-pack slug and at least one source clause.");
      return;
    }
    setError(""); setDraft(null); setValidation(null); setBusy("draft");
    try {
      const result = await api.post<IngestResult>("/v1/rules/ingest", {
        slug: slug.trim(), domain, notification_number: notification.trim(),
        clauses: [clause.trim()], source_text: sourceText.trim(), new_version: version.trim(), jurisdiction: "IN",
      });
      setDraft(result);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Rule synthesis request failed.");
    } finally { setBusy(null); }
  };

  const validatePack = async () => {
    if (!slug.trim()) { setError("Enter the slug of an active rule pack to validate."); return; }
    setError(""); setValidation(null); setBusy("validate");
    try { setValidation(await api.post(`/v1/rules/${encodeURIComponent(slug.trim())}/validate`)); }
    catch (e) { setError(e instanceof Error ? e.message : "Rule-pack validation failed."); }
    finally { setBusy(null); }
  };

  const copyResult = async () => {
    if (!draft) return;
    await navigator.clipboard.writeText(JSON.stringify(draft, null, 2));
    setCopied(true); window.setTimeout(() => setCopied(false), 1600);
  };

  return <div className="space-y-4">
    <header>
      <h1 className="text-xl font-bold tracking-tight text-[#0A2540]">Contributor Studio</h1>
      <p className="mt-1 text-sm text-[#425466]">Create a rule draft from source text and validate an active pack with the deterministic validator.</p>
    </header>
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="space-y-4">
        <Card className="rounded-xl border border-black/[0.06] p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><PenTool className="h-4 w-4 text-[#635BFF]" /> Source and draft details</h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="text-xs text-[#425466]">Rule pack slug<input className="mt-1 w-full rounded-lg border bg-[#F6F9FC] px-3 py-2 font-mono text-sm" value={slug} onChange={e => setSlug(e.target.value)} placeholder="gst-notification-2026" /></label>
            <label className="text-xs text-[#425466]">Domain<select className="mt-1 w-full rounded-lg border bg-[#F6F9FC] px-3 py-2 text-sm" value={domain} onChange={e => setDomain(e.target.value)}>{["gst", "pf", "esi", "pt", "tds", "labour", "fssai", "dpdp", "other"].map(d => <option key={d} value={d}>{d.toUpperCase()}</option>)}</select></label>
            <label className="text-xs text-[#425466]">Version<input className="mt-1 w-full rounded-lg border bg-[#F6F9FC] px-3 py-2 font-mono text-sm" value={version} onChange={e => setVersion(e.target.value)} /></label>
            <label className="text-xs text-[#425466]">Notification reference<input className="mt-1 w-full rounded-lg border bg-[#F6F9FC] px-3 py-2 text-sm" value={notification} onChange={e => setNotification(e.target.value)} placeholder="Optional source reference" /></label>
          </div>
          <label className="mt-3 block text-xs text-[#425466]">Regulatory clause<textarea className="mt-1 w-full rounded-lg border bg-[#F6F9FC] p-3 font-mono text-xs" rows={5} value={clause} onChange={e => setClause(e.target.value)} placeholder="Paste the exact clause to be synthesized. Include its source citation." /></label>
          <label className="mt-3 block text-xs text-[#425466]">Additional source text<textarea className="mt-1 w-full rounded-lg border bg-[#F6F9FC] p-3 font-mono text-xs" rows={3} value={sourceText} onChange={e => setSourceText(e.target.value)} placeholder="Optional surrounding text or source context" /></label>
          <Button onClick={draftRule} disabled={busy !== null} className="mt-3 bg-[#635BFF] hover:bg-[#5548e8]" size="sm">
            {busy === "draft" ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <PenTool className="mr-1.5 h-4 w-4" />}{busy === "draft" ? "Generating draft…" : "Generate rule draft"}
          </Button>
        </Card>
        <Card className="rounded-xl border border-black/[0.06] p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><ShieldCheck className="h-4 w-4 text-[#635BFF]" /> Active pack validation</h2>
          <p className="mt-1 text-xs text-[#425466]">Runs the backend rule-pack validator against the active version for the slug above.</p>
          <Button onClick={validatePack} disabled={busy !== null} variant="outline" size="sm" className="mt-3">{busy === "validate" ? "Validating…" : "Validate active pack"}</Button>
          {validation !== null && validation !== undefined ? <pre className="mt-3 max-h-64 overflow-auto rounded-lg bg-[#0d1117] p-3 text-[11px] text-slate-200">{JSON.stringify(validation, null, 2)}</pre> : null}
        </Card>
      </div>
      <div className="space-y-4">
        <Card className="rounded-xl border border-black/[0.06] p-4">
          <div className="flex items-center justify-between"><h2 className="flex items-center gap-2 text-sm font-semibold"><FileCode2 className="h-4 w-4 text-[#635BFF]" /> Synthesis response</h2>{draft && <Button size="sm" variant="ghost" onClick={copyResult}><Clipboard className="mr-1 h-3.5 w-3.5" />{copied ? "Copied" : "Copy JSON"}</Button>}</div>
          {draft ? <div className="mt-3 space-y-2 text-xs">
            <div className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-emerald-600" /> Draft generated by the configured synthesis provider.</div>
            <dl className="grid grid-cols-2 gap-2 rounded-lg bg-[#F6F9FC] p-3"><dt>Pack</dt><dd className="font-mono">{draft.pack_slug}</dd><dt>Version</dt><dd className="font-mono">{draft.new_version}</dd><dt>Content ID</dt><dd className="break-all font-mono">{draft.content_id}</dd><dt>Repair passes</dt><dd>{draft.repair_iterations}</dd><dt>Trace steps</dt><dd>{draft.trace_steps}</dd><dt>Human review</dt><dd>{draft.needs_hitl ? "Required" : "Not flagged"}</dd></dl>
            {!!draft.remaining_errors?.length && <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-900"><div className="flex items-center gap-2 font-semibold"><XCircle className="h-4 w-4" />Validator issues</div><ul className="mt-1 list-inside list-disc">{draft.remaining_errors.map((issue, i) => <li key={i}>{issue}</li>)}</ul></div>}
            <p className="text-[#425466]">{draft.disclaimer}</p>
            <p className="text-[#425466]">This endpoint returns a draft synthesis report; it does not publish or submit the rule pack.</p>
          </div> : <div className="mt-3 rounded-lg bg-[#F6F9FC] p-6 text-center text-xs text-[#425466]">Provide source material to generate a draft. No legal values are prefilled.</div>}
        </Card>
        {error && <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-700">{error}</div>}
        <p className="text-[11px] italic text-[#425466]">Not tax advice. Verify with a Chartered Accountant.</p>
      </div>
    </div>
  </div>;
}
