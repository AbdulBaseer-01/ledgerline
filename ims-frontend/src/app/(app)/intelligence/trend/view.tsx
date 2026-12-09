"use client";

import Link from "next/link";
import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ACTUAL, AXIS_TICK, LAST_YEAR, Legend, TooltipBox } from "@/components/charts";
import { ENGINE_COLOR, EngineError, ModelStrip } from "@/components/engines";
import { usePageTitle } from "@/components/page-title";
import { ScopeFilters, useScope } from "@/components/scope";
import { Badge, cx, Delta, LoadingBlock, PageHeader, Panel, Segmented, Table, Td, Th } from "@/components/ui";
import { compactNum, date, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { TrendClass, TrendIntel } from "@/lib/types";

const FC = ENGINE_COLOR.trend;
const TREND_TONE = { growing: "good", stable: "neutral", declining: "crit" } as const;
const TREND_LABEL: Record<TrendClass, string> = { growing: "Growing", stable: "Stable", declining: "Declining" };

export default function TrendView() {
  usePageTitle("Sales trend intelligence");
  const s = useScope();
  const threshold = Number(s.params.get("threshold")) || 5;
  const [filter, setFilter] = useState<TrendClass | "all">("all");
  const { data, error, loading, reload } = useApi<TrendIntel>("/intelligence/trend", {
    product_id: s.product,
    warehouse_id: s.location,
    threshold,
  });
  const rows = data?.products.filter((p) => filter === "all" || p.trend === filter) ?? [];

  return (
    <>
      <PageHeader
        title="Sales trend intelligence"
        description="Which products are growing or declining, judged like-for-like against the same period last year, and where Engine 02 (Trend) expects demand to go next."
      />
      <div className="flex flex-wrap items-start gap-x-2">
        <ScopeFilters s={s} showHorizon={false} />
        <div className="mb-4">
          <Segmented
            label="Growth threshold"
            value={threshold}
            onChange={(v) => s.set("threshold", v)}
            options={[3, 5, 10, 20].map((t) => ({ value: t, label: `±${t}%` }))}
          />
        </div>
      </div>
      {error ? (
        <EngineError error={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={10} />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <ModelStrip model={data.model} businessDate={date(data.business_date, "long")} />

          <div className="grid gap-4 sm:grid-cols-3">
            {(["growing", "stable", "declining"] as const).map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={filter === c}
                onClick={() => setFilter(filter === c ? "all" : c)}
                className={cx(
                  "rounded-lg border bg-surface px-4 py-3 text-left transition-colors hover:border-ink-3",
                  filter === c ? "border-accent ring-1 ring-accent" : "border-line",
                )}
              >
                <span className="text-[12px] text-ink-3">{TREND_LABEL[c]} products</span>
                <span className="num mt-0.5 block text-[24px] font-semibold text-ink">{data.counts[c]}</span>
                <span className="text-[12px] text-ink-3">
                  {c === "stable" ? `within ±${data.threshold_pct}%` : `${c === "growing" ? "+" : "−"}${data.threshold_pct}% or more`} next 90 days vs last year
                </span>
              </button>
            ))}
          </div>

          <div className="mt-4 grid gap-4 xl:grid-cols-[2fr_1fr]">
            <Panel title={`Weekly sales and trend: ${s.scope}`} subtitle="Complete weeks only; the 13-week rolling average smooths out seasonality within a quarter">
              <Legend
                items={[
                  { label: "Weekly actual", color: ACTUAL },
                  { label: "13-week average", color: LAST_YEAR, kind: "dash" },
                  { label: "Trend engine forecast", color: FC },
                ]}
              />
              <div className="mt-2 h-[280px]">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={data.weekly} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                    <CartesianGrid vertical={false} />
                    <XAxis dataKey="week" tick={AXIS_TICK} tickFormatter={(v) => date(v, "month")} minTickGap={50} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
                    <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
                    <Tooltip
                      cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                      content={({ active, payload }) => {
                        if (!active || !payload?.length) return null;
                        const p = payload[0].payload as TrendIntel["weekly"][number];
                        const rows =
                          p.forecast !== undefined
                            ? [{ name: "Forecast", value: num(p.forecast), color: FC }]
                            : [
                                { name: "Actual", value: num(p.actual), color: ACTUAL },
                                { name: "13-week avg", value: num(p.rolling_13w), color: LAST_YEAR, dashed: true },
                              ];
                        return <TooltipBox title={`Week ending ${date(p.week, "long")}`} rows={rows} />;
                      }}
                    />
                    <Line dataKey="actual" stroke={ACTUAL} strokeWidth={1.75} dot={false} isAnimationActive={false} />
                    <Line dataKey="rolling_13w" stroke={LAST_YEAR} strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                    <Line dataKey="forecast" stroke={FC} strokeWidth={2} dot={false} isAnimationActive={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </Panel>
            <Panel title="By year" subtitle="Units and average per day (partial years shown with their day count)" bodyClassName="p-0">
              <Table>
                <thead>
                  <tr>
                    <Th>Year</Th>
                    <Th align="right">Days</Th>
                    <Th align="right">Units</Th>
                    <Th align="right">Per day</Th>
                    <Th align="right">Change</Th>
                  </tr>
                </thead>
                <tbody>
                  {data.years.map((y, i) => {
                    const prev = data.years[i - 1];
                    return (
                      <tr key={y.year}>
                        <Td>{y.year}</Td>
                        <Td align="right" className="num text-ink-3">
                          {y.days}
                        </Td>
                        <Td align="right" className="num">
                          {num(y.units)}
                        </Td>
                        <Td align="right" className="num font-medium">
                          {num(y.avg_daily, 1)}
                        </Td>
                        <Td align="right">{prev ? <Delta value={((y.avg_daily - prev.avg_daily) / prev.avg_daily) * 100} /> : <span className="text-ink-3">—</span>}</Td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
              <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">Change compares average units per day, so a partial year is still comparable.</p>
            </Panel>
          </div>

          <Panel
            className="mt-4"
            title={`Products: ${filter === "all" ? "all" : TREND_LABEL[filter].toLowerCase()}`}
            subtitle={`${s.locationName ?? "All locations"}. Sorted by the trend engine's next 90 days against the same 90 days last year`}
            actions={
              filter !== "all" && (
                <button type="button" onClick={() => setFilter("all")} className="text-[12.5px] font-medium text-accent hover:underline">
                  Show all
                </button>
              )
            }
            bodyClassName="p-0"
          >
            <Table>
              <thead>
                <tr>
                  <Th>Product</Th>
                  <Th>Trend</Th>
                  <Th align="right">Last 28 d</Th>
                  <Th align="right">vs prior 28 d</Th>
                  <Th align="right">Last 91 d</Th>
                  <Th align="right">vs last year</Th>
                  <Th align="right">Weekly slope</Th>
                  <Th align="right">Next 90 d</Th>
                  <Th align="right">vs last year</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.product_id} className={cx(String(p.product_id) === s.product && "bg-accent-soft/50")}>
                    <Td>
                      <Link href={`/products/${p.product_id}`} className="font-medium hover:text-accent hover:underline">
                        {p.name}
                      </Link>
                      <span className="block text-[11.5px] text-ink-3">{p.category}</span>
                    </Td>
                    <Td>
                      <Badge tone={TREND_TONE[p.trend]}>{TREND_LABEL[p.trend]}</Badge>
                    </Td>
                    <Td align="right" className="num">
                      {num(p.last_28)}
                    </Td>
                    <Td align="right">
                      <Delta value={p.momentum_28_pct} />
                    </Td>
                    <Td align="right" className="num">
                      {num(p.last_91)}
                    </Td>
                    <Td align="right">
                      <Delta value={p.yoy_91_pct} />
                    </Td>
                    <Td align="right" className="num text-ink-2">
                      {p.weekly_slope_units > 0 ? "+" : ""}
                      {p.weekly_slope_units.toFixed(2)}/wk
                    </Td>
                    <Td align="right" className="num font-medium">
                      {num(p.forecast_90)}
                    </Td>
                    <Td align="right">
                      <Delta value={p.forecast_vs_last_year_pct} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
              {data.note} Weekly slope is the least-squares change in weekly units per week over the last year.
            </p>
          </Panel>
        </div>
      )}
    </>
  );
}
