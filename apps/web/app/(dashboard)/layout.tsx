"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  Bell,
  Calendar,
  FileText,
  GitBranch,
  Home,
  Lock,
  MessageCircle,
  Settings,
  Shield,
  Activity,
  ChevronRight,
  Search,
  Zap,
  Calculator,
  Building2,
} from "lucide-react";
import { useApiAuth } from "@/lib/use-api-auth";
import { cn } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { useWebSocket } from "@/hooks/useWebSocket";
import { useSSE } from "@/hooks/useSSE";
import { API_ROOT, createApiClient, WS_URL } from "@/lib/api-client";
import { LiveWorkspaceContext } from "@/lib/workspace-mode";
import { RetriggerBanner } from "@/components/compliance/RetriggerBanner";
import { CommandPalette } from "@/components/compliance/CommandPalette";
import { BrandLogo } from "@/components/BrandLogo";

type NavItem = {
  href: string;
  label: string;
  Icon: React.ComponentType<{ className?: string }>;
  badgeKey?: "alerts" | "hitl";
  section?: string;
};

const NAV: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", Icon: Home, section: "overview" },
  { href: "/compliance-feed", label: "Regulatory Change Center", Icon: Bell, badgeKey: "alerts", section: "overview" },
  { href: "/changes", label: "Changes", Icon: Zap, section: "overview" },
  { href: "/check", label: "Compliance Check", Icon: Calculator, section: "overview" },
  { href: "/obligation-graph", label: "Obligation Graph", Icon: GitBranch, section: "compliance" },
  { href: "/registry", label: "Rule Pack Registry", Icon: Shield, section: "compliance" },
  { href: "/studio", label: "Contributor Studio", Icon: FileText, section: "compliance" },
  { href: "/gst-filing", label: "GST Filing", Icon: FileText, section: "compliance" },
  { href: "/payroll", label: "Payroll", Icon: Calendar, section: "compliance" },
  { href: "/assistant", label: "AI Assistant", Icon: MessageCircle, section: "tools" },
  { href: "/hitl", label: "HITL Approvals", Icon: Shield, badgeKey: "hitl", section: "tools" },
  { href: "/audit-trail", label: "Audit Trail", Icon: Lock, section: "tools" },
  { href: "/bench", label: "Benchmarks", Icon: Activity, section: "tools" },
  { href: "/admin", label: "Settings & Admin", Icon: Settings, section: "settings" },
];

const SAMPLE_NAV: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", Icon: Home, section: "overview" },
  { href: "/dashboard#businesses", label: "Businesses", Icon: Building2, section: "overview" },
  { href: "/dashboard#obligations", label: "Obligations", Icon: FileText, section: "overview" },
];

const SECTIONS: Record<string, string> = {
  overview: "Overview",
  compliance: "Compliance",
  tools: "Tools",
  settings: "Settings",
};

