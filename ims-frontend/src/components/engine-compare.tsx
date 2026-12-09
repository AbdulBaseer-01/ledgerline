"use client";

import Link from "next/link";
import { CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ACTUAL, AXIS_TICK, Legend, TooltipBox } from "@/components/charts";
import { ENGINE_COLOR, ENGINE_LABEL, ENGINE_ORDER, EngineName, HistoryWarning } from "@/components/engines";
import { Badge, Button, cx, EmptyState, ErrorState, LoadingBlock, Panel, Table, Td, Th } from "@/components/ui";
import { compactNum, date, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { CompareForecast, Engine } from "@/lib/types";

type Row = { date: string; actual?: number } & Partial<Record<Engine, number>>;

/** Recent actuals and the four engines' forecasts for one selection, on one chart and one table. */
export function EngineComparePanel({
  product,
  location,
  horizon,
  scope,
  version,
  onPick,
  className,
}: {
  product: string;
  location: string;
  horizon: number;
  scope: string;
  version?: number;
  onPick?: (engine: Engine) => void;
  className?: string;
}) {
  const { data, error, loading, reload } = useApi<CompareForecast>("/forecast/compare", {
    product_id: product,
    warehouse_id: location,
    horizon,
    history_days: Math.max(60, horizon * 2),
    v: version,
  });
  const prodEngine = data?.production.model?.engine;
  const rows: Row[] = [];
  if (data) {
    for (const h of data.history) rows.push({ date: h.date, actual: h.actual });
    data.engines.super.points.forEach((p, i) => {
      const r: Row = { date: p.date };
      for (const e of ENGINE_ORDER) r[e] = data.engines[e].points[i]?.predicted_units;
      rows.push(r);
    });
  }
  const windows = [7, 14, 30, 60, 90].filter((w) => w <= horizon);

  return (
    <Panel
      className={className}
      title={`All four engines side by side: ${scope}`}
      subtitle={
        data
          ? `Live forecasts from suite ${data.suite} (${num(data.series)} series), made from ${date(data.business_date, "long")} with sales before that date only`
          : "Loading…"
      }
      actions={
        <Link href="/super-model" className="text-[12.5px] font-medium text-accent hover:underline">
          Super Model Centre
        </Link>
      }
    >
      {error ? (
        error.includes("not part of the dataset") ? (
          <EmptyState title="Not covered by the engines" message={error} />
        ) : error.includes("no four-engine suite") ? (
          <EmptyState
            title="No four-engine suite trained yet"
            message="Train the engines from the model registry to compare them here."
            action={
              <Link href="/models" className="text-[13px] font-medium text-accent hover:underline">
                Open the model registry
              </Link>
            }
          />
        ) : (
          <ErrorState message={error} onRetry={reload} />
        )
      ) : !data ? (
        <LoadingBlock rows={10} />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <HistoryWarning model={data.engines.super.model} />
          <Legend
            items={[
              { label: "Actual", color: ACTUAL },
              ...ENGINE_ORDER.map((e) => ({ label: ENGINE_LABEL[e], color: ENGINE_COLOR[e], kind: e === "super" ? ("line" as const) : ("dash" as const) })),
            ]}
          />
          <div className="mt-2 h-[300px]">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={40} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
                <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
                <ReferenceLine x={data.business_date} stroke="#9a9da5" strokeDasharray="2 3" />
                <Tooltip
                  cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const p = payload[0].payload as Row;
                    return (
                      <TooltipBox
                        title={date(p.date, "long")}
                        rows={
                          p.actual !== undefined
                            ? [{ name: "Actual", value: num(p.actual), color: ACTUAL }]
                            : ENGINE_ORDER.map((e) => ({ name: ENGINE_LABEL[e], value: num(p[e], 1), color: ENGINE_COLOR[e], dashed: e !== "super" }))
                        }
                      />
                    );
                  }}
                />
                <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2} dot={false} isAnimationActive={false} />
                {ENGINE_ORDER.map((e) => (
                  <Line
                    key={e}
                    dataKey={e}
                    stroke={ENGINE_COLOR[e]}
                    strokeWidth={e === "super" ? 2.5 : 1.75}
                    strokeDasharray={e === "super" ? undefined : "5 3"}
                    dot={false}
                    isAnimationActive={false}
                  />
                ))}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <div className="-mx-4 mt-3 border-t border-line">
            <Table>
              <thead>
                <tr>
                  <Th>Engine</Th>
                  <Th>Algorithm</Th>
                  {windows.map((w) => (
                    <Th key={w} align="right">
                      Next {w} d
                    </Th>
                  ))}
                  <Th align="right">Test WAPE</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {ENGINE_ORDER.map((e) => {
                  const f = data.engines[e];
                  const isProd = prodEngine === e && data.production.model?.suite === data.suite;
                  return (
                    <tr key={e} className="hover:bg-paper">
                      <Td>
                        <span className="flex flex-wrap items-center gap-1.5 font-medium">
                          <EngineName engine={e} />
                          {isProd && <Badge tone="good">Production</Badge>}
                        </span>
                        <span className="mono block text-[11.5px] text-ink-3">{f.model?.version}</span>
                      </Td>
                      <Td className="text-ink-2">{f.model?.algorithm}</Td>
                      {windows.map((w) => (
                        <Td key={w} align="right" className="num">
                          {num(f.totals.find((t) => t.days === w)?.units)}
                        </Td>
                      ))}
                      <Td align="right" className="num">
                        {f.model?.test_wape != null ? `${f.model.test_wape.toFixed(2)}%` : "—"}
                      </Td>
                      <Td align="right">
                        {onPick && (
                          <Button size="sm" variant="ghost" onClick={() => onPick(e)}>
                            Show above
                          </Button>
                        )}
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </div>
          <p className="mt-3 text-[12px] text-ink-3">
            {prodEngine && data.production.model
              ? `Production model: ${data.production.model.name} (${ENGINE_LABEL[prodEngine]}). `
              : ""}
            Test WAPE is each engine&apos;s pooled error on the suite&apos;s held-out test windows (daily, per product and location). The Super Model line is the
            meta-learner&apos;s combination of the three dashed specialist lines.
          </p>
        </div>
      )}
    </Panel>
  );
}
