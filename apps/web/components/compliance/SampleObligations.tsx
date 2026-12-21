"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";

const statusColors = {
  Overdue: "bg-rose-50 text-rose-700",
  Pending: "bg-amber-50 text-amber-800",
  Compliant: "bg-emerald-50 text-emerald-700",
};

// Display fields only, adapted from the fictional businesses in data/seed.
export const sampleObligations = [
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

const businesses = Array.from(new Set(sampleObligations.map((item) => item.business)));
const domains = Array.from(new Set(sampleObligations.map((item) => item.domain))).sort();

export function SampleObligations() {
  const [business, setBusiness] = useState("");
  const [domain, setDomain] = useState("");
  const [status, setStatus] = useState("All");
  const matches = sampleObligations.filter((item) =>
    (!business || item.business === business) && (!domain || item.domain === domain)
  );
  const visible = matches.filter((item) => status === "All" || item.status === status);

  return (
    <section id="obligations" aria-label="Sample obligations" className="scroll-mt-32 overflow-hidden rounded-2xl border border-black/5 bg-white shadow-sm">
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
  );
}