function ConnectionStatusIndicator({ connected, live }: { connected: boolean; live: boolean }) {
  return (
    <div className="flex items-center gap-2 text-[13px]">
      <span
        className={cn(
          "h-2 w-2 rounded-full",
          connected
            ? "bg-emerald-500 animate-dot-pulse shadow-[0_0_6px_rgba(52,211,153,0.5)]"
            : "bg-[#425466]/30"
        )}
      />
      <span className={connected ? "text-emerald-600 font-medium" : "text-[#425466]"}>
        {live ? (connected ? "Live updates" : "Reconnecting") : "Sample data"}
      </span>
    </div>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [live, setLive] = useState(false);
  const { toast } = useToast();
  const { getToken } = useApiAuth();
  const pathname = usePathname();
  const router = useRouter();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const ws = useWebSocket({ url: WS_URL, enabled: live });
  const sse = useSSE({ url: `${API_ROOT}/v1/events`, enabled: live });

  useEffect(() => {
    const isLocal = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
    if (!isLocal && !process.env.NEXT_PUBLIC_API_URL) return;

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    fetch(`${API_ROOT}/v1/health`, {
      cache: "no-store",
      redirect: "error",
      signal: controller.signal,
    }).then(async (response) => {
      if (response.ok && (await response.json()).status === "ok" && !controller.signal.aborted) {
        setLive(true);
      }
    }).catch(() => {
      // The dashboard already shows the sample data while the API is unavailable.
    }).finally(() => clearTimeout(timer));

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);

  const [badges, setBadges] = useState<{ alerts: number; hitl: number }>({ alerts: 0, hitl: 0 });
  const [lastToastEvent, setLastToastEvent] = useState<string | null>(null);
  // Load navigation counts.
  useEffect(() => {
    if (!live) return;
    const load = async () => {
      try {
        const st = await api.get<{ total_alerts: number; hitl_pending: number }>("/admin/stats");
        setBadges({ alerts: st.total_alerts ?? 0, hitl: st.hitl_pending ?? 0 });
      } catch {
        // ignore
      }
    };
    load();
    // Refresh every 60s
    const interval = setInterval(load, 60000);
    return () => clearInterval(interval);
  }, [api, live]);

  // WebSocket event toast
  useEffect(() => {
    if (!ws.lastEvent) return;
    const eventKey = `${ws.lastEvent.event}-${(ws.lastEvent as Record<string, unknown>).timestamp ?? Date.now()}`;
    if (eventKey === lastToastEvent) return;
    setLastToastEvent(eventKey);

    if (ws.lastEvent.event === "regulation_change") {
      toast({
        title: "⚡ Regulation Change Detected",
        description: String(ws.lastEvent?.message ?? "A portal update triggered retriggering."),
      });
    }
  }, [ws.lastEvent, lastToastEvent, toast]);

  // SSE event handling
  useEffect(() => {
    if (!sse.lastEvent) return;
    const ev = sse.lastEvent;
    if (ev.event === "validation.failed") {
      toast({
        title: "⚠ Validation Failed",
        description: "Rule pack validation failed — keeping prior version active.",
        variant: "destructive",
      });
    }
  }, [sse.lastEvent, toast]);

  const bannerEvent =
    ws.lastEvent?.event === "regulation_change"
      ? {
          portal: ws.lastEvent.portal as string,
          affected_count: ws.lastEvent.affected_count as number,
          message: ws.lastEvent.message as string,
          delta_id: ws.lastEvent.delta_id as string,
        }
      : null;

  // Group nav items by section
  const nav = live ? NAV : SAMPLE_NAV;
  const groupedNav = Object.keys(SECTIONS).map((section) => ({
    label: SECTIONS[section],
    items: nav.filter((n) => n.section === section),
  })).filter(({ items }) => items.length > 0);

  return (
    <div className="relative min-h-screen bg-[#F6F9FC] text-[#0A2540]">
      <RetriggerBanner event={bannerEvent} />
      {live && <CommandPalette
        onRunComplianceCheck={() => router.push("/check")}
      />}
      <div className="flex">
        {/* ─── Sidebar ─── */}
        <aside className="fixed inset-y-0 left-0 z-30 hidden w-[240px] flex-col border-r border-black/[0.06] bg-white lg:flex">
          {/* Logo */}
          <div className="px-5 py-5">
            <Link href="/" aria-label="LicenTrace home" className="flex items-center">
              <BrandLogo className="w-[150px]" priority />
            </Link>
          </div>

          <div className="h-px bg-black/[0.04] mx-4" />

          {/* Nav */}
          <nav className="flex-1 px-3 py-4 overflow-y-auto space-y-5">
            {groupedNav.map(({ label, items }) => (
              <div key={label}>
                <div className="px-3 mb-1.5 text-[11px] font-semibold text-[#425466] uppercase tracking-[0.1em]">
                  {label}
                </div>
                <div className="space-y-0.5">
                  {items.map(({ href, label: itemLabel, Icon, badgeKey }) => {
                    const isActive = pathname === href || pathname.startsWith(`${href}/`);
                    return (
                      <Link
                        key={href}
                        href={href}
                        className={cn(
                          "group flex items-center gap-3 rounded-lg px-3 py-2 text-[14px] transition-all duration-200",
                          isActive
                            ? "bg-[#635BFF]/[0.08] text-[#635BFF] font-semibold"
                            : "text-[#425466] hover:text-[#0A2540] hover:bg-[#F6F9FC]"
                        )}
                      >
                        <Icon
                          className={cn(
                            "h-[18px] w-[18px] transition-colors",
                            isActive ? "text-[#635BFF]" : "text-[#425466] group-hover:text-[#0A2540]/60"
                          )}
                        />
                        <span>{itemLabel}</span>
                        {badgeKey && badges[badgeKey] > 0 && (
                          <span className={cn(
                            "ml-auto rounded-full px-2 py-0.5 text-[10px] font-bold",
                            badgeKey === "hitl"
                              ? "bg-[#FF6B00]/10 text-[#FF6B00]"
                              : "bg-[#635BFF]/10 text-[#635BFF]"
                          )}>
                            {badges[badgeKey]}
                          </span>
                        )}
                      </Link>
                    );
                  })}
                </div>
              </div>
            ))}
          </nav>

          {/* Bottom status bar */}
          <div className="border-t border-black/[0.04] px-5 py-3">
            <div className="flex items-center justify-between">
              <ConnectionStatusIndicator connected={ws.isConnected || sse.isConnected} live={live} />
            </div>
          </div>
        </aside>

        {/* ─── Main ─── */}
        <div className="relative z-10 flex min-h-screen min-w-0 flex-1 flex-col lg:ml-[240px]">
          {/* Top header bar */}
          <header className="sticky top-0 z-20 border-b border-black/[0.04] bg-white/80 backdrop-blur-xl">
            <div className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6">
              <div className="flex items-center gap-4">
                {/* Breadcrumb-style path */}
                <div className="flex items-center gap-1.5 text-[13px]">
                  <Link href="/" aria-label="LicenTrace home"><BrandLogo className="w-[96px]" /></Link>
                  <ChevronRight className="h-3 w-3 text-[#425466]" />
                  <span className="text-[#0A2540] font-medium capitalize">
                    {pathname.replace("/", "").replace(/-/g, " ") || "Dashboard"}
                  </span>
                </div>
              </div>
              {live ? <div className="flex items-center gap-3">
                {/* Search */}
                <div className="relative hidden md:flex items-center">
                  <Search className="absolute left-3 h-3.5 w-3.5 text-[#425466]" />
                  <button
                    onClick={() => {
                      // Trigger command palette by dispatching keyboard event
                      const ev = new KeyboardEvent("keydown", { key: "k", metaKey: true, bubbles: true });
                      document.dispatchEvent(ev);
                    }}
                    className="w-[200px] rounded-lg border border-black/[0.06] bg-[#F6F9FC] pl-9 pr-3 py-1.5 text-[13px] text-[#425466] text-left hover:border-[#635BFF]/30 transition-all"
                  >
                    <span>Search or Cmd+K...</span>
                  </button>
                </div>

                {/* Notifications */}
                <button
                  type="button"
                  aria-label={`Open compliance alerts${badges.alerts > 0 ? ` (${badges.alerts} unread)` : ""}`}
                  title="Open compliance alerts"
                  onClick={() => router.push("/compliance-feed")}
                  className="relative rounded-lg p-2 hover:bg-[#F6F9FC] transition-colors"
                >
                  <Bell className="h-4 w-4 text-[#425466]" />
                  {badges.alerts > 0 && (
                    <span className="absolute -right-0.5 -top-0.5 h-4 min-w-4 rounded-full bg-[#635BFF] px-1 text-[10px] font-bold text-white flex items-center justify-center shadow-md">
                      {badges.alerts}
                    </span>
                  )}
                </button>

                {/* Live event indicator */}
                <div className="hidden lg:flex items-center gap-2 rounded-full border border-black/[0.06] bg-[#F6F9FC] px-3 py-1.5">
                  <span className={cn("h-1.5 w-1.5 rounded-full", sse.isConnected ? "bg-emerald-500 animate-dot-pulse" : "bg-[#425466]/30")} />
                  <span className="text-[11px] text-[#425466] max-w-[200px] truncate">
                    {sse.isConnected || ws.isConnected ? "Live updates" : "Connecting"}
                  </span>
                </div>

              </div> : (
                <span className="whitespace-nowrap rounded-full bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-700">
                  Sample data
                </span>
              )}
            </div>
            <nav aria-label="Workspace navigation" className="flex gap-1 overflow-x-auto border-t border-slate-100 px-3 py-2 lg:hidden">
              {nav.map(({ href, label, Icon }) => (
                <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}
                  className={cn("flex shrink-0 items-center gap-2 rounded-md px-3 py-2 text-sm",
                    pathname === href ? "bg-indigo-50 font-medium text-indigo-700" : "text-[#425466]")}>
                  <Icon className="h-4 w-4" aria-hidden="true" />
                  {label}
                </Link>
              ))}
            </nav>
          </header>

          <main className="flex-1 px-4 py-5 sm:p-6">
            <LiveWorkspaceContext.Provider value={live}>
              {live || pathname === "/dashboard" ? children : (
                <div className="rounded-2xl border border-slate-200 bg-white p-6">
                  <h1 className="text-xl font-semibold">This page uses your local workspace</h1>
                  <p className="mt-2 text-sm text-[#425466]">Open the dashboard to explore the sample businesses and obligations.</p>
                  <Link className="mt-4 inline-flex font-medium text-indigo-700 hover:underline" href="/dashboard">
                    Back to dashboard
                  </Link>
                </div>
              )}
            </LiveWorkspaceContext.Provider>
          </main>

          {/* Persistent footer disclaimer */}
          <footer className="border-t border-black/[0.04] bg-white/60 px-6 py-2.5">
            <div className="flex items-center justify-center gap-2 text-[11px] text-[#425466]">
              <Lock className="h-3 w-3" />
              <span className="font-medium">
                Not tax advice. Verify with a Chartered Accountant.
              </span>
            </div>
          </footer>
        </div>
      </div>
    </div>
  );
}
