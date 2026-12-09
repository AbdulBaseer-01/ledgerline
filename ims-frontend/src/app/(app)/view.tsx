"use client";

import { ArrowRight, TriangleAlert } from "lucide-react";
import { InsightIcon } from "@/components/insight-icon";
import Link from "next/link";
import { useState } from "react";
import { Area, Bar, BarChart, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApp } from "@/components/app-context";
import { ACTUAL, AXIS_TICK, FORECAST, Legend, SERIES, TooltipBox } from "@/components/charts";
import { usePageTitle } from "@/components/page-title";
import {
  Delta,
  EmptyState,
  ErrorState,
  Input,
  PageHeader,
  Panel,
  Segmented,
  Skeleton,
  STATUS_COLORS,
  STATUS_LABELS,
  StatusBadge,
  Table,
  Td,
  Th,
  cx,
} from "@/components/ui";
import { addDays, change, compactNum, date, money, monthLabel, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Insight, Recommendation, StockStatus } from "@/lib/types";

interface Dashboard {
  business_date: string;
  start: string;
  end: string;
  kpis: Record<string, number>;
  trend: { week: string; actual?: number; forecast?: number; lo80?: number; hi80?: number }[];
  monthly: { month: string; units: number; revenue: number }[];
  by_category: { category: string; units: number; revenue: number; share: number }[];
  top_products: { product_id: number; name: string; units: number; revenue: number }[];
  health: { status: StockStatus; count: number }[];
  at_risk: Recommendation[];
  recommendations: Recommendation[];
  insights: Insight[];
  forecast_run: { id: number; origin_date: string; model_version: string | null } | null;
}

type Range = "90" | "180" | "365" | "custom";

export default function DashboardView() {
  usePageTitle("Dashboard");
  const { settings } = useApp();
  const end = addDays(settings.business_date, -1);
  const [range, setRange] = useState<Range>("365");
  const [custom, setCustom] = useState({ start: addDays(end, -29), end });
  const q = range === "custom" ? custom : { start: addDays(end, -Number(range) + 1), end };
  const invalid = q.start > q.end;
  const { data, error, loading, reload } = useApi<Dashboard>(invalid ? null : "/dashboard", q);

  return (
    <>
      <PageHeader
        title="Dashboard"
        description={
          <>
            Sales history through {date(end, "long")}; forecasts start {date(settings.business_date, "long")}.
          </>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Segmented
              label="Sales period"
              value={range}
              onChange={setRange}
              options={[
                { value: "90", label: "90 days" },
                { value: "180", label: "6 months" },
                { value: "365", label: "12 months" },
                { value: "custom", label: "Custom" },
              ]}
            />
            {range === "custom" && (
              <div className="flex items-center gap-1.5">
                <Input type="date" aria-label="Start date" value={custom.start} max={end} onChange={(e) => setCustom((c) => ({ ...c, start: e.target.value }))} className="w-[150px]" />
                <span className="text-ink-3">–</span>
                <Input type="date" aria-label="End date" value={custom.end} max={end} onChange={(e) => setCustom((c) => ({ ...c, end: e.target.value }))} className="w-[150px]" />
              </div>
            )}
          </div>
        }
      />
      {invalid && <p className="mb-4 text-[13px] text-crit-ink">Start date must be on or before the end date.</p>}
      {error ? (
        <Panel>
          <ErrorState message={error} onRetry={reload} />
        </Panel>
      ) : !data ? (
        <DashboardSkeleton />
      ) : (
        <div className={cx("space-y-4 transition-opacity", loading && "opacity-60")}>
          <KpiStrip d={data} />
          <div className="grid gap-4 xl:grid-cols-3">
            <TrendPanel d={data} />
            <HealthPanel d={data} />
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <RiskPanel rows={data.at_risk} />
            <InsightsPanel items={data.insights} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
            <MonthlyPanel d={data} />
            <CategoryPanel d={data} />
            <TopProductsPanel d={data} />
          </div>
          <RecommendationsPanel d={data} />
        </div>
      )}
    </>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-[92px] w-full rounded-lg" />
      <div className="grid gap-4 xl:grid-cols-3">
        <Skeleton className="h-[340px] rounded-lg xl:col-span-2" />
        <Skeleton className="h-[340px] rounded-lg" />
      </div>
    </div>
  );
}

