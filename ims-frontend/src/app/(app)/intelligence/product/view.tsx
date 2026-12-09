"use client";

import Link from "next/link";
import { useState } from "react";
import { EngineComparePanel } from "@/components/engine-compare";
import { ENGINE_COLOR, EngineError, ModelStrip } from "@/components/engines";
import { usePageTitle } from "@/components/page-title";
import { ScopeFilters, useScope } from "@/components/scope";
import { cx, Delta, LoadingBlock, PageHeader, Panel, Table, Td, Th } from "@/components/ui";
import { date, money, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { ProductIntel } from "@/lib/types";

type SortKey = "forecast" | "forecast_revenue" | "change_vs_recent_pct" | "volatility_cv" | "zero_days_pct";

export default function ProductIntelView() {
  usePageTitle("Product demand intelligence");
  const s = useScope(30);
  const [sort, setSort] = useState<string>("-forecast");
  const { data, error, loading, reload } = useApi<ProductIntel>("/intelligence/product", {
    product_id: s.product,
    warehouse_id: s.location,
    horizon: s.horizon,
  });
  const key = sort.replace(/^-/, "") as SortKey;
  const dir = sort.startsWith("-") ? -1 : 1;
  const rows = [...(data?.products ?? [])].sort((a, b) => dir * ((a[key] ?? -Infinity) - (b[key] ?? -Infinity)));
  const top = data?.products[0]?.share_pct ?? 1;

  return (
    <>
      <PageHeader
        title="Product demand intelligence"
        description="Product-level demand from Engine 03 (Product): rankings, revenue at stake, how demand splits across locations and how predictable each product is."
      />
      <ScopeFilters s={s} />
      {error ? (
        <EngineError error={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={10} />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <ModelStrip model={data.model} businessDate={date(data.business_date, "long")} />

          {data.locations && (
            <Panel className="mb-4" title={`${s.productName ?? "Product"} by location, next ${data.horizon} days`} subtitle="Product engine forecast per location, against units sold in the last 30 days" bodyClassName="p-0">
              <Table>
                <thead>
                  <tr>
                    <Th>Location</Th>
                    <Th align="right">Last 30 d</Th>
                    <Th align="right">Forecast</Th>
                    <Th>Share of this product</Th>
                  </tr>
                </thead>
                <tbody>
                  {data.locations.map((l) => (
                    <tr key={l.warehouse_id ?? l.name}>
                      <Td className="font-medium">{l.name ?? "Unmapped location"}</Td>
                      <Td align="right" className="num">
                        {num(l.last_30)}
                      </Td>
                      <Td align="right" className="num font-medium">
                        {num(l.forecast)}
                      </Td>
                      <Td>
                        <ShareBar pct={l.share_pct} max={data.locations![0].share_pct} />
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Panel>
          )}

          <Panel
            title={`Product ranking, next ${data.horizon} days`}
            subtitle={`${s.locationName ?? "All locations"}: ${num(data.total_forecast)} units forecast in total. Click a column to sort`}
            bodyClassName="p-0"
          >
            <Table>
              <thead>
                <tr>
                  <Th align="right">Rank</Th>
                  <Th>Product</Th>
                  <Th align="right" sortKey="forecast" sort={sort} onSort={setSort}>
                    Forecast
                  </Th>
                  <Th>Share</Th>
                  <Th align="right" sortKey="forecast_revenue" sort={sort} onSort={setSort}>
                    Revenue
                  </Th>
                  <Th align="right">Previous {data.horizon} d</Th>
                  <Th align="right" sortKey="change_vs_recent_pct" sort={sort} onSort={setSort}>
                    Change
                  </Th>
                  <Th align="right" sortKey="volatility_cv" sort={sort} onSort={setSort}>
                    Volatility
                  </Th>
                  <Th align="right" sortKey="zero_days_pct" sort={sort} onSort={setSort}>
                    Zero days
                  </Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.product_id} className={cx(String(p.product_id) === s.product && "bg-accent-soft/50")}>
                    <Td align="right" className="num text-ink-3">
                      {p.rank}
                    </Td>
                    <Td>
                      <button type="button" onClick={() => s.set("product", String(p.product_id))} className="text-left font-medium hover:text-accent hover:underline">
                        {p.name}
                      </button>
                      <span className="block text-[11.5px] text-ink-3">
                        <span className="mono">{p.sku}</span> · {p.category}
                      </span>
                    </Td>
                    <Td align="right" className="num font-medium">
                      {num(p.forecast)}
                    </Td>
                    <Td>
                      <ShareBar pct={p.share_pct} max={top} />
                    </Td>
                    <Td align="right" className="num">
                      {money(p.forecast_revenue, { compact: true })}
                    </Td>
                    <Td align="right" className="num">
                      {num(p.recent)}
                    </Td>
                    <Td align="right">
                      <Delta value={p.change_vs_recent_pct} />
                    </Td>
                    <Td align="right" className="num">
                      {p.volatility_cv != null ? p.volatility_cv.toFixed(2) : "—"}
                    </Td>
                    <Td align="right" className="num">
                      {p.zero_days_pct.toFixed(1)}%
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
              Revenue = forecast units × current list price. Volatility is the coefficient of variation of daily sales over the last 91 days (higher is harder to forecast); zero
              days is the share of those days with no sales. Click a product name to see it by location and compare all engines.{" "}
              <Link href="/forecasting" className="text-accent hover:underline">
                Open the Forecasting Centre
              </Link>
            </p>
          </Panel>

          {s.product && <EngineComparePanel className="mt-4" product={s.product} location={s.location} horizon={s.horizon} scope={s.scope} />}
        </div>
      )}
    </>
  );
}

function ShareBar({ pct, max }: { pct: number; max: number }) {
  return (
    <span className="flex items-center gap-2">
      <span className="h-1.5 w-20 rounded-sm bg-sunken">
        <span className="block h-1.5 rounded-sm" style={{ width: `${Math.min(100, (100 * pct) / (max || 1))}%`, background: ENGINE_COLOR.product }} />
      </span>
      <span className="num text-[12px] text-ink-2">{pct.toFixed(1)}%</span>
    </span>
  );
}
