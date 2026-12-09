"use client";

import type { ReactNode } from "react";

/** Validated categorical order (see dataviz palette check); slot follows the entity, never its rank. */
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"];
export const ACTUAL = SERIES[0];
export const FORECAST = SERIES[1];
export const LAST_YEAR = "#9a9da5";
export const GRID = "#ebe9e4";
export const AXIS_TICK = { fontSize: 11, fill: "#7a7d86" };

type Row = { name: string; value: string; color?: string; dashed?: boolean };

/** Shared tooltip surface: value leads, label follows, series keyed by a short line. */
export function TooltipBox({ title, rows, footer }: { title: ReactNode; rows: Row[]; footer?: ReactNode }) {
  return (
    <div className="min-w-[170px] rounded-md border border-line bg-surface px-3 py-2 text-[12px] shadow-[0_8px_24px_-8px_rgb(0_0_0/0.25)]">
      <p className="mb-1.5 text-[11.5px] font-medium text-ink-3">{title}</p>
      <ul className="space-y-1">
        {rows.map((r) => (
          <li key={r.name} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-ink-2">
              {r.color && (
                <svg width="12" height="4" aria-hidden>
                  <line x1="0" y1="2" x2="12" y2="2" stroke={r.color} strokeWidth="2" strokeDasharray={r.dashed ? "3 2" : undefined} />
                </svg>
              )}
              {r.name}
            </span>
            <span className="num font-semibold text-ink">{r.value}</span>
          </li>
        ))}
      </ul>
      {footer && <p className="mt-1.5 border-t border-line pt-1.5 text-[11px] text-ink-3">{footer}</p>}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string; kind?: "line" | "dash" | "band" | "box" }[] }) {
  return (
    <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-ink-2">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5">
          <svg width="16" height="10" aria-hidden>
            {i.kind === "band" ? (
              <rect x="0" y="1" width="16" height="8" rx="2" fill={i.color} opacity="0.18" />
            ) : i.kind === "box" ? (
              <rect x="3" y="1" width="10" height="8" rx="2" fill={i.color} />
            ) : (
              <line x1="0" y1="5" x2="16" y2="5" stroke={i.color} strokeWidth="2" strokeDasharray={i.kind === "dash" ? "4 3" : undefined} />
            )}
          </svg>
          {i.label}
        </li>
      ))}
    </ul>
  );
}