function Kpi({ label, value, sub, alert }: { label: string; value: string; sub?: React.ReactNode; alert?: "crit" | "warn" }) {
  return (
    <div className="min-w-0 px-4 py-3.5">
      <p className="flex items-center gap-1 text-[12px] text-ink-3">
        {alert && <TriangleAlert className={cx("size-3.5", alert === "crit" ? "text-crit" : "text-warn")} aria-hidden />}
        {label}
      </p>
      <p className="num mt-1 truncate text-[21px] font-semibold tracking-[-0.02em] text-ink">{value}</p>
      {sub && <div className="mt-0.5 truncate text-[12px] text-ink-3">{sub}</div>}
    </div>
  );
}

function KpiStrip({ d }: { d: Dashboard }) {
  const k = d.kpis;
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3 xl:grid-cols-6 [&>*]:bg-surface">
      <Kpi label="Active products" value={num(k.total_products)} sub={`${compactNum(k.stock_units)} units in stock`} />
      <Kpi label="Inventory value (cost)" value={money(k.inventory_value, { compact: true })} sub={`${money(k.inventory_retail_value, { compact: true })} at retail`} />
      <Kpi
        label="Sales in period"
        value={money(k.sales_revenue, { compact: true })}
        sub={
          <span className="flex items-center gap-1.5">
            <Delta value={change(k.sales_revenue, k.prev_sales_revenue)} /> vs prior period
          </span>
        }
      />
      <Kpi
        label="Forecast, next 30 days"
        value={`${compactNum(k.forecast_30d_units)} units`}
        sub={
          <span className="flex items-center gap-1.5">
            <Delta value={change(k.forecast_30d_units, k.last_30d_units)} /> vs last 30 days
          </span>
        }
      />
      <Kpi label="Critical stock alerts" value={num(k.critical)} sub="product-locations at risk" alert={k.critical ? "crit" : undefined} />
      <Kpi label="To reorder" value={num(k.to_order_lines)} sub={`${money(k.to_order_cost, { compact: true })} recommended`} alert={k.low ? "warn" : undefined} />
    </div>
  );
}

function TrendPanel({ d }: { d: Dashboard }) {
  const data = d.trend;
  const origin = d.forecast_run?.origin_date;
  return (
    <Panel
      className="xl:col-span-2"
      title="Historical vs forecast demand"
      subtitle={`Weekly units, all products and locations. Forecast from model ${d.forecast_run?.model_version ?? "—"}.`}
      actions={
        <Link href="/forecasting" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-accent hover:underline">
          Explore <ArrowRight className="size-3.5" />
        </Link>
      }
    >
      <Legend
        items={[
          { label: "Actual", color: ACTUAL },
          { label: "Forecast", color: FORECAST, kind: "dash" },
          { label: "80% interval", color: FORECAST, kind: "band" },
        ]}
      />
      <div className="mt-2 h-[260px]">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="week" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={36} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
            <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const p = payload[0].payload as Dashboard["trend"][number];
                return (
                  <TooltipBox
                    title={`Week of ${date(p.week, "long")}`}
                    rows={[
                      ...(p.actual !== undefined ? [{ name: "Actual", value: num(p.actual), color: ACTUAL }] : []),
                      ...(p.forecast !== undefined ? [{ name: "Forecast", value: num(p.forecast), color: FORECAST, dashed: true }] : []),
                      ...(p.lo80 !== undefined ? [{ name: "80% interval", value: `${compactNum(p.lo80)}–${compactNum(p.hi80)}` }] : []),
                    ]}
                  />
                );
              }}
            />
            <Area dataKey={(r: Dashboard["trend"][number]) => (r.lo80 !== undefined ? [r.lo80, r.hi80] : null)} stroke="none" fill={FORECAST} fillOpacity={0.14} isAnimationActive={false} />
            <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls={false} />
            <Line dataKey="forecast" stroke={FORECAST} strokeWidth={2} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      {origin && <p className="mt-2 text-[11.5px] text-ink-3">Weeks before {date(origin, "long")} are observed sales; later weeks are model predictions, not guarantees.</p>}
    </Panel>
  );
}

