"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { Badge, EmptyState, ErrorState } from "@/components/ui";
import { SERIES } from "@/components/charts";
import type { Benchmark, Engine, Metrics, ModelInfo } from "@/lib/types";

/** Colour follows the engine on every page (never its rank). Actual demand keeps SERIES[0]. */
export const ENGINE_COLOR: Record<Engine, string> = {
  super: SERIES[1],
  seasonal: SERIES[2],
  trend: SERIES[3],
  product: SERIES[4],
  baseline: SERIES[5],
};

export const ENGINE_LABEL: Record<Engine, string> = {
  baseline: "Original model",
  seasonal: "Seasonal engine",
  trend: "Trend engine",
  product: "Product engine",
  super: "Super Model",
};

export const ENGINE_NUMBER: Record<Engine, string> = {
  baseline: "Baseline",
  seasonal: "Engine 01",
  trend: "Engine 02",
  product: "Engine 03",
  super: "Engine 04",
};

export const ENGINE_ORDER = ["seasonal", "trend", "product", "super"] as const satisfies readonly Engine[];
export type SuiteEngine = (typeof ENGINE_ORDER)[number];

export const CANDIDATE_LABEL: Record<string, string> = {
  sarimax: "SARIMAX",
  ets: "Exponential smoothing",
  xgboost_calendar: "XGBoost (calendar)",
  lightgbm: "LightGBM",
  xgboost: "XGBoost",
  random_forest: "Random forest",
  catboost: "CatBoost",
  gradient_boosting: "Gradient boosting",
  ridge: "Ridge regression",
  elasticnet: "ElasticNet",
  weighted_average: "Weighted average",
  xgboost_global: "XGBoost (global, recursive)",
  seasonal_naive: "Seasonal naive",
  moving_average_30: "30-day moving average",
  seasonal_profile: "Seasonal profile",
};

export const BENCHMARK_LABEL: Record<Benchmark, string> = {
  public: "Public dataset",
  business: "Business data",
  synthetic: "Synthetic",
};

export function BenchmarkBadge({ benchmark }: { benchmark: Benchmark }) {
  const tone = {
    public: "accent",
    business: "good",
    synthetic: "warn",
  } as const;
  return <Badge tone={tone[benchmark]}>{BENCHMARK_LABEL[benchmark]}</Badge>;
}

export function EngineSwatch({ engine }: { engine: Engine }) {
  return <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-sm" style={{ background: ENGINE_COLOR[engine] }} />;
}

export function EngineName({ engine, numbered }: { engine: Engine; numbered?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <EngineSwatch engine={engine} />
      <span>
        {numbered && <span className="text-ink-3">{ENGINE_NUMBER[engine]} · </span>}
        {ENGINE_LABEL[engine]}
      </span>
    </span>
  );
}

export const fmtMetric = (k: keyof Metrics, v: number | undefined | null) =>
  v === undefined || v === null
    ? "—"
    : k === "bias"
      ? `${v > 0 ? "+" : ""}${v.toFixed(2)}%`
      : k === "wape" || k === "smape"
        ? `${v.toFixed(2)}%`
        : v.toFixed(2);

export const METRIC_KEYS: {
  key: keyof Metrics;
  label: string;
  help: string;
}[] = [
  {
    key: "wape",
    label: "WAPE",
    help: "Total absolute error as a share of total actual units. The selection metric.",
  },
  {
    key: "smape",
    label: "sMAPE",
    help: "Symmetric percentage error per day, averaged.",
  },
  {
    key: "mae",
    label: "MAE",
    help: "Average absolute daily miss, in units per product-location.",
  },
  {
    key: "rmse",
    label: "RMSE",
    help: "Like MAE but penalises large misses more.",
  },
  {
    key: "bias",
    label: "Bias",
    help: "Net over- or under-forecast as a share of actual units; positive = over-forecast.",
  },
];

/** Shown when the sales history ends well before the business date, so forecasts from it are not meaningful. */
export function HistoryWarning({ model }: { model?: Pick<ModelInfo, "history_warning"> | null }) {
  if (!model?.history_warning) return null;
  return (
    <p role="alert" className="mb-4 flex items-start gap-2 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-[13px] text-warn-ink">
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>
        {model.history_warning}{" "}
        <Link href="/settings" className="font-medium underline">
          Open settings
        </Link>
      </span>
    </p>
  );
}

/** One line naming the model behind a page's numbers: engine, algorithm, version, data source, test error. */
export function ModelStrip({ model, businessDate }: { model: ModelInfo; businessDate?: string }) {
  return (
    <>
      <HistoryWarning model={model} />
      <p className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-ink-3">
        <span className="font-medium text-ink-2">
          <EngineName engine={model.engine} numbered />
        </span>
        <span>{model.algorithm}</span>
        <span className="mono">{model.version}</span>
        <BenchmarkBadge benchmark={model.benchmark} />
        <span>trained on {model.dataset}</span>
        {model.test_wape != null && <span>test WAPE {model.test_wape.toFixed(2)}%</span>}
        {businessDate && <span>forecast origin {businessDate}</span>}
      </p>
    </>
  );
}

/** Error display shared by the engine pages: explains a missing suite or an uncovered product instead of a raw error. */
export function EngineError({ error, onRetry }: { error: string; onRetry?: () => void }) {
  if (error.includes("no four-engine suite"))
    return (
      <EmptyState
        title="No four-engine suite trained yet"
        message="Train the engines from the model registry to see this view."
        action={
          <Link href="/models" className="text-[13px] font-medium text-accent hover:underline">
            Open the model registry
          </Link>
        }
      />
    );
  if (error.includes("not part of")) return <EmptyState title="Not covered by the engines" message={error} />;
  return <ErrorState message={error} onRetry={onRetry} />;
}
