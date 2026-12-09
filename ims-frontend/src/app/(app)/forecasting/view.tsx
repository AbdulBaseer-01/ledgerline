"use client";

import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApp } from "@/components/app-context";
import { ACTUAL, AXIS_TICK, FORECAST, Legend, TooltipBox } from "@/components/charts";
import { ENGINE_LABEL, ENGINE_ORDER } from "@/components/engines";
import { EngineComparePanel } from "@/components/engine-compare";
import { ForecastChart, ForecastTable, type ForecastPoint } from "@/components/forecast-chart";
import { useRefData } from "@/components/forms";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  Button,
  Checkbox,
  cx,
  Delta,
  EmptyState,
  ErrorState,
  LoadingBlock,
  PageHeader,
  Panel,
  Segmented,
  Select,
  Table,
  Td,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { change, compactNum, date, dateTime, num } from "@/lib/format";
import { useApi, useMutation } from "@/lib/hooks";
import type { Engine, EngineForecast, Metrics, PageOf, Product } from "@/lib/types";

interface Run {
  id: number;
  origin_date: string;
  horizon_days: number;
  series_count: number;
  status: string;
  duration_seconds: number | null;
  created_at: string;
  model_version: string | null;
  algorithm: string | null;
}

interface SeriesResponse {
  business_date: string;
  horizon: number;
  run: Run;
  methods: string[];
  aggregated: boolean;
  interval_note: string;
  points: ForecastPoint[];
  totals: Total[];
}

type Total = { days: number; units: number; previous_period: number; lo80?: number; hi80?: number; lo95?: number; hi95?: number };

interface Backtest {
  model_version: string;
  series: number;
  note: string;
  folds: { start: string; end: string; metrics: Metrics; points: { date: string; actual: number; predicted: number }[] }[];
}

interface TopRow {
  product_id: number;
  name: string;
  forecast: number;
  previous: number;
  change_pct: number | null;
}

const HORIZONS = [7, 14, 30, 60, 90];
type ModelChoice = "production" | Exclude<Engine, "baseline">;