function HealthPanel({ d }: { d: Dashboard }) {
  const total = d.health.reduce((s, h) => s + h.count, 0) || 1;
  return (
    <Panel title="Inventory health" subtitle="Product-locations by stock status">
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded" role="img" aria-label="Inventory health distribution">
        {d.health.map((h) =>
          h.count ? <div key={h.status} style={{ width: `${(100 * h.count) / total}%`, background: STATUS_COLORS[h.status] }} title={`${STATUS_LABELS[h.status]}: ${h.count}`} /> : null,
        )}
      </div>
      <ul className="mt-4 divide-y divide-line/70">
        {d.health.map((h) => (
          <li key={h.status}>
            <Link href={`/inventory?status=${h.status}`} className="flex items-center justify-between py-2.5 hover:bg-paper">
              <StatusBadge status={h.status} />
              <span className="flex items-baseline gap-2">
                <span className="num text-[15px] font-semibold">{num(h.count)}</span>
                <span className="num w-12 text-right text-[12px] text-ink-3">{((100 * h.count) / total).toFixed(1)}%</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <div className="mt-3 grid grid-cols-2 gap-3 border-t border-line pt-3 text-[12px]">
        <div>
          <p className="text-ink-3">Excess stock value</p>
          <p className="num mt-0.5 text-[14px] font-semibold">{money(d.kpis.excess_value, { compact: true })}</p>
        </div>
        <div>
          <p className="text-ink-3">Recommended orders</p>
          <p className="num mt-0.5 text-[14px] font-semibold">{money(d.kpis.to_order_cost, { compact: true })}</p>
        </div>
      </div>
    </Panel>
  );
}

function RiskPanel({ rows }: { rows: Recommendation[] }) {
  return (
    <Panel
      className="xl:col-span-2"
      title="Products at stockout risk"
      subtitle="Sorted by projected days until stock runs out"
      bodyClassName="p-0"
      actions={
        <Link href="/replenishment?status=critical,low" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-accent hover:underline">
          All recommendations <ArrowRight className="size-3.5" />
        </Link>
      }
    >
      {rows.length === 0 ? (
        <EmptyState title="No products at risk" message="Every product-location has stock above its reorder point." />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Product</Th>
              <Th>Location</Th>
              <Th align="right">On hand</Th>
              <Th align="right">Daily demand</Th>
              <Th align="right">Stockout</Th>
              <Th>Status</Th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.product_id}-${r.warehouse_id}`} className="hover:bg-paper">
                <Td>
                  <Link href={`/products/${r.product_id}`} className="font-medium hover:underline">
                    {r.product_name}
                  </Link>
                  <span className="num block text-[11.5px] text-ink-3">{r.sku}</span>
                </Td>
                <Td className="text-ink-2">{r.warehouse_name}</Td>
                <Td align="right" className="num">
                  {num(r.on_hand)}
                </Td>
                <Td align="right" className="num">
                  {num(r.avg_daily_demand, 1)}
                </Td>
                <Td align="right" className="num whitespace-nowrap">
                  {r.days_to_stockout === null ? "—" : r.days_to_stockout === 0 ? "Out now" : `${r.days_to_stockout}d · ${date(r.stockout_date)}`}
                </Td>
                <Td>
                  <StatusBadge status={r.status} />
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

function InsightsPanel({ items }: { items: Insight[] }) {
  return (
    <Panel title="Insights" subtitle="Generated from current forecasts, stock and sales history" bodyClassName="p-0">
      {items.length === 0 ? (
        <EmptyState title="No insights right now" />
      ) : (
        <ul className="divide-y divide-line/70">
          {items.map((i, k) => (
            <li key={k} className="flex gap-2.5 px-4 py-3">
              <span className="mt-0.5">
                <InsightIcon kind={i.kind} />
              </span>
              <div className="min-w-0">
                <p className="text-[13px] font-medium">
                  {i.product_id ? (
                    <Link href={`/products/${i.product_id}`} className="hover:underline">
                      {i.title}
                    </Link>
                  ) : (
                    i.title
                  )}
                </p>
                <p className="mt-0.5 text-[12.5px] leading-snug text-ink-3">{i.message}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function MonthlyPanel({ d }: { d: Dashboard }) {
  return (
    <Panel title="Monthly demand" subtitle="Units sold per month in the selected period">
      {d.monthly.length === 0 ? (
        <EmptyState title="No sales in this period" />
      ) : (
        <div className="h-[220px]">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={d.monthly} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="month" tick={AXIS_TICK} tickFormatter={monthLabel} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} minTickGap={8} />
              <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
              <Tooltip
                cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
                content={({ active, payload }) =>
                  active && payload?.length ? (
                    <TooltipBox
                      title={monthLabel(String(payload[0].payload.month))}
                      rows={[
                        { name: "Units", value: num(payload[0].payload.units) },
                        { name: "Revenue", value: money(payload[0].payload.revenue, { compact: true }) },
                      ]}
                    />
                  ) : null
                }
              />
              <Bar dataKey="units" fill={SERIES[0]} radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}

function HBarList({ rows }: { rows: { key: string | number; label: React.ReactNode; value: number; display: string; sub?: string }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => (
        <li key={r.key}>
          <div className="flex items-baseline justify-between gap-3 text-[12.5px]">
            <span className="truncate text-ink">{r.label}</span>
            <span className="num shrink-0 font-medium">
              {r.display}
              {r.sub && <span className="ml-1.5 font-normal text-ink-3">{r.sub}</span>}
            </span>
          </div>
          <div className="mt-1 h-1.5 rounded-full bg-sunken">
            <div className="h-1.5 rounded-full" style={{ width: `${(100 * r.value) / max}%`, background: SERIES[0] }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function CategoryPanel({ d }: { d: Dashboard }) {
  return (
    <Panel title="Sales by category" subtitle="Revenue share in the selected period">
      {d.by_category.length === 0 ? (
        <EmptyState title="No sales in this period" />
      ) : (
        <HBarList rows={d.by_category.map((c) => ({ key: c.category, label: c.category, value: c.revenue, display: money(c.revenue, { compact: true }), sub: `${c.share}%` }))} />
      )}
    </Panel>
  );
}

function TopProductsPanel({ d }: { d: Dashboard }) {
  return (
    <Panel title="Top-selling products" subtitle="By revenue in the selected period">
      {d.top_products.length === 0 ? (
        <EmptyState title="No sales in this period" />
      ) : (
        <HBarList
          rows={d.top_products.map((p) => ({
            key: p.product_id,
            label: (
              <Link href={`/products/${p.product_id}`} className="hover:underline">
                {p.name}
              </Link>
            ),
            value: p.revenue,
            display: money(p.revenue, { compact: true }),
            sub: `${compactNum(p.units)} u`,
          }))}
        />
      )}
    </Panel>
  );
}

function RecommendationsPanel({ d }: { d: Dashboard }) {
  return (
    <Panel
      title="Replenishment recommendations"
      subtitle="Largest recommended orders based on forecast demand during lead time"
      bodyClassName="p-0"
      actions={
        <Link href="/replenishment?actionable=1" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-accent hover:underline">
          Review and order <ArrowRight className="size-3.5" />
        </Link>
      }
    >
      {d.recommendations.length === 0 ? (
        <EmptyState title="Nothing to order" message="All inventory positions are above their reorder points." />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Product</Th>
              <Th>Location</Th>
              <Th>Supplier</Th>
              <Th align="right">Position</Th>
              <Th align="right">Reorder point</Th>
              <Th align="right">Order qty</Th>
              <Th align="right">Cost</Th>
            </tr>
          </thead>
          <tbody>
            {d.recommendations.map((r) => (
              <tr key={`${r.product_id}-${r.warehouse_id}`} className="hover:bg-paper">
                <Td>
                  <Link href={`/products/${r.product_id}`} className="font-medium hover:underline">
                    {r.product_name}
                  </Link>
                </Td>
                <Td className="text-ink-2">{r.warehouse_name}</Td>
                <Td className="text-ink-2">{r.supplier_name ?? "—"}</Td>
                <Td align="right" className="num">
                  {num(r.inventory_position)}
                </Td>
                <Td align="right" className="num">
                  {num(r.reorder_point)}
                </Td>
                <Td align="right" className="num font-semibold">
                  {num(r.recommended_qty)}
                </Td>
                <Td align="right" className="num">
                  {money(r.recommended_cost)}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

