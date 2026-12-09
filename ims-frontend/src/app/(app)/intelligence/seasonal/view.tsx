"use client";

import Link from "next/link";
import { Bar, BarChart, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ACTUAL, AXIS_TICK, LAST_YEAR, Legend, TooltipBox } from "@/components/charts";
import { ENGINE_COLOR, EngineError, ModelStrip } from "@/components/engines";
import { usePageTitle } from "@/components/page-title";
import { ScopeFilters, useScope } from "@/components/scope";
import { cx, Delta, LoadingBlock, PageHeader, Panel, Table, Td, Th } from "@/components/ui";
import { compactNum, date, monthLabel, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { SeasonalIntel } from "@/lib/types";

const FC = ENGINE_COLOR.seasonal;

export default function SeasonalView() {
  usePageTitle("Seasonal intelligence");
  const s = useScope();
  const { data, error, loading, reload } = useApi<SeasonalIntel>("/intelligence/seasonal", { product_id: s.product, warehouse_id: s.location });

  return (
    <>
      <PageHeader
        title="Seasonal intelligence"
        description="Weekly, monthly and holiday patterns in past sales, and what Engine 01 (Seasonal) expects over the next 90 days compared with the same days last year."
      />
      <ScopeFilters s={s} showHorizon={false} />
      {error ? (
        <EngineError error={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={10} />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <ModelStrip model={data.model} businessDate={date(data.business_date, "long")} />

          <Panel title={`Next 90 days vs the same days last year: ${s.scope}`} subtitle="Last 90 days of actual sales, then the seasonal engine's daily forecast">
            <Legend
              items={[
                { label: "Actual", color: ACTUAL },
                { label: "Seasonal engine forecast", color: FC },
                { label: "Same day last year", color: LAST_YEAR, kind: "dash" },
              ]}
            />
            <div className="mt-2 h-[280px]">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={data.series} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={40} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
                  <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
                  <ReferenceLine x={data.business_date} stroke="#9a9da5" strokeDasharray="2 3" />
                  <Tooltip
                    cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const p = payload[0].payload as SeasonalIntel["series"][number];
                      const rows =
                        p.actual !== undefined
                          ? [{ name: "Actual", value: num(p.actual), color: ACTUAL }]
                          : [
                              { name: "Forecast", value: num(p.forecast, 1), color: FC },
                              { name: "Last year", value: num(p.last_year), color: LAST_YEAR, dashed: true },
                            ];
                      return <TooltipBox title={date(p.date, "long")} rows={rows} />;
                    }}
                  />
                  <Line dataKey="last_year" stroke={LAST_YEAR} strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                  <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2} dot={false} isAnimationActive={false} />
                  <Line dataKey="forecast" stroke={FC} strokeWidth={2} dot={false} isAnimationActive={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </Panel>

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <IndexPanel
              title="Day-of-week pattern"
              subtitle={`Average daily sales per weekday ÷ overall average, ${date(data.history_window.start, "month")} – ${date(data.history_window.end, "month")}`}
              data={data.weekday.map((d) => ({ label: d.day, index: d.index }))}
            />
            <IndexPanel
              title="Month-of-year pattern"
              subtitle={
                data.history_window.full_years.length
                  ? `Each full year (${data.history_window.full_years.join(", ")}) normalised by its own average, then averaged`
                  : "Needs at least one full year of history"
              }
              data={data.months.map((m) => ({ label: m.month, index: m.index }))}
            />
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_2fr]">
            <Panel title="Holidays">
              {data.holiday.holiday_index == null ? (
                <p className="text-[13px] text-ink-3">No holidays in the history window.</p>
              ) : (
                <>
                  <p className="num text-[28px] font-semibold text-ink">{data.holiday.holiday_index.toFixed(2)}×</p>
                  <p className="mt-1 text-[13px] text-ink-2">
                    Sales on the {data.holiday.holiday_days} holiday days were {Math.abs((data.holiday.holiday_index - 1) * 100).toFixed(0)}%{" "}
                    {data.holiday.holiday_index >= 1 ? "above" : "below"} an average day.
                  </p>
                </>
              )}
              <p className="mt-3 text-[12px] text-ink-3">{data.holiday.note}</p>
            </Panel>
            <Panel title="Monthly outlook" subtitle="Forecast per calendar month vs the same month last year (scaled to the days covered)" bodyClassName="p-0">
              <Table>
                <thead>
                  <tr>
                    <Th>Month</Th>
                    <Th align="right">Days</Th>
                    <Th align="right">Forecast</Th>
                    <Th align="right">Last year</Th>
                    <Th align="right">Change</Th>
                  </tr>
                </thead>
                <tbody>
                  {data.outlook.map((o) => (
                    <tr key={o.month}>
                      <Td>{monthLabel(o.month)}</Td>
                      <Td align="right" className="num text-ink-3">
                        {o.days}
                      </Td>
                      <Td align="right" className="num font-medium">
                        {num(o.forecast)}
                      </Td>
                      <Td align="right" className="num">
                        {num(o.last_year)}
                      </Td>
                      <Td align="right">
                        <Delta value={o.change_vs_last_year_pct} />
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Panel>
          </div>

          <Panel
            className="mt-4"
            title="Products: seasonal outlook"
            subtitle={`${s.locationName ?? "All locations"}. Sorted by the change of the next 30 days against the last 30 days`}
            bodyClassName="p-0"
          >
            <Table>
              <thead>
                <tr>
                  <Th>Product</Th>
                  <Th align="right">Last 30 d</Th>
                  <Th align="right">Next 30 d</Th>
                  <Th align="right">vs last 30 d</Th>
                  <Th align="right">Next 90 d</Th>
                  <Th align="right">Same 90 d last year</Th>
                  <Th align="right">vs last year</Th>
                  <Th>Peak / low month</Th>
                  <Th align="right">Peak ÷ low</Th>
                </tr>
              </thead>
              <tbody>
                {data.products.map((p) => (
                  <tr key={p.product_id} className={cx(String(p.product_id) === s.product && "bg-accent-soft/50")}>
                    <Td>
                      <Link href={`/products/${p.product_id}`} className="font-medium hover:text-accent hover:underline">
                        {p.name}
                      </Link>
                      <span className="block text-[11.5px] text-ink-3">{p.category}</span>
                    </Td>
                    <Td align="right" className="num">
                      {num(p.last_30)}
                    </Td>
                    <Td align="right" className="num font-medium">
                      {num(p.forecast_30)}
                    </Td>
                    <Td align="right">
                      <Delta value={p.change_vs_last_30_pct} />
                    </Td>
                    <Td align="right" className="num font-medium">
                      {num(p.forecast_90)}
                    </Td>
                    <Td align="right" className="num">
                      {num(p.last_year_90)}
                    </Td>
                    <Td align="right">
                      <Delta value={p.change_vs_last_year_pct} />
                    </Td>
                    <Td className="whitespace-nowrap text-ink-2">
                      {p.peak_month ?? "—"} / {p.low_month ?? "—"}
                    </Td>
                    <Td align="right" className="num">
                      {p.seasonality_strength != null ? `${p.seasonality_strength.toFixed(2)}×` : "—"}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Panel>
        </div>
      )}
    </>
  );
}

function IndexPanel({ title, subtitle, data }: { title: string; subtitle: string; data: { label: string; index: number | null }[] }) {
  return (
    <Panel title={title} subtitle={subtitle}>
      <div className="h-[200px]">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="label" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
            <YAxis tick={AXIS_TICK} width={36} tickLine={false} axisLine={false} domain={[0, "auto"]} tickFormatter={(v) => `${v}×`} />
            <ReferenceLine y={1} stroke="#9a9da5" strokeDasharray="2 3" />
            <Tooltip
              cursor={{ fill: "rgba(0,0,0,0.04)" }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const p = payload[0].payload as { label: string; index: number | null };
                return (
                  <TooltipBox
                    title={p.label}
                    rows={[{ name: "Index", value: p.index == null ? "—" : `${p.index.toFixed(2)}×`, color: FC }]}
                    footer={p.index == null ? undefined : `${p.index >= 1 ? "+" : ""}${((p.index - 1) * 100).toFixed(0)}% vs an average day`}
                  />
                );
              }}
            />
            <Bar dataKey="index" fill={FC} radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="mt-2 text-[12px] text-ink-3">1.00× is an average day; bars above it sell more than average.</p>
    </Panel>
  );
}
