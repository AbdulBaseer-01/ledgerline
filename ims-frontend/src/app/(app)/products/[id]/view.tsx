"use client";

import { ArrowLeft, Pencil, ShoppingCart, SlidersHorizontal, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApp } from "@/components/app-context";
import { AXIS_TICK, SERIES, TooltipBox } from "@/components/charts";
import { ForecastChart, type ForecastPoint } from "@/components/forecast-chart";
import { AdjustStockModal, ProductFormModal, RecordSaleModal } from "@/components/forms";
import { InsightIcon } from "@/components/insight-icon";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  Button,
  cx,
  DemoTag,
  EmptyState,
  ErrorState,
  LoadingBlock,
  Panel,
  Segmented,
  Select,
  Skeleton,
  StatusBadge,
  Table,
  Td,
  Th,
} from "@/components/ui";
import { compactNum, date, money, monthLabel, num, pct, titleCase } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Insight, Product, Recommendation } from "@/lib/types";
import { MovementTypeBadge } from "../../inventory/view";

interface Profile {
  product: Product;
  business_date: string;
  locations: Recommendation[];
  stats: Record<string, number | string | null> | null;
  monthly: { month: string; units: number; revenue: number }[];
  seasonality: { month: string; index: number }[];
  weekday: { weekday: string; index: number; avg_units: number }[];
  forecast_horizons: { days: number; units: number; lo80?: number; hi80?: number }[];
  forecast_method: string | null;
  insights: Insight[];
  movements: { id: number; type: string; quantity: number; balance_after: number; warehouse: string; business_date: string; reason: string | null }[];
  open_purchase_orders: { id: number; po_number: string; status: string; expected_date: string | null; warehouse: string; quantity: number }[];
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export default function ProductProfileView() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  const { settings } = useApp();
  const [version, setVersion] = useState(0);
  const { data, error, reload } = useApi<Profile>(`/products/${id}/profile`, { v: version });
  usePageTitle(data?.product.name ?? "Product");
  const [edit, setEdit] = useState(false);
  const [adjust, setAdjust] = useState(false);
  const [sale, setSale] = useState(false);
  const bump = () => setVersion((v) => v + 1);

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-80" />
        <Skeleton className="h-24 w-full rounded-lg" />
        <Skeleton className="h-80 w-full rounded-lg" />
      </div>
    );
  }
  const p = data.product;
  const s = data.stats;
  const onHand = data.locations.reduce((a, l) => a + l.on_hand, 0);
  const incoming = data.locations.reduce((a, l) => a + l.incoming, 0);
  const daily = data.locations.reduce((a, l) => a + l.avg_daily_demand, 0);
  const f30 = data.forecast_horizons.find((h) => h.days === 30);
  const toOrder = data.locations.reduce((a, l) => a + l.recommended_qty, 0);

  return (
    <>
      <Link href="/products" className="mb-3 inline-flex items-center gap-1 text-[12.5px] text-ink-3 hover:text-ink">
        <ArrowLeft className="size-3.5" /> Products
      </Link>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-[20px] font-semibold tracking-[-0.01em]">{p.name}</h1>
            <StatusBadge status={p.status} />
            {!p.is_active && <Badge>Archived</Badge>}
          </div>
          <p className="mt-1 text-[13px] text-ink-3">
            <span className="mono">{p.sku}</span> · {p.category_name ?? "Uncategorised"} · {p.supplier_name ?? "No supplier"}
            {p.dataset_item_id && (
              <>
                {" "}
                · <span title="Sales history for this product comes from the documented source dataset">dataset item {p.dataset_item_id}</span>
              </>
            )}{" "}
            <DemoTag origin={p.data_origin} />
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button icon={<ShoppingCart className="size-4" />} onClick={() => setSale(true)}>
            Record sale
          </Button>
          <Button icon={<SlidersHorizontal className="size-4" />} onClick={() => setAdjust(true)}>
            Adjust stock
          </Button>
          <Button icon={<Pencil className="size-4" />} onClick={() => setEdit(true)}>
            Edit
          </Button>
          <Link
            href={`/forecasting?product=${p.id}`}
            className="inline-flex h-8.5 items-center gap-1.5 rounded-md border border-accent bg-accent px-3 text-[13px] font-medium text-white hover:bg-accent-hover"
          >
            <TrendingUp className="size-4" /> Forecast
          </Link>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3 xl:grid-cols-6 [&>*]:bg-surface">
        <Stat label="On hand, all locations" value={num(onHand)} sub={incoming ? `+${num(incoming)} on order` : "Nothing on order"} />
        <Stat
          label="Forecast, next 30 days"
          value={f30 ? `${num(f30.units)} units` : "—"}
          sub={f30?.lo80 !== undefined ? `80% range ${num(f30.lo80)}–${num(f30.hi80)}` : data.forecast_method === "recent_average" ? "Recent-average estimate" : "Summed across locations"}
        />
        <Stat label="Forecast daily demand" value={num(daily, 1)} sub={daily > 0 ? `${num(onHand / daily)} days of cover` : "No demand forecast"} />
        <Stat label="Sales, last 90 days" value={num(Number(s?.units_window ?? 0))} sub={s ? <>YoY {pct(Number(s.yoy), 1, true)}</> : "—"} />
        <Stat label="Class" value={s ? `${s.abc} · ${titleCase(String(s.velocity))}` : "—"} sub={s ? `Revenue rank #${s.rank}` : undefined} />
        <Stat label="Recommended order" value={toOrder ? `${num(toOrder)} units` : "None"} sub={toOrder ? money(data.locations.reduce((a, l) => a + l.recommended_cost, 0)) : "Positions above reorder point"} />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <ProductForecast productId={p.id} locations={data.locations} businessDate={settings.business_date} />
        <Panel title="What the data says" subtitle="Generated from this product's forecast, stock and history" bodyClassName="p-0">
          {data.insights.length === 0 ? (
            <EmptyState title="Nothing notable" message="Demand and stock are in line with recent history." />
          ) : (
            <ul className="divide-y divide-line/70">
              {data.insights.map((i, k) => (
                <li key={k} className="flex gap-2.5 px-4 py-3">
                  <span className="mt-0.5">
                    <InsightIcon kind={i.kind} />
                  </span>
                  <div>
                    <p className="text-[13px] font-medium">{i.title}</p>
                    <p className="mt-0.5 text-[12.5px] leading-snug text-ink-3">{i.message}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Panel className="mt-4" title="Stock and replenishment by location" subtitle="Reorder point = forecast demand during lead time + safety stock" bodyClassName="p-0">
        <Table>
          <thead>
            <tr>
              <Th>Location</Th>
              <Th align="right">On hand</Th>
              <Th align="right">Incoming</Th>
              <Th align="right">Daily demand</Th>
              <Th align="right">Lead time</Th>
              <Th align="right">Safety stock</Th>
              <Th align="right">Reorder point</Th>
              <Th align="right">Stockout</Th>
              <Th align="right">Order qty</Th>
              <Th>Status</Th>
            </tr>
          </thead>
          <tbody>
            {data.locations.map((l) => (
              <tr key={l.warehouse_id} className="hover:bg-paper" title={l.reason}>
                <Td className="font-medium">{l.warehouse_name}</Td>
                <Td align="right" className="num">
                  {num(l.on_hand)}
                </Td>
                <Td align="right" className="num text-ink-2">
                  {l.incoming ? `+${num(l.incoming)}` : "—"}
                </Td>
                <Td align="right" className="num">
                  {num(l.avg_daily_demand, 1)}
                </Td>
                <Td align="right" className="num text-ink-2">
                  {l.lead_time_days} d
                </Td>
                <Td align="right" className="num text-ink-2">
                  {num(l.safety_stock)}
                </Td>
                <Td align="right" className="num">
                  {num(l.reorder_point)}
                </Td>
                <Td align="right" className="num whitespace-nowrap">
                  {l.days_to_stockout === null ? "> 90 d" : l.days_to_stockout === 0 ? "Out" : date(l.stockout_date)}
                </Td>
                <Td align="right" className="num font-semibold">
                  {l.recommended_qty ? num(l.recommended_qty) : "—"}
                </Td>
                <Td>
                  <StatusBadge status={l.status} />
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Panel>

      <div className="mt-4 grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
        <Panel title="Monthly sales" subtitle="All recorded history, all locations">
          <div className="h-[200px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.monthly} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="month" tick={AXIS_TICK} tickFormatter={monthLabel} tickLine={false} minTickGap={24} axisLine={{ stroke: "#d3d0c8" }} />
                <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={40} tickLine={false} axisLine={false} />
                <Tooltip
                  cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
                  content={({ active, payload }) =>
                    active && payload?.length ? <TooltipBox title={monthLabel(String(payload[0].payload.month))} rows={[{ name: "Units", value: num(payload[0].payload.units) }]} /> : null
                  }
                />
                <Bar dataKey="units" fill={SERIES[0]} radius={[2, 2, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <IndexChart
          title="Seasonal pattern"
          subtitle={
            s?.peak_month ? `Peaks in ${MONTHS[Number(s.peak_month) - 1]}, lowest in ${MONTHS[Number(s.low_month) - 1]}. 1.0 = average month.` : "Month index, 1.0 = average month"
          }
          data={data.seasonality.map((x) => ({ label: x.month, index: x.index }))}
        />
        <IndexChart title="Weekday pattern" subtitle="Average day = 1.0" data={data.weekday.map((x) => ({ label: x.weekday, index: x.index }))} />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Panel className="xl:col-span-2" title="Recent stock movements" bodyClassName="p-0">
          {data.movements.length === 0 ? (
            <EmptyState title="No stock movements yet" />
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>Date</Th>
                  <Th>Location</Th>
                  <Th>Type</Th>
                  <Th align="right">Change</Th>
                  <Th align="right">Balance</Th>
                  <Th>Reason</Th>
                </tr>
              </thead>
              <tbody>
                {data.movements.map((m) => (
                  <tr key={m.id}>
                    <Td className="num whitespace-nowrap">{date(m.business_date, "long")}</Td>
                    <Td className="text-ink-2">{m.warehouse}</Td>
                    <Td>
                      <MovementTypeBadge type={m.type} />
                    </Td>
                    <Td align="right" className={cx("num font-medium", m.quantity > 0 ? "text-good-ink" : "text-crit-ink")}>
                      {m.quantity > 0 ? "+" : "−"}
                      {num(Math.abs(m.quantity))}
                    </Td>
                    <Td align="right" className="num">
                      {num(m.balance_after)}
                    </Td>
                    <Td className="max-w-[240px] truncate text-ink-2">{m.reason ?? "—"}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Panel>
        <Panel title="Details">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-[13px]">
            <Detail label="Selling price" value={money(p.selling_price, { cents: true })} />
            <Detail label="Unit cost" value={money(p.purchase_price, { cents: true })} />
            <Detail label="Lead time" value={p.effective_lead_time !== null ? `${p.effective_lead_time} days${p.lead_time_days === null ? " (supplier)" : ""}` : "—"} />
            <Detail label="Order multiple" value={num(p.order_multiple)} />
            <Detail label="Minimum stock" value={num(p.min_stock)} />
            <Detail label="Maximum stock" value={p.max_stock === null ? "No limit" : num(p.max_stock)} />
            <Detail label="Reorder threshold" value={num(p.reorder_threshold)} />
            <Detail label="Default location" value={p.default_warehouse_name ?? "—"} />
          </dl>
          {p.description && <p className="mt-4 border-t border-line pt-3 text-[12.5px] text-ink-3">{p.description}</p>}
          <div className="mt-4 border-t border-line pt-3">
            <p className="text-[12px] font-medium text-ink-2">Open purchase orders</p>
            {data.open_purchase_orders.length === 0 ? (
              <p className="mt-1 text-[12.5px] text-ink-3">None</p>
            ) : (
              <ul className="mt-1.5 space-y-1.5">
                {data.open_purchase_orders.map((o) => (
                  <li key={o.id} className="flex items-center justify-between gap-2 text-[12.5px]">
                    <Link href={`/purchase-orders?id=${o.id}`} className="mono font-medium hover:underline">
                      {o.po_number}
                    </Link>
                    <span className="text-ink-3">{o.warehouse}</span>
                    <span className="num">{num(o.quantity)} u</span>
                    <Badge>{titleCase(o.status)}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Panel>
      </div>

      <ProductFormModal open={edit} onClose={() => setEdit(false)} product={p} onSaved={bump} />
      <AdjustStockModal open={adjust} onClose={() => setAdjust(false)} productId={p.id} productName={p.name} warehouseId={p.default_warehouse_id} onDone={bump} />
      <RecordSaleModal open={sale} onClose={() => setSale(false)} product={p} warehouseId={p.default_warehouse_id} onDone={bump} />
    </>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: React.ReactNode }) {
  return (
    <div className="min-w-0 px-4 py-3.5">
      <p className="text-[12px] text-ink-3">{label}</p>
      <p className="num mt-1 truncate text-[18px] font-semibold tracking-[-0.01em]">{value}</p>
      {sub && <p className="mt-0.5 truncate text-[12px] text-ink-3">{sub}</p>}
    </div>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-[12px] text-ink-3">{label}</dt>
      <dd className="num mt-0.5">{value}</dd>
    </div>
  );
}

function IndexChart({ title, subtitle, data }: { title: string; subtitle: string; data: { label: string; index: number }[] }) {
  return (
    <Panel title={title} subtitle={subtitle}>
      {data.length === 0 ? (
        <EmptyState title="Not enough history" message="At least one full year of sales is needed." />
      ) : (
        <div className="h-[200px]">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="label" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} interval={0} />
              <YAxis tick={AXIS_TICK} width={32} tickLine={false} axisLine={false} domain={[0, "auto"]} />
              <ReferenceLine y={1} stroke="#9a9da5" strokeDasharray="3 3" />
              <Tooltip
                cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
                content={({ active, payload }) =>
                  active && payload?.length ? (
                    <TooltipBox title={String(payload[0].payload.label)} rows={[{ name: "Index", value: Number(payload[0].payload.index).toFixed(2) }]} />
                  ) : null
                }
              />
              <Bar dataKey="index" fill={SERIES[0]} radius={[2, 2, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}

interface Series {
  points: ForecastPoint[];
  methods: string[];
  business_date: string;
}

function ProductForecast({ productId, locations, businessDate }: { productId: number; locations: Recommendation[]; businessDate: string }) {
  const [wh, setWh] = useState("");
  const [horizon, setHorizon] = useState(30);
  const { data, error, reload } = useApi<Series>("/forecasts/series", { product_id: productId, warehouse_id: wh, horizon, history_days: 120 });
  return (
    <Panel
      className="xl:col-span-2"
      title="Historical sales vs predicted demand"
      subtitle={data?.methods.includes("recent_average") ? "No model history for this product: forecast is the recent daily average." : "Daily units from the active forecasting model"}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Select aria-label="Location" value={wh} onChange={(e) => setWh(e.target.value)} className="h-7 w-40 text-[12.5px]">
            <option value="">All locations</option>
            {locations.map((l) => (
              <option key={l.warehouse_id} value={l.warehouse_id}>
                {l.warehouse_name}
              </option>
            ))}
          </Select>
          <Segmented
            label="Forecast horizon"
            value={horizon}
            onChange={setHorizon}
            options={[7, 30, 90].map((d) => ({ value: d, label: `${d}d` }))}
          />
        </div>
      }
    >
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <LoadingBlock rows={8} /> : <ForecastChart points={data.points} origin={businessDate} height={280} showLastYear />}
    </Panel>
  );
}
