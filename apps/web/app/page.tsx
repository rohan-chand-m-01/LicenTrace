"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useApiAuth } from "@/lib/use-api-auth";
import { useRouter } from "next/navigation";
import {
  ChevronRight,
  ArrowRight,
} from "lucide-react";
import { GridPulse } from "@/components/ui/grid-pulse";
import LogoCloud from "@/components/ui/logo-cloud-15";
import { AnimatedTestimonials } from "@/components/ui/animated-testimonials";
import { testimonials } from "@/components/testimonials";
import { MetricCard } from "@/components/ui/metric-card";
import { BrandLogo } from "@/components/BrandLogo";

const TYPEWRITER_PHRASES = [
  "autonomous AI intelligence.",
  "dual verification engines.",
  "continuous regulatory tracking.",
  "cryptographic CAAL audit trails.",
  "zero missed deadlines.",
];

// ─── Animated mesh gradient canvas ───────────────────────────────────
function MeshCanvas() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d")!;
    let raf: number;
    let t = 0;

    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener("resize", resize);

    const blobs = [
      { x: 0.15, y: 0.25, r: 350, color: "rgba(99, 91, 255, 0.12)" },
      { x: 0.85, y: 0.2, r: 300, color: "rgba(0, 212, 255, 0.08)" },
      { x: 0.5, y: 0.7, r: 400, color: "rgba(209, 0, 209, 0.06)" },
      { x: 0.75, y: 0.6, r: 280, color: "rgba(255, 107, 0, 0.07)" },
      { x: 0.3, y: 0.8, r: 320, color: "rgba(122, 0, 255, 0.05)" },
    ];

    const draw = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      t += 0.003;

      blobs.forEach((blob, i) => {
        const offsetX = Math.sin(t + i * 1.5) * 40;
        const offsetY = Math.cos(t + i * 2) * 30;
        const x = blob.x * canvas.width + offsetX;
        const y = blob.y * canvas.height + offsetY;

        const gradient = ctx.createRadialGradient(x, y, 0, x, y, blob.r);
        gradient.addColorStop(0, blob.color);
        gradient.addColorStop(1, "transparent");
        ctx.fillStyle = gradient;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
      });

      raf = requestAnimationFrame(draw);
    };
    draw();

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return <canvas ref={ref} className="absolute inset-0 pointer-events-none" />;
}

// ─── Typewriter Heading ───────────────────────────────────────────────
function TypewriterHeading() {
  const prefix = "Financial infrastructure for compliance with ";

  const [typedPrefix, setTypedPrefix] = useState("");
  const [isPrefixDone, setIsPrefixDone] = useState(false);
  const [dynamicPhrase, setDynamicPhrase] = useState("");
  const [phraseIdx, setPhraseIdx] = useState(0);
  const [isDeleting, setIsDeleting] = useState(false);

  // Type the supporting line while keeping the brand mark static.
  useEffect(() => {
    let i = 0;
    const interval = setInterval(() => {
      i++;
      setTypedPrefix(prefix.slice(0, i));
      if (i >= prefix.length) {
        clearInterval(interval);
        setTimeout(() => setIsPrefixDone(true), 200);
      }
    }, 30);
    return () => clearInterval(interval);
  }, []);

  // 3. Dynamic rotating phrase typewriter
  useEffect(() => {
    if (!isPrefixDone) return;
    const current = TYPEWRITER_PHRASES[phraseIdx];
    let timer: NodeJS.Timeout;

    if (!isDeleting) {
      if (dynamicPhrase.length < current.length) {
        timer = setTimeout(() => {
          setDynamicPhrase(current.slice(0, dynamicPhrase.length + 1));
        }, 50);
      } else {
        timer = setTimeout(() => setIsDeleting(true), 2200);
      }
    } else {
      if (dynamicPhrase.length > 0) {
        timer = setTimeout(() => {
          setDynamicPhrase(current.slice(0, dynamicPhrase.length - 1));
        }, 25);
      } else {
        setIsDeleting(false);
        setPhraseIdx((prev) => (prev + 1) % TYPEWRITER_PHRASES.length);
      }
    }

    return () => clearTimeout(timer);
  }, [isPrefixDone, dynamicPhrase, isDeleting, phraseIdx]);

  return (
    <div data-grid-avoid className="space-y-3 text-center">
      <h1 className="flex justify-center">
        <BrandLogo className="w-[300px] sm:w-[390px] lg:w-[450px]" priority />
      </h1>

      {/* Typing Subtitle: Financial infrastructure for compliance with .. */}
      <div className="text-[20px] sm:text-[24px] lg:text-[28px] font-semibold text-[#0A2540] leading-snug tracking-[-0.015em] min-h-[64px] max-w-3xl mx-auto">
        <span>{typedPrefix}</span>
        {isPrefixDone && (
          <span className="text-gradient-primary">
            {dynamicPhrase}
          </span>
        )}
        <span
          className={`inline-block w-0.5 h-5 lg:h-6 ml-1 bg-[#635BFF] align-middle ${
            "animate-pulse"
          }`}
        />
      </div>
    </div>
  );
}

