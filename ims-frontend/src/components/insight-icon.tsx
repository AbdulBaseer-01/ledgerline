"use client";

import { Lightbulb, TrendingDown, TrendingUp, TriangleAlert } from "lucide-react";

export function InsightIcon({ kind }: { kind: string }) {
  if (kind === "demand_increase") return <TrendingUp className="size-4 text-good-ink" aria-hidden />;
  if (kind === "demand_decrease" || kind === "declining") return <TrendingDown className="size-4 text-ink-3" aria-hidden />;
  if (kind === "replenish") return <TriangleAlert className="size-4 text-crit" aria-hidden />;
  if (kind === "low_coverage" || kind === "overstock") return <TriangleAlert className="size-4 text-warn" aria-hidden />;
  return <Lightbulb className="size-4 text-accent" aria-hidden />;
}