export default function ForecastingView() {
  usePageTitle("Forecasting Centre");
  const { settings } = useApp();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const toast = useToast();
  const { warehouses } = useRefData();
  const products = useApi<PageOf<Product>>("/products", { page_size: 500, sort: "name" });

  const product = params.get("product") ?? "";
  const location = params.get("location") ?? "";
  const horizon = Number(params.get("horizon")) || settings.default_forecast_horizon;
  const modelParam = params.get("model") ?? "production";
  const model: ModelChoice = (["production", ...ENGINE_ORDER] as string[]).includes(modelParam) ? (modelParam as ModelChoice) : "production";
  const [interval, setInterval] = useState<80 | 95>(settings.forecast_interval);
  const [lastYear, setLastYear] = useState(true);
  const [view, setView] = useState<"chart" | "table">("chart");
  const [version, setVersion] = useState(0);

  const setParam = (key: string, value: string | number) => {
    const next = new URLSearchParams(params.toString());
    if (value === "" || value === null) next.delete(key);
    else next.set(key, String(value));
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  };

  const series = useApi<SeriesResponse>("/forecasts/series", {
    product_id: product,
    warehouse_id: location,
    horizon,
    history_days: Math.max(90, horizon * 3),
    v: version,
  });
  const engine = useApi<EngineForecast>(model === "production" ? null : "/forecast", {
    model,
    product_id: product,
    warehouse_id: location,
    horizon,
    v: version,
  });
  const top = useApi<TopRow[]>("/forecasts/top", { horizon, limit: 10, v: version });
  const runs = useApi<Run[]>("/forecasts/runs", { limit: 8, v: version });
  const gen = useMutation();

  const regenerate = async () => {
    const r = await gen.run(() => api<Run>("/forecasts/generate", { method: "POST" }));
    if (r) {
      toast(`Forecasts regenerated for ${num(r.series_count)} product-location series`);
      setVersion((v) => v + 1);
    } else toast("Forecast generation failed", "crit");
  };

  const productName = products.data?.items.find((p) => String(p.id) === product)?.name;
  const locationName = warehouses.find((w) => String(w.id) === location)?.name;
  const scope = `${productName ?? "All products"} · ${locationName ?? "all locations"}`;
  const d = series.data;
  const usesFallback = d?.methods.includes("recent_average");
  const e = model === "production" ? undefined : engine.data;
  // the engine view keeps the observed history and last year's line, and swaps in the engine's forecast
  const points: ForecastPoint[] | undefined =
    d && (model === "production" ? d.points : e ? mergeEngine(d.points, e) : undefined);
  const totals: Total[] | undefined =
    model === "production" ? d?.totals : e?.totals.map((t) => ({ ...t, previous_period: d?.totals.find((x) => x.days === t.days)?.previous_period ?? 0 }));
  const panelError = model === "production" ? series.error : series.error ?? engine.error;

  return (
    <>
      <PageHeader
        title="Forecasting Centre"
        description="Daily demand from the production model or any of the four engines, with prediction intervals from out-of-sample errors."
        actions={
          <Button icon={<RefreshCw className={cx("size-4", gen.busy && "animate-spin")} />} busy={gen.busy} onClick={regenerate}>
            Regenerate forecasts
          </Button>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select aria-label="Product" value={product} onChange={(e) => setParam("product", e.target.value)} className="w-56">
          <option value="">All products</option>
          {products.data?.items.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Location" value={location} onChange={(e) => setParam("location", e.target.value)} className="w-44">
          <option value="">All locations</option>
          {warehouses.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Model" value={model} onChange={(ev) => setParam("model", ev.target.value === "production" ? "" : ev.target.value)} className="w-52">
          <option value="production">Production model{d?.run.model_version ? ` (${d.run.model_version})` : ""}</option>
          {ENGINE_ORDER.map((m) => (
            <option key={m} value={m}>
              {ENGINE_LABEL[m]}
            </option>
          ))}
        </Select>
        <Segmented label="Horizon" value={horizon} onChange={(v) => setParam("horizon", v)} options={HORIZONS.map((h) => ({ value: h, label: `${h} days` }))} />
        <Segmented
          label="Prediction interval"
          value={interval}
          onChange={setInterval}
          options={[
            { value: 80, label: "80%" },
            { value: 95, label: "95%" },
          ]}
        />
      </div>

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-3 lg:grid-cols-5 [&>*]:bg-surface">
        {(totals ?? HORIZONS.map((h): Total => ({ days: h, units: NaN, previous_period: 0 }))).map((t) => {
          const lo = interval === 80 ? t.lo80 : t.lo95;
          const hi = interval === 80 ? t.hi80 : t.hi95;
          return (
            <button
              key={t.days}
              type="button"
              onClick={() => setParam("horizon", t.days)}
              className={cx("min-w-0 px-4 py-3 text-left transition-colors hover:bg-paper", t.days === horizon && "!bg-accent-soft")}
              aria-pressed={t.days === horizon}
            >
              <p className="text-[12px] text-ink-3">Next {t.days} days</p>
              <p className="num mt-1 text-[18px] font-semibold tracking-[-0.01em]">{Number.isNaN(t.units) ? "—" : num(t.units)}</p>
              <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[12px] text-ink-3">
                {lo !== undefined ? (
                  <span className="num">
                    {interval}%: {num(lo)}–{num(hi)}
                  </span>
                ) : (
                  <>
                    <span>vs prior {t.days}d</span>
                    <Delta value={t.previous_period ? change(t.units, t.previous_period) : null} />
                  </>
                )}
              </p>
            </button>
          );
        })}
      </div>

      <Panel
        className="mt-4"
        title={`${model === "production" ? "Production forecast" : ENGINE_LABEL[model]}: ${scope}`}
        subtitle={
          model !== "production"
            ? e
              ? `${e.model?.algorithm ?? ""} · ${e.interval_note}`
              : "Loading…"
            : d
              ? usesFallback
                ? "Some series have no model history, so they use their recent daily average (no interval)."
                : d.interval_note
              : "Loading…"
        }
        actions={
          <>
            <Checkbox label="Same days last year" checked={lastYear} onChange={setLastYear} />
            <Segmented
              label="View"
              value={view}
              onChange={setView}
              options={[
                { value: "chart", label: "Chart" },
                { value: "table", label: "Table" },
              ]}
            />
          </>
        }
        bodyClassName={view === "table" ? "p-0" : undefined}
      >
        {panelError ? (
          panelError.includes("not part of the dataset") ? (
            <EmptyState title="The engines do not cover this selection" message={panelError} />
          ) : (
            <ErrorState message={panelError} onRetry={model === "production" ? series.reload : engine.reload} />
          )
        ) : !d || !points ? (
          <LoadingBlock rows={10} />
        ) : view === "chart" ? (
          <div className={cx((series.loading || engine.loading) && "opacity-60")}>
            <ForecastChart points={points} interval={interval} showLastYear={lastYear} origin={d.business_date} height={340} />
            <p className="mt-2 text-[12px] text-ink-3">
              {model === "production" ? (
                <>
                  Stored forecast run from {date(d.run.origin_date, "long")} by the production model <span className="mono">{d.run.model_version ?? "—"}</span>; replenishment uses
                  exactly these numbers.
                </>
              ) : (
                <>
                  Live forecast from {date(d.business_date, "long")} by <span className="mono">{e?.model?.version}</span> ({e?.model?.data_source}), using only sales before that
                  date.
                </>
              )}{" "}
              Intervals are ranges, not guarantees.
            </p>
          </div>
        ) : (
          <ForecastTable points={points} interval={interval} />
        )}
      </Panel>

      <EngineComparePanel className="mt-4" product={product} location={location} horizon={horizon} scope={scope} version={version} onPick={(m) => setParam("model", m)} />

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <BacktestPanel product={product} location={location} scope={scope} version={version} />
        <Panel title={`Highest demand, next ${horizon} days`} subtitle="All locations, compared with the previous period" bodyClassName="p-0">
          {top.error ? (
            <ErrorState message={top.error} onRetry={top.reload} />
          ) : !top.data ? (
            <LoadingBlock rows={8} className="p-4" />
          ) : top.data.length === 0 ? (
            <EmptyState title="No forecasts yet" message="Regenerate forecasts to populate this list." />
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>Product</Th>
                  <Th align="right">Forecast</Th>
                  <Th align="right">Change</Th>
                </tr>
              </thead>
              <tbody>
                {top.data.map((r) => (
                  <tr key={r.product_id} className="hover:bg-paper">
                    <Td>
                      <button type="button" className="text-left font-medium hover:underline" onClick={() => setParam("product", r.product_id)}>
                        {r.name}
                      </button>
                    </Td>
                    <Td align="right" className="num">
                      {num(r.forecast)}
                    </Td>
                    <Td align="right">
                      <Delta value={r.change_pct} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Panel>
      </div>

      <Panel className="mt-4" title="Forecast runs" subtitle="Each run forecasts every product at every location from the business date" bodyClassName="p-0">
        {runs.error ? (
          <ErrorState message={runs.error} onRetry={runs.reload} />
        ) : !runs.data ? (
          <LoadingBlock rows={4} className="p-4" />
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Created</Th>
                <Th>Forecast from</Th>
                <Th>Model</Th>
                <Th align="right">Series</Th>
                <Th align="right">Horizon</Th>
                <Th align="right">Duration</Th>
                <Th>Status</Th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r, i) => (
                <tr key={r.id}>
                  <Td className="num whitespace-nowrap">{dateTime(r.created_at)}</Td>
                  <Td className="num whitespace-nowrap">{date(r.origin_date, "long")}</Td>
                  <Td>
                    <Link href="/models" className="mono hover:underline">
                      {r.model_version ?? "—"}
                    </Link>
                  </Td>
                  <Td align="right" className="num">
                    {num(r.series_count)}
                  </Td>
                  <Td align="right" className="num">
                    {r.horizon_days} d
                  </Td>
                  <Td align="right" className="num text-ink-2">
                    {r.duration_seconds === null ? "—" : `${r.duration_seconds.toFixed(1)} s`}
                  </Td>
                  <Td>{i === 0 ? <Badge tone="good">Current</Badge> : <Badge>{r.status === "completed" ? "Superseded" : r.status}</Badge>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
    </>
  );
}

function BacktestPanel({ product, location, scope, version }: { product: string; location: string; scope: string; version: number }) {
  const { data, error, reload } = useApi<Backtest>("/forecasts/backtest", { product_id: product, warehouse_id: location, v: version });
  const [fold, setFold] = useState(-1);
  const f = data ? data.folds[fold < 0 || fold >= data.folds.length ? data.folds.length - 1 : fold] : undefined;
  return (
    <Panel
      className="xl:col-span-2"
      title="How accurate has the model been?"
      subtitle={`Out-of-sample backtest for ${scope}`}
      actions={
        data && data.folds.length > 1 ? (
          <Segmented
            label="Backtest period"
            value={fold < 0 ? data.folds.length - 1 : fold}
            onChange={setFold}
            options={data.folds.map((x, i) => ({ value: i, label: `${date(x.start, "month")}` }))}
          />
        ) : undefined
      }
    >
      {error ? (
        error.includes("not linked") ? (
          <EmptyState title="No backtest for this selection" message="This product or location has no history in the forecasting dataset, so the model was never tested on it." />
        ) : (
          <ErrorState message={error} onRetry={reload} />
        )
      ) : !data || !f ? (
        <LoadingBlock rows={8} />
      ) : (
        <>
          <div className="mb-3 grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
            {/* WAPE and bias are null when this selection sold nothing in the fold (undefined, not zero) */}
            <Metric label="WAPE" value={f.metrics.wape == null ? "—" : `${f.metrics.wape.toFixed(1)}%`} hint="Total absolute error ÷ total actual sales" />
            <Metric label="Mean absolute error" value={`${num(f.metrics.mae, 1)} u/day`} hint="Average daily miss in units" />
            <Metric label="RMSE" value={num(f.metrics.rmse, 1)} hint="Penalises large misses more" />
            <Metric label="Bias" value={f.metrics.bias == null ? "—" : `${f.metrics.bias > 0 ? "+" : ""}${f.metrics.bias.toFixed(1)}%`} hint="Net over- or under-forecast as a share of actual sales; positive = over-forecast" />
          </div>
          <Legend
            items={[
              { label: "Actual sales", color: ACTUAL },
              { label: "Model prediction (made before the period)", color: FORECAST, kind: "dash" },
            ]}
          />
          <div className="mt-2 h-[240px]">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={f.points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={40} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
                <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
                <Tooltip
                  cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const p = payload[0].payload as Backtest["folds"][number]["points"][number];
                    return (
                      <TooltipBox
                        title={date(p.date, "long")}
                        rows={[
                          { name: "Actual", value: num(p.actual), color: ACTUAL },
                          { name: "Predicted", value: num(p.predicted, 1), color: FORECAST, dashed: true },
                          { name: "Error", value: `${p.predicted - p.actual > 0 ? "+" : ""}${num(p.predicted - p.actual, 1)}` },
                        ]}
                      />
                    );
                  }}
                />
                <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2} dot={false} isAnimationActive={false} />
                <Line dataKey="predicted" stroke={FORECAST} strokeWidth={2} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-2 text-[12px] text-ink-3">
            {date(f.start, "long")} – {date(f.end, "long")}, {num(data.series)} series. {data.note}
          </p>
        </>
      )}
    </Panel>
  );
}

/** History and last-year values from the production series, forecast values from an engine. */
function mergeEngine(base: ForecastPoint[], e: EngineForecast): ForecastPoint[] {
  const ly = new Map(base.filter((p) => p.forecast !== undefined).map((p) => [p.date, p.last_year]));
  const hist = base.filter((p) => p.actual !== undefined);
  return [
    ...hist,
    ...e.points.map((p) => ({ date: p.date, forecast: p.predicted_units, lo80: p.lo80, hi80: p.hi80, lo95: p.lo95, hi95: p.hi95, last_year: ly.get(p.date) ?? null })),
  ];
}

function Metric({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div title={hint}>
      <p className="text-[12px] text-ink-3">{label}</p>
      <p className="num text-[15px] font-semibold">{value}</p>
    </div>
  );
}
