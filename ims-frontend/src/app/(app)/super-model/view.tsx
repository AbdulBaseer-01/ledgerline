"use client";

import { CircleCheck, Info } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ACTUAL, AXIS_TICK, Legend, TooltipBox } from "@/components/charts";
import { EngineComparePanel } from "@/components/engine-compare";
import { CANDIDATE_LABEL, ENGINE_COLOR, ENGINE_LABEL, ENGINE_ORDER, EngineName, fmtMetric } from "@/components/engines";
import { usePageTitle } from "@/components/page-title";
import { ScopeFilters, useScope } from "@/components/scope";
import { Badge, Checkbox, cx, EmptyState, ErrorState, LoadingBlock, PageHeader, Panel, Segmented, Table, Td, Th } from "@/components/ui";
import { compactNum, date, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { BacktestCompare, Engine, SuiteCompare } from "@/lib/types";

export default function SuperModelView() {
  usePageTitle("Super Model Centre");
  const s = useScope(30);
  const cmp = useApi<SuiteCompare>("/models/compare");
  const c = cmp.data;
  const sup = c?.rows.find((r) => r.model === "super");

  return (
    <>
      <PageHeader
        title="Super Model Centre"
        description="Engine 04 stacks the three specialist engines with a meta-learner trained only on their out-of-fold forecasts. Here you can see what it predicts, how it combines the specialists and whether that actually helps."
      />
      <ScopeFilters s={s} />

      {cmp.error ? (
        cmp.error.includes("no four-engine suite") ? (
          <EmptyState
            title="No four-engine suite trained yet"
            message="Train the engines from the model registry first."
            action={
              <Link href="/models" className="text-[13px] font-medium text-accent hover:underline">
                Open the model registry
              </Link>
            }
          />
        ) : (
          <ErrorState message={cmp.error} onRetry={cmp.reload} />
        )
      ) : !c || !sup ? (
        <LoadingBlock rows={4} />
      ) : (
        <div
          role="status"
          className={cx(
            "flex items-start gap-3 rounded-lg border px-4 py-3 text-[13px]",
            c.verdict.super_is_better ? "border-good/30 bg-good-soft" : "border-warn/30 bg-warn-soft",
          )}
        >
          {c.verdict.super_is_better ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-good" aria-hidden /> : <Info className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden />}
          <div>
            <p className="font-medium text-ink">{c.verdict.statement}</p>
            <p className="mt-0.5 text-ink-2">
              Suite {c.suite} ({c.dataset}), test period {date(c.test_period.start, "long")} – {date(c.test_period.end, "long")}. Lowest validation WAPE:{" "}
              <strong>{ENGINE_LABEL[c.production]}</strong>. In production: <strong>{c.deployed ? ENGINE_LABEL[c.deployed.engine] : "a model from another suite"}</strong>. A model
              replaces production only if the promotion policy finds a clear validation improvement; test WAPE is never used.
            </p>
          </div>
        </div>
      )}

      <EngineComparePanel className="mt-4" product={s.product} location={s.location} horizon={s.horizon} scope={s.scope} />

      <BacktestPanel product={s.product} location={s.location} scope={s.scope} />

      {c && (
        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          <WeightsPanel c={c} />
          <MetaPanel c={c} />
        </div>
      )}

      {c && (
        <Panel className="mt-4" title="Super Model vs every individual model" subtitle="Identical windows for all models; validation chooses, test reports" bodyClassName="p-0">
          <Table>
            <thead>
              <tr>
                <Th>Model</Th>
                <Th align="right">Validation WAPE</Th>
                <Th align="right">Test WAPE</Th>
                <Th align="right">Test sMAPE</Th>
                <Th align="right">Test MAE</Th>
                <Th align="right">Test RMSE</Th>
                <Th align="right">Test bias</Th>
                <Th align="right">Rank</Th>
              </tr>
            </thead>
            <tbody>
              {[...c.rows]
                .sort((a, b) => a.test.wape - b.test.wape)
                .map((r) => (
                  <tr key={r.model} className={cx(r.model === "super" && "bg-accent-soft/50")}>
                    <Td>
                      <span className="flex flex-wrap items-center gap-1.5 font-medium">
                        <EngineName engine={r.model} />
                        {r.model === c.deployed?.engine && <Badge tone="good">Production</Badge>}
                      </span>
                      <span className="block text-[11.5px] text-ink-3">{r.algorithm}</span>
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("wape", r.validation.wape)}
                    </Td>
                    <Td align="right" className="num font-semibold">
                      {fmtMetric("wape", r.test.wape)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("smape", r.test.smape)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("mae", r.test.mae)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("rmse", r.test.rmse)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("bias", r.test.bias)}
                    </Td>
                    <Td align="right" className="num text-ink-2">
                      {r.rank}
                    </Td>
                  </tr>
                ))}
            </tbody>
          </Table>
          <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
            Sorted by test WAPE. Rank is the order by validation WAPE, which decides production. {c.baseline_note}
          </p>
        </Panel>
      )}
    </>
  );
}

function BacktestPanel({ product, location, scope }: { product: string; location: string; scope: string }) {
  const [role, setRole] = useState<"test" | "validation">("test");
  const [win, setWin] = useState(-1);
  const [shown, setShown] = useState<Record<string, boolean>>({ super: true, seasonal: true, trend: true, product: true, baseline: false });
  const { data, error, loading, reload } = useApi<BacktestCompare>("/forecast/backtest", { product_id: product, warehouse_id: location, role });
  const w = data?.windows.length ? data.windows[win < 0 || win >= data.windows.length ? data.windows.length - 1 : win] : undefined;
  const models = (data?.models ?? []).filter((m) => shown[m]);
  return (
    <Panel
      className="mt-4"
      title="Actual vs predicted demand, out of sample"
      subtitle={`Forecasts every model made before each ${role} window, for ${scope}`}
      actions={
        <>
          <Segmented
            label="Evaluation windows"
            value={role}
            onChange={(v) => {
              setRole(v);
              setWin(-1);
            }}
            options={[
              { value: "test", label: "Test" },
              { value: "validation", label: "Validation" },
            ]}
          />
          {data && data.windows.length > 1 && (
            <Segmented label="Window" value={win < 0 ? data.windows.length - 1 : win} onChange={setWin} options={data.windows.map((x, i) => ({ value: i, label: date(x.start, "month") }))} />
          )}
        </>
      }
    >
      {error ? (
        error.includes("not part of") ? <EmptyState title="No backtest for this selection" message={error} /> : <ErrorState message={error} onRetry={reload} />
      ) : !data || !w ? (
        <LoadingBlock rows={8} />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1">
            {data.models.map((m) => (
              <Checkbox key={m} label={ENGINE_LABEL[m]} checked={!!shown[m]} onChange={(v) => setShown((x) => ({ ...x, [m]: v }))} />
            ))}
          </div>
          <Legend items={[{ label: "Actual", color: ACTUAL }, ...models.map((m) => ({ label: ENGINE_LABEL[m], color: ENGINE_COLOR[m], kind: m === "super" ? ("line" as const) : ("dash" as const) }))]} />
          <div className="mt-2 h-[280px]">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={w.points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={40} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
                <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
                <Tooltip
                  cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const p = payload[0].payload as BacktestCompare["windows"][number]["points"][number];
                    return (
                      <TooltipBox
                        title={date(p.date, "long")}
                        rows={[
                          { name: "Actual", value: num(p.actual), color: ACTUAL },
                          ...models.map((m) => ({ name: ENGINE_LABEL[m], value: num(p[m as Engine], 1), color: ENGINE_COLOR[m], dashed: m !== "super" })),
                        ]}
                      />
                    );
                  }}
                />
                <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2} dot={false} isAnimationActive={false} />
                {models.map((m) => (
                  <Line
                    key={m}
                    dataKey={m}
                    stroke={ENGINE_COLOR[m]}
                    strokeWidth={m === "super" ? 2.25 : 1.5}
                    strokeDasharray={m === "super" ? undefined : "5 3"}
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
                  <Th>Model</Th>
                  <Th align="right">WAPE, this window</Th>
                  <Th align="right">MAE, this window</Th>
                  <Th align="right">Bias, this window</Th>
                  <Th align="right">WAPE, all {role} windows</Th>
                </tr>
              </thead>
              <tbody>
                {data.models.map((m) => (
                  <tr key={m}>
                    <Td>
                      <EngineName engine={m} />
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("wape", w.metrics[m]?.wape)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("mae", w.metrics[m]?.mae)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMetric("bias", w.metrics[m]?.bias)}
                    </Td>
                    <Td align="right" className="num font-semibold">
                      {fmtMetric("wape", data.pooled[m]?.wape)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          <p className="mt-2 text-[12px] text-ink-3">
            {date(w.start, "long")} – {date(w.end, "long")}, {num(data.series)} series. Metrics are daily, per product and location; the chart sums the selection. {data.note}
          </p>
        </div>
      )}
    </Panel>
  );
}

function WeightsPanel({ c }: { c: SuiteCompare }) {
  const specialists = ENGINE_ORDER.filter((e) => e !== "super");
  const at = (e: string, h: number) => c.weights[e].base + (c.weights[e].per_90_days * h) / 90;
  const rows = [1, 30, 60, 90];
  const max = Math.max(...specialists.flatMap((e) => rows.map((h) => Math.abs(at(e, h)))), 0.01);
  return (
    <Panel title="How the specialists are combined" subtitle={`Meta-learner: ${CANDIDATE_LABEL[c.candidates.super.selected] ?? c.candidates.super.selected}. Weight on each engine's forecast, by days ahead`}>
      <Table>
        <thead>
          <tr>
            <Th>Engine</Th>
            {rows.map((h) => (
              <Th key={h} align="right">
                Day {h}
              </Th>
            ))}
          </tr>
        </thead>
        <tbody>
          {specialists.map((e) => (
            <tr key={e}>
              <Td>
                <EngineName engine={e} />
              </Td>
              {rows.map((h) => {
                const v = at(e, h);
                return (
                  <Td key={h} align="right">
                    <span className="inline-flex items-center gap-2">
                      <span className="hidden h-1.5 w-12 rounded-sm bg-sunken sm:block">
                        <span className="block h-1.5 rounded-sm" style={{ width: `${(100 * Math.abs(v)) / max}%`, background: ENGINE_COLOR[e], opacity: v < 0 ? 0.45 : 1 }} />
                      </span>
                      <span className="num">{v.toFixed(3)}</span>
                    </span>
                  </Td>
                );
              })}
            </tr>
          ))}
          <tr>
            <Td className="text-ink-3">Sum of weights</Td>
            {rows.map((h) => (
              <Td key={h} align="right" className="num text-ink-3">
                {specialists.reduce((a, e) => a + at(e, h), 0).toFixed(3)}
              </Td>
            ))}
          </tr>
        </tbody>
      </Table>
      <p className="mt-3 text-[12px] text-ink-3">
        Forecast = Σ weight × engine forecast, with no intercept. A sum near 1 means the ensemble keeps the engines&apos; scale; weights may change with the horizon because the meta-learner
        also sees each forecast multiplied by days-ahead ÷ 90.
      </p>
    </Panel>
  );
}

function MetaPanel({ c }: { c: SuiteCompare }) {
  const meta = c.candidates.super;
  return (
    <Panel title="Meta-learner candidates" subtitle="Each one is fitted at an origin using only earlier origins' out-of-fold forecasts" bodyClassName="p-0">
      <Table>
        <thead>
          <tr>
            <Th>Meta-learner</Th>
            <Th align="right">Validation WAPE</Th>
            <Th align="right">Test WAPE</Th>
          </tr>
        </thead>
        <tbody>
          {meta.candidates.map((m) => (
            <tr key={m.key} className={cx(m.key === meta.selected && "bg-accent-soft/50")}>
              <Td>
                <span className="font-medium">{CANDIDATE_LABEL[m.key] ?? m.algorithm}</span>
                {m.key === meta.selected && (
                  <Badge tone="accent" className="ml-1.5">
                    Selected
                  </Badge>
                )}
                <span className="block max-w-[420px] text-[11.5px] text-ink-3">{m.description}</span>
              </Td>
              <Td align="right" className="num font-semibold">
                {fmtMetric("wape", m.validation.wape)}
              </Td>
              <Td align="right" className="num">
                {fmtMetric("wape", m.test?.wape)}
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
        The meta-learner is selected on validation WAPE. Test WAPE of the others is shown for transparency only; it played no part in the choice.
      </p>
    </Panel>
  );
}
