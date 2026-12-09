"use client";

import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { compactNum, date, num } from "@/lib/format";
import { ACTUAL, AXIS_TICK, FORECAST, LAST_YEAR, Legend, TooltipBox } from "./charts";
import { Table, Td, Th } from "./ui";

export interface ForecastPoint {
  date: string;
  actual?: number;
  forecast?: number;
  lo80?: number;
  hi80?: number;
  lo95?: number;
  hi95?: number;
  last_year?: number | null;
}

export function ForecastChart({
  points,
  interval = 80,
  showLastYear = false,
  height = 320,
  origin,
}: {
  points: ForecastPoint[];
  interval?: 80 | 95;
  showLastYear?: boolean;
  height?: number;
  origin?: string;
}) {
  const lo = interval === 80 ? "lo80" : "lo95";
  const hi = interval === 80 ? "hi80" : "hi95";
  return (
    <div>
      <Legend
        items={[
          { label: "Actual sales", color: ACTUAL },
          { label: "Forecast", color: FORECAST, kind: "dash" },
          { label: `${interval}% prediction interval`, color: FORECAST, kind: "band" },
          ...(showLastYear ? [{ label: "Same days last year", color: LAST_YEAR }] : []),
        ]}
      />
      <div className="mt-2" style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="date" tick={AXIS_TICK} tickFormatter={(v) => date(v)} minTickGap={40} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
            <YAxis tick={AXIS_TICK} tickFormatter={compactNum} width={44} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const p = payload[0].payload as ForecastPoint;
                const rows = [];
                if (p.actual !== undefined) rows.push({ name: "Actual", value: num(p.actual), color: ACTUAL });
                if (p.forecast !== undefined) {
                  rows.push({ name: "Forecast", value: num(p.forecast, 1), color: FORECAST, dashed: true });
                  rows.push({ name: `${interval}% interval`, value: `${num(p[lo] ?? 0)}–${num(p[hi] ?? 0)}` });
                }
                if (showLastYear && p.last_year !== undefined && p.last_year !== null) rows.push({ name: "Last year", value: num(p.last_year), color: LAST_YEAR });
                return <TooltipBox title={date(p.date, "long")} rows={rows} footer={p.forecast !== undefined ? "Prediction, not a guaranteed outcome" : undefined} />;
              }}
            />
            <Area dataKey={(r: ForecastPoint) => (r.forecast !== undefined ? [r[lo], r[hi]] : null)} stroke="none" fill={FORECAST} fillOpacity={0.15} isAnimationActive={false} />
            {showLastYear && <Line dataKey="last_year" stroke={LAST_YEAR} strokeWidth={1.5} dot={false} isAnimationActive={false} />}
            <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line dataKey="forecast" stroke={FORECAST} strokeWidth={2} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
            {origin && <ReferenceLine x={origin} stroke="#9a9da5" strokeDasharray="2 3" label={{ value: "Today", position: "insideTopLeft", fontSize: 11, fill: "#7a7d86" }} />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

/** Accessible table view of the forecast part of a series. */
export function ForecastTable({ points, interval = 80 }: { points: ForecastPoint[]; interval?: 80 | 95 }) {
  const rows = points.filter((p) => p.forecast !== undefined);
  const lo = interval === 80 ? "lo80" : "lo95";
  const hi = interval === 80 ? "hi80" : "hi95";
  return (
    <Table className="max-h-[360px] overflow-y-auto">
      <thead>
        <tr>
          <Th>Date</Th>
          <Th align="right">Forecast units</Th>
          <Th align="right">{interval}% low</Th>
          <Th align="right">{interval}% high</Th>
          <Th align="right">Last year</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={p.date}>
            <Td className="num">{date(p.date, "long")}</Td>
            <Td align="right" className="num font-medium">
              {num(p.forecast, 1)}
            </Td>
            <Td align="right" className="num text-ink-2">
              {num(p[lo])}
            </Td>
            <Td align="right" className="num text-ink-2">
              {num(p[hi])}
            </Td>
            <Td align="right" className="num text-ink-2">
              {num(p.last_year ?? null)}
            </Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
