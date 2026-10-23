"use client";

import React, { useEffect, useRef, useState } from "react";
import { useScroll, useMotionValueEvent, useInView } from "motion/react";
import { cn } from "@/lib/utils";

export interface TrendIndicator {
  /** The trend percentage or string (e.g., "+12.5%", "-2.4%") */
  value: string;
  /** Whether the trend is positive/favorable (green up) or negative (red down). If omitted, inferred from "+" or "-". */
  isPositive?: boolean;
  /** Contextual comparison text (e.g., "from last month", "vs last week") */
  label?: string;
}

export interface MetricCardProps extends React.HTMLAttributes<HTMLDivElement> {
  /** Small uppercase muted label for the metric name */
  label: string;
  /** Primary target numerical value */
  value: number;
  /** Optional prefix (e.g., "$", "₹") */
  prefix?: string;
  /** Optional suffix (e.g., "+", "%", "k") */
  suffix?: string;
  /** Number of decimal places (default 0) */
  decimals?: number;
  /** Secondary trend indicator badge */
  trend?: TrendIndicator;
  /** Enable dynamic number changing / typing while scrolling (default true) */
  scrollAnimated?: boolean;
  /** Custom layout density */
  compact?: boolean;
}

export const MetricCard = React.forwardRef<HTMLDivElement, MetricCardProps>(
  (
    {
      label,
      value,
      prefix = "",
      suffix = "",
      decimals = 0,
      trend,
      scrollAnimated = true,
      compact = false,
      className,
      ...props
    },
    forwardedRef
  ) => {
    const internalRef = useRef<HTMLDivElement>(null);
    const cardRef = (forwardedRef as React.RefObject<HTMLDivElement>) || internalRef;

    const [currentValue, setCurrentValue] = useState<number>(0);
    const [isTyping, setIsTyping] = useState<boolean>(false);
    const [hasSettled, setHasSettled] = useState<boolean>(false);

    // Track scroll progression relative to viewport
    const { scrollYProgress } = useScroll({
      target: cardRef,
      offset: ["start end", "center center"],
    });

    const isInView = useInView(cardRef, { once: false, margin: "-20px" });

    // Handle scroll-driven value change
    useMotionValueEvent(scrollYProgress, "change", (progress) => {
      if (!scrollAnimated) return;
      const clamped = Math.max(0, Math.min(1, progress));
      const targetVal = clamped * value;
      const formattedNum = decimals > 0 ? parseFloat(targetVal.toFixed(decimals)) : Math.round(targetVal);
      setCurrentValue(formattedNum);
      setIsTyping(clamped > 0.02 && clamped < 0.99);
      if (clamped >= 0.99) {
        setHasSettled(true);
      }
    });

    // Fallback/direct entry animation when in view
    useEffect(() => {
      if (isInView && !hasSettled) {
        let start = currentValue;
        const step = Math.max((value - start) / 25, 0.1);
        const timer = setInterval(() => {
          start += step;
          if (start >= value) {
            setCurrentValue(value);
            setIsTyping(false);
            setHasSettled(true);
            clearInterval(timer);
          } else {
            setCurrentValue(decimals > 0 ? parseFloat(start.toFixed(decimals)) : Math.round(start));
            setIsTyping(true);
          }
        }, 20);
        return () => clearInterval(timer);
      }
    }, [isInView, value, decimals, hasSettled, currentValue]);

    // Format display string
    const formattedDisplay =
      decimals > 0
        ? currentValue.toLocaleString(undefined, {
            minimumFractionDigits: decimals,
            maximumFractionDigits: decimals,
          })
        : currentValue.toLocaleString();

    // Determine positive/negative trend
    const isPositive =
      trend?.isPositive !== undefined
        ? trend.isPositive
        : trend?.value.trim().startsWith("+") ?? true;

    return (
      <div
        ref={cardRef}
        role="region"
        aria-label={`${label}: ${prefix}${value}${suffix}`}
        className={cn(
          "group relative flex flex-col justify-between rounded-2xl",
          "border border-slate-200/80 dark:border-slate-800/80",
          "bg-white/90 dark:bg-slate-900/90 backdrop-blur-md",
          "transition-all duration-300 ease-out",
          "hover:border-slate-300 dark:hover:border-slate-700 hover:shadow-lg hover:-translate-y-0.5",
          compact ? "p-5" : "p-6 sm:p-7",
          className
        )}
        {...props}
      >
        {/* Subtle top indicator highlight */}
        <div className="absolute inset-x-0 top-0 h-1 rounded-t-2xl bg-gradient-to-r from-transparent via-[#635BFF]/30 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300" />

        {/* Top: Small uppercase muted label */}
        <div className="flex items-center justify-between gap-2 mb-3">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 select-none">
            {label}
          </span>
        </div>

        {/* Middle: Prominent bold large number with typing indicator */}
        <div className="flex items-baseline gap-1 my-1">
          {prefix && (
            <span className="text-xl sm:text-2xl font-bold text-slate-400 dark:text-slate-500">
              {prefix}
            </span>
          )}
          <span className="text-3xl sm:text-4xl lg:text-[42px] font-extrabold text-[#0A2540] dark:text-white tracking-tight tabular-nums">
            {formattedDisplay}
          </span>
          {suffix && (
            <span className="text-xl sm:text-2xl font-bold text-[#635BFF] dark:text-[#7A73FF]">
              {suffix}
            </span>
          )}
          {/* Subtle live typing cursor */}
          {isTyping && (
            <span
              className="inline-block w-1.5 h-6 ml-0.5 bg-[#635BFF] animate-pulse rounded-full"
              aria-hidden="true"
            />
          )}
        </div>

        {/* Bottom: Trend indicator badge */}
        {trend && (
          <div className="mt-4 flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800/60">
            <span
              className={cn(
                "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold tabular-nums",
                isPositive
                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-400 border border-emerald-200/50 dark:border-emerald-800/50"
                  : "bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-400 border border-rose-200/50 dark:border-rose-800/50"
              )}
            >
              {/* Clean accessible SVG arrow without infographic bloat */}
              {isPositive ? (
                <svg
                  className="h-3 w-3 shrink-0 stroke-[2.5]"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  aria-hidden="true"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 19.5l15-15m0 0H8.25m11.25 0v11.25" />
                </svg>
              ) : (
                <svg
                  className="h-3 w-3 shrink-0 stroke-[2.5]"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  aria-hidden="true"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 4.5l-15 15m0 0h11.25m-11.25 0V8.25" />
                </svg>
              )}
              {trend.value}
            </span>
            {trend.label && (
              <span className="text-[12px] text-slate-500 dark:text-slate-400">
                {trend.label}
              </span>
            )}
          </div>
        )}
      </div>
    );
  }
);

MetricCard.displayName = "MetricCard";

export default MetricCard;
