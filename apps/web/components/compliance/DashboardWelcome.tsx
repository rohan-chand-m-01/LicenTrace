import Link from "next/link";
import { ArrowUpRight } from "lucide-react";

export function DashboardWelcome({ sample = false }: { sample?: boolean }) {
  return (
    <section className="relative overflow-hidden rounded-2xl bg-gradient-to-r from-[#473BB6] to-[#5546C9] p-6 text-white shadow-sm sm:p-7">
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-10 bg-[repeating-linear-gradient(45deg,rgba(255,255,255,0.1)_0px,rgba(255,255,255,0.1)_1px,transparent_1px,transparent_30px)]" />
      <div className="relative flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold sm:text-2xl">Welcome to your compliance workspace</h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-indigo-50">
            {sample
              ? "Explore compliance obligations for fictional businesses in this read-only workspace."
              : "Monitor obligations, review regulatory updates, and manage filing readiness from one workspace."}
          </p>
        </div>
        <Link href={sample ? "#obligations" : "/obligation-graph"}
          className="inline-flex items-center gap-2 rounded-full border border-white/30 bg-white/10 px-4 py-2.5 text-sm font-semibold hover:bg-white/20">
          View obligations <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
        </Link>
      </div>
    </section>
  );
}