// ─── Main Landing Page ───────────────────────────────────────────────
export default function LandingPage() {
  const { isSignedIn } = useApiAuth();
  const router = useRouter();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    if (isSignedIn) router.replace("/compliance-feed");
  }, [isSignedIn, router]);

  if (!mounted) return null;

  return (
    <div className="relative min-h-screen overflow-x-hidden bg-[#F6F9FC] text-[#0A2540] selection:bg-[#635BFF]/20">
      {/* ── Animated mesh gradient background ──────────── */}
      <div className="fixed inset-0 pointer-events-none">
        <MeshCanvas />
      </div>

      {/* ── Nav (Stripe frosted glass) ─────────────────── */}
      <nav className="sticky top-0 z-50 backdrop-blur-xl bg-white/80 border-b border-black/[0.04]">
        <div className="max-w-7xl mx-auto flex items-center justify-between px-6 py-4">
          <div className="flex items-center gap-8">
            {/* Logo */}
            <Link href="/" aria-label="LicenTrace home" className="flex items-center">
              <BrandLogo className="w-[150px]" />
            </Link>
            {/* Nav Links */}
            <div className="hidden md:flex items-center gap-6">
              {["Products", "Solutions", "Developers", "Pricing"].map((item) => (
                <span key={item} className="text-[15px] font-medium text-[#425466] hover:text-[#0A2540] transition-colors cursor-pointer">
                  {item}
                </span>
              ))}
            </div>
          </div>
          <div className="flex items-center gap-3">
            <Link
              href="/dashboard"
              className="px-4 py-2 text-[15px] font-medium text-[#425466] hover:text-[#0A2540] transition-colors"
            >
              Sign in
            </Link>
            <Link
              href="/dashboard"
              className="stripe-btn-primary inline-flex items-center gap-1.5 text-[14px] px-5 py-2.5"
            >
              Enter Dashboard
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
      </nav>

      {/* ── Hero (Full bleed edge-to-edge horizontally) ── */}
      <section className="relative z-10 w-full overflow-hidden pt-20 pb-20 border-b border-black/[0.04]">
        {/* Full-width GridPulse covering 100% of viewport edge-to-edge */}
        <GridPulse
          cell={28}
          reach={2.6}
          ambient={3}
          avoid="[data-grid-avoid]"
          className="opacity-80"
        />

        <div className="relative z-10 max-w-5xl mx-auto px-6 text-center flex flex-col items-center">
          <div className="animate-fade-in-up flex flex-col items-center w-full">
            {/* Typewriter Headings */}
            <TypewriterHeading />

            <p data-grid-avoid className="mt-6 max-w-2xl text-[16px] lg:text-[18px] text-[#425466] leading-relaxed mx-auto">
              LicenTrace AI autonomously monitors Indian regulatory portals, detects
              changes, cascades obligation updates, and alerts your team before every
              compliance deadline.
            </p>

            <div data-grid-avoid className="mt-10 flex items-center justify-center gap-4 flex-wrap">
              <Link
                href="/dashboard"
                className="stripe-btn-primary inline-flex items-center gap-2 text-[16px] px-8 py-3.5 shadow-lg shadow-[#635BFF]/25 hover:shadow-[#635BFF]/40"
              >
                Start now
                <ArrowRight className="h-4 w-4" />
              </Link>
              <a
                href="#features"
                className="stripe-btn-secondary inline-flex items-center gap-2 text-[16px] px-8 py-3.5"
              >
                Contact sales
                <ArrowRight className="h-4 w-4" />
              </a>
            </div>
          </div>
        </div>
      </section>

      {/* ── Trusted by / Portal logos ─────────────────── */}
      <section className="relative z-10 border-y border-black/[0.04] bg-white/50 py-12">
        <div className="max-w-7xl mx-auto px-6">
          <LogoCloud className="w-full py-0" />
        </div>
      </section>

      {/* ── Stats / KPI Metric Cards ──────────────────── */}
      <section className="relative z-10 max-w-7xl mx-auto px-6 py-12">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
          <MetricCard
            label="REGULATORY DOMAINS"
            value={6}
            suffix=" Supported"
            trend={{ value: "GST · TDS · PF · ESI · PT · FSSAI", isPositive: true, label: "available in one workspace" }}
          />
          <MetricCard
            label="REGULATORY PORTALS"
            value={4}
            suffix=" Connected"
            trend={{ value: "GSTN · EPFO · FSSAI · PT", isPositive: true, label: "local source monitor" }}
          />
          <MetricCard
            label="COMPLIANCE RAILS"
            value={2}
            suffix=" Rails"
            trend={{ value: "Deterministic · Local AI", isPositive: true, label: "human review for drafts" }}
          />
          <MetricCard
            label="SUPPORTED LANGUAGES"
            value={4}
            suffix=" Languages"
            trend={{ value: "EN · HI · KN · TE", isPositive: true, label: "assistant interface" }}
          />
        </div>
      </section>

      {/* ── Testimonials Section ─────────────────────── */}
      <section id="testimonials" className="relative z-10 py-16 px-6 max-w-7xl mx-auto">
        <div className="text-center mb-6">
          <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full border border-[#635BFF]/15 bg-[#635BFF]/[0.04] text-[13px] font-medium text-[#635BFF] mb-3">
            Customer Stories
          </div>
          <h2 className="text-3xl md:text-5xl font-bold text-[#0A2540] dark:text-white tracking-tight leading-tight">
            Trusted by fast-growing businesses & <br />
            <span className="text-gradient-primary">compliance leaders</span>
          </h2>
          <p className="mt-4 text-base md:text-lg text-[#425466] dark:text-neutral-300 max-w-2xl mx-auto leading-relaxed">
            See how forward-thinking finance, legal, and operational teams automate regulatory compliance with LicenTrace.
          </p>
        </div>

        <AnimatedTestimonials testimonials={testimonials} autoplay={true} />
      </section>

      {/* ── Dark Section (Stripe-style contrast) ──────── */}
      <section className="relative z-10 bg-[#0A2540] py-24 overflow-hidden">
        {/* Mesh gradient on dark */}
        <div className="absolute inset-0 opacity-40">
          <div className="absolute top-0 right-0 w-[40vw] h-[60vh] bg-gradient-radial from-[#635BFF]/20 to-transparent blur-3xl" />
          <div className="absolute bottom-0 left-0 w-[30vw] h-[40vh] bg-gradient-radial from-[#00D4FF]/15 to-transparent blur-3xl" />
        </div>

        <div className="relative max-w-7xl mx-auto px-6">
          <div className="grid lg:grid-cols-2 gap-16 items-center">
            <div>
              <h2 className="text-[44px] font-bold text-white leading-tight tracking-[-0.02em]">
                Designed for the<br />
                <span className="bg-gradient-to-r from-[#00D4FF] to-[#635BFF] bg-clip-text text-transparent">
                  developer experience
                </span>
              </h2>
              <p className="mt-6 text-[18px] text-white/60 leading-relaxed max-w-lg">
                7 autonomous agents orchestrated via LangGraph. Every decision is verified through a dual-rail 
                architecture and logged to an immutable cryptographic ledger.
              </p>
              <Link
                href="/dashboard"
                className="mt-8 inline-flex items-center gap-2 text-[15px] font-semibold text-[#00D4FF] hover:text-white transition-colors"
              >
                Read the docs <ArrowRight className="h-4 w-4" />
              </Link>
            </div>

            {/* Code Preview (Stripe-style) */}
            <div className="glass-dark rounded-2xl overflow-hidden">
              <div className="flex items-center gap-2 px-5 py-3 border-b border-white/[0.06]">
                <div className="flex gap-1.5">
                  <span className="h-3 w-3 rounded-full bg-white/10" />
                  <span className="h-3 w-3 rounded-full bg-white/10" />
                  <span className="h-3 w-3 rounded-full bg-white/10" />
                </div>
                <div className="flex gap-4 ml-4">
                  {["Python", "cURL", "Node"].map((lang, i) => (
                    <span key={lang} className={`text-[12px] font-mono ${i === 0 ? "text-white font-medium" : "text-white/70"}`}>{lang}</span>
                  ))}
                </div>
              </div>
              <pre className="p-6 text-[13px] font-mono leading-relaxed overflow-x-auto">
                <code>
                  <span className="text-[#8A9BB5]"># Trigger a compliance scan</span>{"\n"}
                  <span className="text-[#00D4FF]">from</span> <span className="text-white">licentrace</span> <span className="text-[#00D4FF]">import</span> <span className="text-white">ComplianceOS</span>{"\n\n"}
                  <span className="text-white">client</span> <span className="text-[#635BFF]">=</span> <span className="text-white">ComplianceOS</span><span className="text-white/50">(</span><span className="text-[#FF6B00]">&quot;api_key&quot;</span><span className="text-white/50">)</span>{"\n\n"}
                  <span className="text-[#8A9BB5]"># IRDA auto-detects portal changes</span>{"\n"}
                  <span className="text-white">scan</span> <span className="text-[#635BFF]">=</span> <span className="text-white">client.irda</span><span className="text-white/50">.</span><span className="text-[#00D4FF]">poll_portals</span><span className="text-white/50">()</span>{"\n\n"}
                  <span className="text-[#8A9BB5]"># Dual-rail verification</span>{"\n"}
                  <span className="text-white">result</span> <span className="text-[#635BFF]">=</span> <span className="text-white">client.drca</span><span className="text-white/50">.</span><span className="text-[#00D4FF]">classify</span><span className="text-white/50">(</span>{"\n"}
                  <span className="text-white/50">  </span><span className="text-white">scan</span><span className="text-white/50">.</span><span className="text-white">deltas</span><span className="text-white/50">,</span>{"\n"}
                  <span className="text-white/50">  </span><span className="text-[#FF6B00]">dual_rail</span><span className="text-[#635BFF]">=</span><span className="text-[#D100D1]">True</span>{"\n"}
                  <span className="text-white/50">)</span>
                </code>
              </pre>
            </div>
          </div>
        </div>
      </section>

      {/* ── CTA Banner ───────────────────────────────── */}
      <section className="relative z-10 px-6 py-24 max-w-7xl mx-auto">
        <div className="relative rounded-3xl overflow-hidden p-16 text-center"
          style={{
            background: "linear-gradient(135deg, #635BFF 0%, #7A00FF 40%, #D100D1 70%, #FF6B00 100%)",
          }}
        >
          <div className="absolute inset-0 opacity-20">
            <div className="absolute inset-0 bg-[repeating-linear-gradient(45deg,rgba(255,255,255,0.03)_0px,rgba(255,255,255,0.03)_1px,transparent_1px,transparent_40px)]" />
          </div>
          <div className="relative">
            <h2 className="text-[40px] font-bold text-white tracking-tight leading-tight">
              Ready to get started?
            </h2>
            <p className="mt-4 text-[18px] text-white/70 max-w-xl mx-auto">
              Open the dashboard to monitor connected sources, business obligations, and review actions.
            </p>
            <div className="mt-10 flex items-center gap-4 justify-center flex-wrap">
              <Link
                href="/dashboard"
                className="inline-flex items-center gap-2 px-8 py-4 text-[16px] font-semibold bg-white text-[#635BFF] rounded-full hover:bg-white/90 transition-all duration-200 shadow-lg hover:shadow-xl hover:-translate-y-0.5"
              >
                Open Dashboard
                <ChevronRight className="h-4 w-4" />
              </Link>
              <a
                href="#features"
                className="inline-flex items-center gap-2 px-8 py-4 text-[16px] font-medium text-white/90 border border-white/25 rounded-full hover:bg-white/10 transition-all duration-200"
              >
                Explore Features
              </a>
            </div>
          </div>
        </div>
      </section>

      {/* ── Footer ───────────────────────────────────── */}
      <footer className="relative z-10 border-t border-black/[0.04] bg-white/50">
        <div className="max-w-7xl mx-auto px-6 py-12">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <BrandLogo className="w-[130px]" />
              <span className="text-[13px] text-[#425466]">· Open Source · 2026</span>
            </div>
            <div className="flex items-center gap-2 text-[13px] text-[#425466]">
              <span className="h-2 w-2 rounded-full bg-emerald-500 animate-dot-pulse" />
              All systems operational
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
