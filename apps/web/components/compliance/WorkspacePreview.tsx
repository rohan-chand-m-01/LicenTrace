"use client";

import Link from "next/link";
import { useState } from "react";
import { Laptop, Loader2 } from "lucide-react";
import { BrandLogo } from "@/components/BrandLogo";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const statusColors = {
  Overdue: "bg-rose-50 text-rose-700",
  Pending: "bg-amber-50 text-amber-800",
  Compliant: "bg-emerald-50 text-emerald-700",
};

// Display fields only, adapted from the fictional businesses in data/seed.
const obligations = [
  { business: "TechNova Solutions", domain: "ESI", title: "Deposit ESI", status: "Overdue" },
  { business: "TechNova Solutions", domain: "GST", title: "File GST return", status: "Pending" },
  { business: "TechNova Solutions", domain: "PF", title: "Submit PF ECR", status: "Pending" },
  { business: "TechNova Solutions", domain: "TDS", title: "Deposit payroll TDS", status: "Compliant" },
  { business: "Spice Garden Foods", domain: "GST", title: "File GST return", status: "Pending" },
  { business: "Spice Garden Foods", domain: "FSSAI", title: "File FSSAI annual return", status: "Pending" },
  { business: "Spice Garden Foods", domain: "PF", title: "Submit PF ECR", status: "Compliant" },
  { business: "Quick Bites Cafe", domain: "FSSAI", title: "Track FSSAI renewal", status: "Pending" },
  { business: "Quick Bites Cafe", domain: "TDS", title: "Deposit contractor TDS", status: "Pending" },
  { business: "Quick Bites Cafe", domain: "PT", title: "Remit professional tax", status: "Compliant" },
] as const;

const businesses = Array.from(new Set(obligations.map((item) => item.business)));
const domains = Array.from(new Set(obligations.map((item) => item.domain))).sort();

type PreviewProps = {
  onConnect: () => void;
  connecting: boolean;
  error: string | null;
};

export function WorkspacePreview({ onConnect, connecting, error }: PreviewProps) {
  const [business, setBusiness] = useState("");
  const [domain, setDomain] = useState("");
  const [status, setStatus] = useState("All");
  const matches = obligations.filter((item) =>
    (!business || item.business === business) && (!domain || item.domain === domain)
  );
  const visible = matches.filter((item) => status === "All" || item.status === status);

  return (
    <div className="min-h-screen bg-[#F6F9FC] text-[#0A2540]">
      <header className="border-b border-black/5 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3 sm:px-8">
          <Link href="/" aria-label="LicenTrace home"><BrandLogo className="w-36" priority /></Link>
          <span className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700">Sample data</span>
        </div>
      </header>
      <main className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-8 sm:py-9">
        <section className="rounded-2xl bg-[#0A2540] p-5 text-white sm:p-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h1 className="text-2xl font-semibold tracking-tight">Compliance workspace</h1>
              <p className="mt-2 max-w-lg text-sm leading-6 text-slate-200">
                Explore fictional businesses in this read-only preview. To open your own workspace,
                start the LicenTrace API on this computer at <code>localhost:8001</code>.
              </p>
            </div>
            <Button onClick={onConnect} disabled={connecting} className="bg-white text-[#0A2540] hover:bg-indigo-50">
              {connecting ? <Loader2 className="animate-spin" /> : <Laptop />}
              {connecting ? "Connecting…" : "Connect local API"}
            </Button>
          </div>
          {error && <p role="alert" className="mt-3 break-words text-sm text-amber-200">{error}</p>}
        </section>

        <section aria-label="Sample obligations" className="overflow-hidden rounded-2xl border border-black/5 bg-white shadow-sm">
          <div className="space-y-4 p-4 sm:p-5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
              <h2 className="mr-auto text-lg font-semibold">Obligations</h2>
              <select aria-label="Business" value={business} onChange={(event) => setBusiness(event.target.value)}
                className="rounded-lg border border-slate-200 bg-white p-2 text-sm">
                <option value="">All businesses</option>
                {businesses.map((name) => <option key={name}>{name}</option>)}
              </select>
              <select aria-label="Domain" value={domain} onChange={(event) => setDomain(event.target.value)}
                className="rounded-lg border border-slate-200 bg-white p-2 text-sm">
                <option value="">All domains</option>
                {domains.map((name) => <option key={name}>{name}</option>)}
              </select>
            </div>
            <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-2">
              {["All", ...Object.keys(statusColors)].map((label) => (
                <button key={label} type="button" aria-pressed={status === label} onClick={() => setStatus(label)}
                  className={cn("rounded-full px-3 py-2 text-sm font-medium", status === label
                    ? "bg-[#4B45C6] text-white" : "bg-[#F6F9FC] text-[#425466] hover:bg-indigo-50")}>
                  {label} <span className="ml-1 tabular-nums">{label === "All" ? matches.length : matches.filter((item) => item.status === label).length}</span>
                </button>
              ))}
            </div>
          </div>
          <ul className="divide-y divide-slate-100 border-t border-slate-100" aria-live="polite">
            {visible.map((item) => (
              <li key={item.business + item.domain} className="grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 px-4 py-3 text-sm sm:grid-cols-[5rem_1fr_1fr_auto] sm:px-5">
                <span className="text-xs font-semibold tracking-wide text-[#4B45C6]">{item.domain}</span>
                <span className="col-span-2 font-medium sm:col-span-1">{item.title}</span>
                <span className="col-span-2 text-[#425466] sm:col-span-1">{item.business}</span>
                <span className={cn("col-start-2 row-start-1 justify-self-end rounded-full px-2.5 py-1 text-xs font-medium sm:col-start-auto sm:row-start-auto", statusColors[item.status])}>
                  {item.status}
                </span>
              </li>
            ))}
            {!visible.length && (
              <li className="p-6 text-center text-sm text-[#425466]">
                No obligations match these filters.{" "}
                <button type="button" className="font-medium text-[#4B45C6] underline"
                  onClick={() => { setBusiness(""); setDomain(""); setStatus("All"); }}>
                  Clear filters
                </button>
              </li>
            )}
          </ul>
        </section>
        <footer className="text-center text-xs text-[#425466]">Not tax advice. Verify with a Chartered Accountant.</footer>
      </main>
    </div>
  );
}
