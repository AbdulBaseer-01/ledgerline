"use client";

import { Plus, X } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApp } from "@/components/app-context";
import { AXIS_TICK, Legend, SERIES, TooltipBox } from "@/components/charts";
import { useRefData } from "@/components/forms";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  cx,
  Delta,
  EmptyState,
  ErrorState,
  Input,
  LoadingBlock,
  PageHeader,
  Panel,
  Segmented,
  Select,
  Table,
  Tabs,
  Td,
  Th,
} from "@/components/ui";
import { addDays, change, compactNum, date, money, num, titleCase } from "@/lib/format";
import { useApi } from "@/lib/hooks";

interface Overview {
  start: string;
  end: string;
  totals: { units: number; revenue: number; prev_units: number; prev_revenue: number; days: number };
  monthly: { month: string; units: number; revenue: number }[];
  weekly: { week: string; units: number }[];
  by_category: { category: string; units: number; revenue: number; share: number }[];
  weekday: { weekday: string; index: number; avg_units: number }[];
  seasonality: { month: string; index: number }[];
  yearly: { year: number; units: number; days: number; partial: boolean; avg_daily: number }[];
}

interface ProductStat {
  product_id: number;
  sku: string;
  name: string;
  category: string;
  price: number;
  units_window: number;
  avg_daily: number;
  growth_30: number | null;
  vs_prior_quarter: number | null;
  yoy: number | null;
  cv: number | null;
  seasonal_amplitude: number | null;
  peak_month: number | null;
  low_month: number | null;
  spikes_365: number;
  revenue_window: number;
  abc: "A" | "B" | "C";
  rank: number;
  velocity: "fast" | "medium" | "slow";
  seasonal: boolean;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
type Range = "90" | "180" | "365" | "730" | "custom";
type View = "top" | "growing" | "declining" | "seasonal" | "volatile";

export default function AnalyticsView() {
  usePageTitle("Analytics");
  const { settings } = useApp();
  const { warehouses } = useRefData();
  const lastDay = addDays(settings.business_date, -1);
  const [range, setRange] = useState<Range>("365");
  const [customStart, setCustomStart] = useState(addDays(lastDay, -89));
  const [customEnd, setCustomEnd] = useState(lastDay);
  const [location, setLocation] = useState("");
  const customValid = range !== "custom" || (customStart && customEnd && customStart <= customEnd);
  const start = range === "custom" ? customStart : addDays(lastDay, -Number(range) + 1);
  const end = range === "custom" ? customEnd : lastDay;
  const { data, error, loading, reload } = useApi<Overview>(customValid ? "/analytics/overview" : null, { start, end, warehouse_id: location });
  const t = data?.totals;

  return (
    <>
      <PageHeader
        title="Analytics"
        description={`Sales trends, seasonality and product performance. History runs to ${date(lastDay, "long")}, the day before the business date.`}
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Segmented
          label="Date range"
          value={range}
          onChange={setRange}
          options={[
            { value: "90", label: "90 days" },
            { value: "180", label: "6 months" },
            { value: "365", label: "12 months" },
            { value: "730", label: "2 years" },
            { value: "custom", label: "Custom" },
          ]}
        />
        {range === "custom" && (
          <span className="flex items-center gap-1.5 text-[13px] text-ink-3">
            <Input type="date" aria-label="Start date" value={customStart} max={customEnd} onChange={(e) => setCustomStart(e.target.value)} className="w-38" />
            to
            <Input type="date" aria-label="End date" value={customEnd} min={customStart} max={lastDay} onChange={(e) => setCustomEnd(e.target.value)} className="w-38" />
          </span>
        )}
        <Select aria-label="Location" value={location} onChange={(e) => setLocation(e.target.value)} className="w-44">
          <option value="">All locations</option>
          {warehouses.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </Select>
        {!customValid && <span className="text-[12.5px] text-crit-ink">Start date must be on or before the end date.</span>}
      </div>

      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4 [&>*]:bg-surface">
            <Kpi label="Units sold" value={t ? num(t.units) : "—"} delta={t ? change(t.units, t.prev_units) : null} />
            <Kpi label="Revenue at list price" value={t ? money(t.revenue, { compact: true }) : "—"} delta={t ? change(t.revenue, t.prev_revenue) : null} />
            <Kpi label="Average units per day" value={t ? num(t.units / t.days) : "—"} delta={t ? change(t.units, t.prev_units) : null} />
            <div className="px-4 py-3.5">
              <p className="text-[12px] text-ink-3">Period</p>
              <p className="num mt-1 text-[15px] font-semibold">{data ? `${date(data.start, "long")} – ${date(data.end, "long")}` : "—"}</p>
              <p className="text-[12px] text-ink-3">{t ? `${num(t.days)} days, compared with the ${num(t.days)} days before` : ""}</p>
            </div>
          </div>
          <p className="mt-2 text-[12px] text-ink-3">
            Unit sales come from the source dataset; revenue is units × the demo catalogue list price, because the dataset has no prices.
          </p>

          <div className={cx("mt-4 grid gap-4 xl:grid-cols-3", loading && "opacity-60")}>
            <Panel className="xl:col-span-2" title="Weekly units sold" subtitle="Whole weeks starting Monday; partial weeks at the edges are marked">
              {!data ? <LoadingBlock rows={8} /> : <WeeklyChart data={data.weekly} start={data.start} end={data.end} />}
            </Panel>
            <Panel title="Sales by category" subtitle="Share of revenue in the period" bodyClassName="p-0">
              {!data ? (
                <LoadingBlock rows={8} className="p-4" />
              ) : (
                <ul className="divide-y divide-line/70">
                  {data.by_category.map((c) => (
                    <li key={c.category} className="px-4 py-2.5">
                      <div className="flex items-baseline justify-between gap-2 text-[13px]">
                        <span className="font-medium">{c.category}</span>
                        <span className="num text-ink-2">
                          {money(c.revenue, { compact: true })} · {c.share.toFixed(1)}%
                        </span>
                      </div>
                      <div className="mt-1.5 h-1.5 rounded-full bg-sunken">
                        <div className="h-1.5 rounded-full" style={{ width: `${Math.max(c.share, 1)}%`, background: SERIES[0] }} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <div className={cx("mt-4 grid gap-4 lg:grid-cols-3", loading && "opacity-60")}>
            <Panel title="Day of week" subtitle="Average units per weekday in the period; 1.0 = average day">
              {!data ? <LoadingBlock rows={6} /> : <IndexBars data={data.weekday.map((w) => ({ label: w.weekday, index: w.index, extra: `${num(w.avg_units)} units/day` }))} />}
            </Panel>
            <Panel title="Seasonality" subtitle="Month index over all full years, each year normalised to remove growth">
              {!data ? (
                <LoadingBlock rows={6} />
              ) : data.seasonality.length === 0 ? (
                <EmptyState title="Not enough history" message="A full calendar year of sales is needed." />
              ) : (
                <IndexBars data={data.seasonality.map((m) => ({ label: m.month, index: m.index }))} />
              )}
            </Panel>
            <Panel title="Year over year" subtitle="Average units per day by calendar year (all history)">
              {!data ? <LoadingBlock rows={6} /> : <YearlyChart data={data.yearly} />}
            </Panel>
          </div>
        </>
      )}

      <ProductPerformance />
      <Comparison start={start} end={end} enabled={!!customValid} />
    </>
  );
}

function Kpi({ label, value, delta }: { label: string; value: string; delta: number | null }) {
  return (
    <div className="px-4 py-3.5">
      <p className="text-[12px] text-ink-3">{label}</p>
      <p className="num mt-1 text-[20px] font-semibold tracking-[-0.01em]">{value}</p>
      <p className="flex items-center gap-1 text-[12px] text-ink-3">
        <Delta value={delta} /> vs previous period
      </p>
    </div>
  );
}

function WeeklyChart({ data, start, end }: { data: { week: string; units: number }[]; start: string; end: string }) {
  // a week bucket is partial when it starts before the range or ends after it
  const points = data.map((w) => ({ ...w, partial: w.week < start || addDays(w.week, 6) > end }));
  if (points.length === 0) return <EmptyState title="No sales in this period" />;
  return (
    <div className="h-[280px] xl:h-[340px]">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={points} margin={{ top: 8, right: 4, bottom: 0, left: 0 }} barCategoryGap={1}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="week" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={36} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
          <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
          <Tooltip
            cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const p = payload[0].payload as (typeof points)[number];
              return (
                <TooltipBox
                  title={`Week of ${date(p.week, "long")}`}
                  rows={[{ name: "Units", value: num(p.units), color: SERIES[0] }]}
                  footer={p.partial ? "Partial week: only days inside the range are counted" : undefined}
                />
              );
            }}
          />
          <Bar dataKey="units" radius={[2, 2, 0, 0]} isAnimationActive={false}>
            {points.map((p) => (
              <Cell key={p.week} fill={SERIES[0]} fillOpacity={p.partial ? 0.35 : 1} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function IndexBars({ data }: { data: { label: string; index: number; extra?: string }[] }) {
  return (
    <div className="h-[200px]">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="label" tick={AXIS_TICK} tickLine={false} interval={0} axisLine={{ stroke: "#d3d0c8" }} />
          <YAxis tick={AXIS_TICK} width={32} tickLine={false} axisLine={false} domain={[0, "auto"]} />
          <ReferenceLine y={1} stroke="#9a9da5" strokeDasharray="3 3" />
          <Tooltip
            cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const p = payload[0].payload as (typeof data)[number];
              return (
                <TooltipBox
                  title={p.label}
                  rows={[
                    { name: "Index", value: p.index.toFixed(2), color: SERIES[0] },
                    ...(p.extra ? [{ name: "Average", value: p.extra }] : []),
                  ]}
                />
              );
            }}
          />
          <Bar dataKey="index" fill={SERIES[0]} radius={[2, 2, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function YearlyChart({ data }: { data: Overview["yearly"] }) {
  const full = data.filter((y) => !y.partial);
  const partial = data.filter((y) => y.partial);
  if (full.length === 0) return <EmptyState title="No complete years yet" />;
  const growth = full.length > 1 ? change(full[full.length - 1].avg_daily, full[full.length - 2].avg_daily) : null;
  return (
    <>
      <div className="h-[170px]">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={full} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="year" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
            <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={40} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const p = payload[0].payload as Overview["yearly"][number];
                return (
                  <TooltipBox
                    title={String(p.year)}
                    rows={[
                      { name: "Units per day", value: num(p.avg_daily), color: SERIES[0] },
                      { name: "Total units", value: num(p.units) },
                    ]}
                  />
                );
              }}
            />
            <Bar dataKey="avg_daily" fill={SERIES[0]} radius={[2, 2, 0, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="mt-2 text-[12px] text-ink-3">
        {growth !== null && (
          <>
            {full[full.length - 1].year} vs {full[full.length - 2].year}: <Delta value={growth} />.{" "}
          </>
        )}
        {partial.length > 0 && `${partial.map((p) => `${p.year} (${p.days} day${p.days === 1 ? "" : "s"} so far)`).join(", ")} not shown: incomplete.`}
      </p>
    </>
  );
}

const VIEWS: { value: View; label: string }[] = [
  { value: "top", label: "Top sellers" },
  { value: "growing", label: "Growing" },
  { value: "declining", label: "Declining" },
  { value: "seasonal", label: "Most seasonal" },
  { value: "volatile", label: "Most volatile" },
];

function ProductPerformance() {
  const [windowDays, setWindowDays] = useState(90);
  const [view, setView] = useState<View>("top");
  const { data, error, reload, loading } = useApi<{ window_days: number; items: ProductStat[] }>("/analytics/products", { window_days: windowDays });
  const rows = useMemo(() => {
    const items = [...(data?.items ?? [])];
    const by = (f: (r: ProductStat) => number | null, desc = true) =>
      items.filter((r) => f(r) !== null).sort((a, b) => (desc ? f(b)! - f(a)! : f(a)! - f(b)!));
    switch (view) {
      case "growing":
        return by((r) => r.vs_prior_quarter).filter((r) => (r.vs_prior_quarter ?? 0) > 0);
      case "declining":
        return by((r) => r.vs_prior_quarter, false).filter((r) => (r.vs_prior_quarter ?? 0) < 0);
      case "seasonal":
        return by((r) => r.seasonal_amplitude);
      case "volatile":
        return by((r) => r.cv);
      default:
        return items;
    }
  }, [data, view]);
  const explain: Record<View, string> = {
    top: "Ranked by revenue at list price in the window. A = top 80% of revenue, B = next 15%, C = the rest.",
    growing: "Last 30 days' daily rate compared with the 90 days before them.",
    declining: "Last 30 days' daily rate compared with the 90 days before them.",
    seasonal: "Swing between the strongest and weakest month, as a share of an average month.",
    volatile: "Coefficient of variation of daily units in the window: higher means less predictable demand.",
  };
  return (
    <Panel
      className="mt-4"
      title="Product performance"
      subtitle={explain[view]}
      actions={
        <Segmented
          label="Window"
          value={windowDays}
          onChange={setWindowDays}
          options={[
            { value: 30, label: "30 days" },
            { value: 90, label: "90 days" },
            { value: 365, label: "365 days" },
          ]}
        />
      }
      bodyClassName="p-0"
    >
      <div className="px-3">
        <Tabs value={view} onChange={setView} tabs={VIEWS} />
      </div>
      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={10} className="p-4" />
      ) : rows.length === 0 ? (
        <EmptyState title="No products in this view" />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <Table className="max-h-[520px] overflow-y-auto">
            <thead>
              <tr>
                <Th>Product</Th>
                <Th>Class</Th>
                <Th align="right">Units ({data.window_days}d)</Th>
                <Th align="right">Revenue</Th>
                <Th align="right">Per day</Th>
                <Th align="right">30d vs prior 90d</Th>
                <Th align="right">Year over year</Th>
                <Th align="right">Volatility</Th>
                <Th>Peak / low month</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.product_id} className="hover:bg-paper">
                  <Td>
                    <Link href={`/products/${r.product_id}`} className="font-medium hover:underline">
                      {r.name}
                    </Link>
                    <span className="block text-[11.5px] text-ink-3">{r.category}</span>
                  </Td>
                  <Td className="whitespace-nowrap">
                    <Badge tone={r.abc === "A" ? "accent" : "neutral"}>{r.abc}</Badge> <span className="text-[12px] text-ink-3">{titleCase(r.velocity)}</span>
                  </Td>
                  <Td align="right" className="num">
                    {num(r.units_window)}
                  </Td>
                  <Td align="right" className="num">
                    {money(r.revenue_window, { compact: true })}
                  </Td>
                  <Td align="right" className="num">
                    {num(r.avg_daily, 1)}
                  </Td>
                  <Td align="right">
                    <Delta value={r.vs_prior_quarter} />
                  </Td>
                  <Td align="right">
                    <Delta value={r.yoy} />
                  </Td>
                  <Td align="right" className="num text-ink-2">
                    {r.cv === null ? "—" : r.cv.toFixed(2)}
                  </Td>
                  <Td className="whitespace-nowrap text-ink-2">
                    {r.peak_month ? `${MONTHS[r.peak_month - 1]} / ${MONTHS[(r.low_month ?? 1) - 1]}` : "—"}
                    {r.seasonal && (
                      <Badge tone="info" className="ml-1.5">
                        Seasonal
                      </Badge>
                    )}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
    </Panel>
  );
}

function Comparison({ start, end, enabled }: { start: string; end: string; enabled: boolean }) {
  const products = useApi<{ items: { id: number; name: string }[] }>("/products", { page_size: 500, sort: "name" });
  const [ids, setIds] = useState<number[]>([1, 8, 15]);
  const [freq, setFreq] = useState<"W" | "M">("W");
  const [adding, setAdding] = useState("");
  const { data, error, reload } = useApi<{ series: { product_id: number; name: string }[]; points: Record<string, number | string>[]; dropped_partial_buckets: number }>(
    enabled && ids.length ? "/analytics/compare" : null,
    { product_ids: ids.join(","), start, end, freq },
  );
  // colour follows the product, not its position, so removing one never repaints the others
  const [colorOf, setColorOf] = useState<Record<number, string>>({ 1: SERIES[0], 8: SERIES[1], 15: SERIES[2] });
  const add = (id: number) => {
    if (ids.includes(id) || ids.length >= 5) return;
    const used = new Set(ids.map((i) => colorOf[i]));
    const free = SERIES.find((c) => !used.has(c)) ?? SERIES[0];
    setColorOf((m) => ({ ...m, [id]: free }));
    setIds((x) => [...x, id]);
  };
  const names = new Map(products.data?.items.map((p) => [p.id, p.name]));
  return (
    <Panel
      className="mt-4"
      title="Compare products"
      subtitle="Units sold over the selected period, all locations. Up to five products."
      actions={
        <Segmented
          label="Granularity"
          value={freq}
          onChange={setFreq}
          options={[
            { value: "W", label: "Weekly" },
            { value: "M", label: "Monthly" },
          ]}
        />
      }
    >
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {ids.map((id) => (
          <span key={id} className="inline-flex items-center gap-1.5 rounded-md border border-line bg-paper py-1 pr-1 pl-2 text-[12.5px]">
            <span className="size-2.5 rounded-sm" style={{ background: colorOf[id] }} aria-hidden />
            {names.get(id) ?? `Product ${id}`}
            <button type="button" aria-label={`Remove ${names.get(id) ?? id}`} className="rounded p-0.5 text-ink-3 hover:bg-sunken hover:text-ink" onClick={() => setIds((x) => x.filter((i) => i !== id))}>
              <X className="size-3.5" />
            </button>
          </span>
        ))}
        {ids.length < 5 && (
          <span className="inline-flex items-center gap-1">
            <Plus className="size-3.5 text-ink-3" aria-hidden />
            <Select
              aria-label="Add a product to compare"
              value={adding}
              onChange={(e) => {
                if (e.target.value) add(Number(e.target.value));
                setAdding("");
              }}
              className="h-7 w-52 text-[12.5px]"
            >
              <option value="">Add product…</option>
              {products.data?.items
                .filter((p) => !ids.includes(p.id))
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </Select>
          </span>
        )}
      </div>
      {ids.length === 0 ? (
        <EmptyState title="Pick products to compare" />
      ) : error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={8} />
      ) : (
        <>
          <Legend items={data.series.map((s) => ({ label: s.name, color: colorOf[s.product_id] ?? SERIES[0] }))} />
          <div className="mt-2 h-[300px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data.points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={(v) => date(v, freq === "M" ? "month" : "short")} minTickGap={36} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
                <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
                <Tooltip
                  cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const p = payload[0].payload as Record<string, number | string>;
                    return (
                      <TooltipBox
                        title={freq === "M" ? date(String(p.date), "month") : `Week of ${date(String(p.date), "long")}`}
                        rows={data.series.map((s) => ({ name: s.name, value: num(Number(p[String(s.product_id)])), color: colorOf[s.product_id] }))}
                      />
                    );
                  }}
                />
                {data.series.map((s) => (
                  <Line key={s.product_id} dataKey={String(s.product_id)} name={s.name} stroke={colorOf[s.product_id] ?? SERIES[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
          {data.dropped_partial_buckets > 0 && (
            <p className="mt-2 text-[12px] text-ink-3">
              {data.dropped_partial_buckets} incomplete {freq === "W" ? "week" : "month"}
              {data.dropped_partial_buckets === 1 ? "" : "s"} at the edge of the range not shown, so totals compare like for like.
            </p>
          )}
        </>
      )}
    </Panel>
  );
}
