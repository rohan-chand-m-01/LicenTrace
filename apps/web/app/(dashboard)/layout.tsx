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
} from "lucide-react";
import { useApiAuth } from "@/lib/use-api-auth";
import { cn } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { useWebSocket } from "@/hooks/useWebSocket";
import { useSSE } from "@/hooks/useSSE";
import { API_ROOT, createApiClient, WS_URL } from "@/lib/api-client";
import { WorkspacePreview } from "@/components/compliance/WorkspacePreview";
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

const SECTIONS: Record<string, string> = {
  overview: "Overview",
  compliance: "Compliance",
  tools: "Tools",
  settings: "Settings",
};

function ConnectionStatusIndicator({ connected }: { connected: boolean }) {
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
        {connected ? "Connected" : "Reconnecting"}
      </span>
    </div>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  // Hosted visitors choose whether to contact a service on their own computer.
  const [connected, setConnected] = useState(Boolean(process.env.NEXT_PUBLIC_API_URL));
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname)) {
      setConnected(true);
    }
  }, []);

  async function connectLocal() {
    setConnecting(true);
    setError(null);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(`${API_ROOT}/v1/health`, {
        cache: "no-store",
        redirect: "error",
        signal: controller.signal,
      });
      if (!response.ok || (await response.json()).status !== "ok") throw new Error();
      setConnected(true);
    } catch {
      setError("Could not reach LicenTrace. Check that the API is running, this site is allowed in WEB_ORIGINS and your browser permits local network access.");
    } finally {
      clearTimeout(timer);
      setConnecting(false);
    }
  }

  return connected ? (
    <ConnectedDashboard>{children}</ConnectedDashboard>
  ) : (
    <WorkspacePreview onConnect={connectLocal} connecting={connecting} error={error} />
  );
}

function ConnectedDashboard({ children }: { children: React.ReactNode }) {
  const { toast } = useToast();
  const { getToken } = useApiAuth();
  const pathname = usePathname();
  const router = useRouter();
  const api = useMemo(() => createApiClient({ getToken }), [getToken]);
  const ws = useWebSocket({ url: WS_URL });
  const sse = useSSE({ url: `${API_ROOT}/v1/events` });

  const [badges, setBadges] = useState<{ alerts: number; hitl: number }>({ alerts: 0, hitl: 0 });
  const [lastToastEvent, setLastToastEvent] = useState<string | null>(null);
  // Load navigation counts.
  useEffect(() => {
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
  }, [api]);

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
  const groupedNav = Object.keys(SECTIONS).map((section) => ({
    label: SECTIONS[section],
    items: NAV.filter((n) => n.section === section),
  }));

  return (
    <div className="relative min-h-screen bg-[#F6F9FC] text-[#0A2540]">
      <RetriggerBanner event={bannerEvent} />
      <CommandPalette
        onRunComplianceCheck={() => router.push("/check")}
      />
      <div className="flex">
        {/* ─── Sidebar ─── */}
        <aside className="fixed inset-y-0 left-0 z-30 w-[260px] border-r border-black/[0.06] bg-white flex flex-col">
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
                    const isActive = pathname === href || (href !== "/" && pathname.startsWith(href));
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
              <ConnectionStatusIndicator connected={ws.isConnected || sse.isConnected} />
            </div>
          </div>
        </aside>

        {/* ─── Main ─── */}
        <div className="relative z-10 ml-[260px] flex min-h-screen w-[calc(100%-260px)] flex-col">
          {/* Top header bar */}
          <header className="sticky top-0 z-20 border-b border-black/[0.04] bg-white/80 backdrop-blur-xl">
            <div className="flex items-center justify-between px-6 py-3">
              <div className="flex items-center gap-4">
                {/* Breadcrumb-style path */}
                <div className="flex items-center gap-1.5 text-[13px]">
                  <BrandLogo className="w-[96px]" />
                  <ChevronRight className="h-3 w-3 text-[#425466]" />
                  <span className="text-[#0A2540] font-medium capitalize">
                    {pathname.replace("/", "").replace(/-/g, " ") || "Dashboard"}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-3">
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

              </div>
            </div>

          </header>

          <main className="flex-1 overflow-y-auto p-6">{children}</main>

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
