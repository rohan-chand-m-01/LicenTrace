"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { useRouter } from "next/navigation";
import { Search, ArrowRight, Globe, Moon, Sun, Calculator } from "lucide-react";
import { cn } from "@/lib/utils";
import { BrandLogo } from "@/components/BrandLogo";

type CommandItem = {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  category: string;
  action: () => void;
  hint?: string;
};

const LANGUAGES = [
  { code: "en", label: "English", icon: "🇬🇧" },
  { code: "hi", label: "हिंदी", icon: "🇮🇳" },
  { code: "kn", label: "ಕನ್ನಡ", icon: "🇮🇳" },
  { code: "te", label: "తెలుగు", icon: "🇮🇳" },
];

const NAV_ITEMS = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/compliance-feed", label: "Regulatory Change Center" },
  { href: "/changes", label: "Changes (alias)" },
  { href: "/obligation-graph", label: "Obligation Graph" },
  { href: "/gst-filing", label: "GST Filing" },
  { href: "/payroll", label: "Payroll" },
  { href: "/assistant", label: "AI Assistant" },
  { href: "/hitl", label: "HITL Approvals" },
  { href: "/audit-trail", label: "Audit Trail" },
  { href: "/admin", label: "Admin Panel" },
  { href: "/kg-explorer", label: "KG Explorer" },
];

/**
 * Global Command Palette triggered by Cmd+K / Ctrl+K.
 * Supports: screen navigation, compliance check,
 * language switching, theme toggle.
 */
export function CommandPalette({ onRunComplianceCheck }: { onRunComplianceCheck?: () => void }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [language, setLanguage] = useState("en");
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);

  const toggleTheme = useCallback(() => {
    const newTheme = theme === "light" ? "dark" : "light";
    setTheme(newTheme);
    document.documentElement.classList.toggle("dark", newTheme === "dark");
  }, [theme]);

  const buildCommands = useCallback((): CommandItem[] => {
    const navCommands: CommandItem[] = NAV_ITEMS.map((item) => ({
      id: `nav:${item.href}`,
      label: item.label,
      icon: ArrowRight,
      category: "Navigate",
      action: () => {
        router.push(item.href);
        setOpen(false);
      },
    }));

    const actionCommands: CommandItem[] = [
      {
        id: "action:compliance",
        label: "Open Compliance Check",
        icon: Calculator,
        category: "Actions",
        action: () => {
          onRunComplianceCheck?.();
          setOpen(false);
        },
        hint: "Deterministic Rule Pack evaluation",
      },
      {
        id: "action:theme",
        label: `Toggle ${theme === "light" ? "Dark" : "Light"} Theme`,
        icon: theme === "light" ? Moon : Sun,
        category: "Settings",
        action: () => {
          toggleTheme();
          setOpen(false);
        },
      },
    ];

    const langCommands: CommandItem[] = LANGUAGES.map((lang) => ({
      id: `lang:${lang.code}`,
      label: `Switch to ${lang.label}`,
      icon: Globe,
      category: "Language",
      action: () => {
        setLanguage(lang.code);
        document.documentElement.lang = lang.code;
        setOpen(false);
      },
      hint: language === lang.code ? "Current" : undefined,
    }));

    return [...actionCommands, ...navCommands, ...langCommands];
  }, [router, theme, language, toggleTheme, onRunComplianceCheck]);

  // Keyboard shortcut
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      }
      if (e.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, []);

  // Focus input when open
  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 50);
      setQuery("");
      setSelectedIndex(0);
    }
  }, [open]);

  const allCommands = buildCommands();
  const filtered = query
    ? allCommands.filter(
        (c) =>
          c.label.toLowerCase().includes(query.toLowerCase()) ||
          c.category.toLowerCase().includes(query.toLowerCase())
      )
    : allCommands;

  // Group by category
  const categories = Array.from(new Set(filtered.map((c) => c.category)));

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIndex((i) => Math.min(i + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      filtered[selectedIndex]?.action();
    }
  };

  if (!open) return null;

  let runningIndex = 0;

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center pt-[15vh] bg-black/30 backdrop-blur-sm animate-fade-in"
      onClick={() => setOpen(false)}
    >
      <div
        className="w-full max-w-xl rounded-2xl border border-black/[0.08] bg-white shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Search input */}
        <div className="flex items-center gap-3 border-b border-black/[0.04] px-4 py-3">
          <Search className="h-4 w-4 text-[#425466]" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Type a command or search..."
            className="flex-1 bg-transparent text-sm text-[#0A2540] placeholder-[#425466]/40 focus:outline-none"
          />
          <kbd className="rounded border border-black/[0.06] bg-[#F6F9FC] px-1.5 py-0.5 text-[10px] font-mono text-[#425466]">
            ESC
          </kbd>
        </div>

        {/* Results */}
        <div className="max-h-[400px] overflow-y-auto p-2">
          {categories.map((cat) => (
            <div key={cat} className="mb-2">
              <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#425466]">
                {cat}
              </div>
              {filtered
                .filter((c) => c.category === cat)
                .map((cmd) => {
                  const idx = runningIndex++;
                  const isSelected = idx === selectedIndex;
                  return (
                    <button
                      key={cmd.id}
                      onClick={cmd.action}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                        isSelected
                          ? "bg-[#635BFF]/[0.08] text-[#635BFF]"
                          : "text-[#0A2540] hover:bg-[#F6F9FC]"
                      )}
                    >
                      <cmd.icon className="h-4 w-4 opacity-60" />
                      <span className="flex-1 text-left">{cmd.label}</span>
                      {cmd.hint && (
                        <span className="text-[10px] font-mono text-[#425466]">
                          {cmd.hint}
                        </span>
                      )}
                    </button>
                  );
                })}
            </div>
          ))}
          {filtered.length === 0 && (
            <div className="py-8 text-center text-sm text-[#425466]">
              No commands found for &quot;{query}&quot;
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-black/[0.04] px-4 py-2">
          <div className="flex items-center gap-2 text-[10px] text-[#425466]">
            <kbd className="rounded border border-black/[0.06] bg-[#F6F9FC] px-1 py-0.5">↑↓</kbd>
            <span>Navigate</span>
            <kbd className="rounded border border-black/[0.06] bg-[#F6F9FC] px-1 py-0.5">↵</kbd>
            <span>Select</span>
          </div>
          <div className="flex items-center gap-2 text-[10px] font-mono text-[#425466]">
            <BrandLogo className="w-[66px]" />
            <span>Cmd+K</span>
          </div>
        </div>
      </div>
    </div>
  );
}
