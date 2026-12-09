export type StockStatus = "critical" | "low" | "healthy" | "overstocked";
export type POStatus = "draft" | "pending" | "approved" | "ordered" | "received" | "cancelled";

export interface PageOf<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: string;
}

export interface Category {
  id: number;
  name: string;
  description: string | null;
  product_count: number;
}

export interface Supplier {
  id: number;
  name: string;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  lead_time_days: number;
  notes: string | null;
  is_active: boolean;
  data_origin: string;
  product_count: number;
  open_po_count: number;
  total_purchased: number;
}

export interface Warehouse {
  id: number;
  code: string;
  name: string;
  city: string | null;
  dataset_store_id: number | null;
  is_active: boolean;
  data_origin: string;
  stock_units: number;
  stock_value: number;
}

export interface Product {
  id: number;
  sku: string;
  name: string;
  description: string | null;
  category_id: number | null;
  category_name: string | null;
  supplier_id: number | null;
  supplier_name: string | null;
  default_warehouse_id: number | null;
  default_warehouse_name: string | null;
  selling_price: number;
  purchase_price: number;
  min_stock: number;
  max_stock: number | null;
  reorder_threshold: number;
  lead_time_days: number | null;
  effective_lead_time: number | null;
  order_multiple: number;
  dataset_item_id: number | null;
  is_active: boolean;
  data_origin: string;
  on_hand: number;
  stock_value: number;
  status: StockStatus | null;
  created_at: string;
  updated_at: string;
}

export interface InventoryRow {
  product_id: number;
  warehouse_id: number;
  sku: string;
  product_name: string;
  category: string | null;
  warehouse_name: string;
  on_hand: number;
  incoming: number;
  unit_cost: number;
  stock_value: number;
  reorder_point: number | null;
  days_of_cover: number | null;
  status: StockStatus | null;
  updated_at: string | null;
}

export interface Movement {
  id: number;
  product_id: number;
  sku: string;
  product_name: string;
  warehouse_id: number;
  warehouse_name: string;
  movement_type: string;
  quantity: number;
  balance_after: number;
  unit_cost: number | null;
  reference_type: string | null;
  reference_id: number | null;
  reason: string | null;
  business_date: string;
  created_by: string | null;
  data_origin: string;
  created_at: string;
}

export interface Recommendation {
  product_id: number;
  warehouse_id: number;
  sku: string;
  product_name: string;
  category: string | null;
  supplier_id: number | null;
  supplier_name: string | null;
  warehouse_name: string;
  on_hand: number;
  incoming: number;
  inventory_position: number;
  lead_time_days: number;
  review_period_days: number;
  forecast_method: string;
  avg_daily_demand: number;
  demand_lead_time: number;
  demand_30d: number;
  safety_stock: number;
  reorder_point: number;
  order_up_to: number;
  recommended_qty: number;
  recommended_cost: number;
  days_of_cover: number | null;
  days_to_stockout: number | null;
  stockout_date: string | null;
  reorder_by: string | null;
  excess_units: number;
  excess_value: number;
  stockout_risk: number | null;
  overstock_risk: number | null;
  status: StockStatus;
  reason: string;
  unit_cost: number;
}

export interface POItem {
  id: number;
  product_id: number;
  sku: string;
  product_name: string;
  quantity_ordered: number;
  quantity_received: number;
  unit_cost: number;
  line_total: number;
}

export interface PurchaseOrder {
  id: number;
  po_number: string;
  supplier_id: number;
  supplier_name: string;
  warehouse_id: number;
  warehouse_name: string;
  status: POStatus;
  order_date: string;
  expected_date: string | null;
  received_date: string | null;
  notes: string | null;
  source: string;
  data_origin: string;
  total_cost: number;
  total_units: number;
  items: POItem[];
  allowed_transitions: string[];
  created_at: string;
  updated_at: string;
}

export interface Insight {
  kind: string;
  severity: "info" | "warning" | "critical" | "positive";
  title: string;
  message: string;
  product_id: number | null;
  facts: Record<string, unknown>;
}

export interface Notification {
  id: number;
  kind: string;
  severity: string;
  title: string;
  message: string;
  link: string | null;
  is_read: boolean;
  created_at: string;
}

export interface Settings {
  business_name: string;
  currency: string;
  timezone: string;
  business_date: string;
  default_forecast_horizon: number;
  forecast_interval: 80 | 95;
  service_level: number;
  safety_stock_method: "service_level" | "days_of_cover";
  safety_stock_days: number;
  review_period_days: number;
  overstock_days: number;
  low_stock_buffer_pct: number;
  include_draft_po_as_incoming: boolean;
  allow_negative_stock: boolean;
}

export interface Metrics {
  mae: number;
  rmse: number;
  wape: number;
  smape: number;
  bias: number;
}

export interface ModelVersion {
  id: number;
  version: string;
  name: string;
  algorithm: string | null;
  candidate: string | null;
  status: "training" | "active" | "archived" | "failed";
  dataset_name: string | null;
  dataset_source: string | null;
  training_records: number | null;
  train_start: string | null;
  train_end: string | null;
  validation_start: string | null;
  validation_end: string | null;
  trained_at: string | null;
  created_at: string;
  duration_seconds: number | null;
  trigger: string;
  error: string | null;
  metrics: Partial<Metrics>;
  validation_metrics?: Metrics | null;
  test_start?: string | null;
  test_end?: string | null;
  engine: Engine;
  engine_title: string;
  suite: string | null;
  benchmark: Benchmark;
  dataset_key: string | null;
  horizon_days: number;
  deployable: boolean;
  params?: Record<string, unknown>;
  details?: ModelDetails;
}

export interface ModelDetails {
  comparison: Record<string, { algorithm: string; overall: Metrics; folds: Metrics[]; by_horizon: Record<string, Metrics>; test?: Metrics; description?: string; fold_dates?: string[]; fit_seconds?: number }>;
  intervals: { method: string };
  interval_coverage: { coverage80: number; coverage95: number; oos_coverage80?: number; oos_coverage95?: number };
  feature_importance: Record<string, number>;
  validation: {
    scheme: string;
    start?: string;
    end?: string;
    test_start?: string;
    test_end?: string;
    folds: { fold?: number; origin?: string; role?: string; train_end: string; test_start: string; test_end: string }[];
  };
  training: { records: number; series: number; stores: number; items: number; train_start: string; train_end: string; feature_rows: number };
  metrics_by_horizon: Record<string, Metrics>;
  environment: Record<string, string>;
  selected_candidate: string;
  dataset: Record<string, string>;
  feature_descriptions?: Record<string, string>;
  leakage_guard?: string;
  horizon_days?: number;
  supported_horizons?: number[];
  title?: string;
  summary?: string;
  description?: string;
  features?: string[];
  weights?: Weights;
  components?: Record<string, string>;
  verdict?: Verdict;
  validation_metrics?: Metrics;
  test_metrics?: Metrics;
  metrics_by_window?: Record<string, Metrics & { total_wape: number }>;
  production_selected?: boolean;
  dataset_profile?: { records: number; days: number; stores: number; items: number; date_start: string; date_end: string; total_units: number; cleaning: Record<string, unknown> };
}

/* ---------------- four-engine architecture ---------------- */
export type Engine = "baseline" | "seasonal" | "trend" | "product" | "super";
export type Benchmark = "public" | "business" | "synthetic";
export type Weights = Record<string, { base: number; per_90_days: number }>;

export interface Verdict {
  best_individual_on_test: string;
  super_test_wape: number;
  best_individual_test_wape: number;
  improvement_points: number;
  super_is_better: boolean;
  statement: string;
}

export interface ModelInfo {
  id: number;
  version: string;
  name: string;
  engine: Engine;
  suite: string | null;
  algorithm: string | null;
  candidate: string | null;
  status: ModelVersion["status"];
  benchmark: Benchmark;
  dataset: string | null;
  trained_at: string | null;
  training_version: string;
  horizon_days: number;
  supported_horizons: number[];
  data_source: string;
  test_wape: number | null;
  last_sale_date?: string | null;
  history_gap_days?: number | null;
  history_warning?: string | null;
}

export interface EnginePoint {
  date: string;
  step: number;
  predicted_units: number;
  lo80?: number;
  hi80?: number;
  lo95?: number;
  hi95?: number;
}

export interface EngineForecast {
  engine: Engine | "production";
  points: EnginePoint[];
  totals: { days: number; units: number; lo80?: number; hi80?: number; lo95?: number; hi95?: number }[];
  model: ModelInfo | null;
  interval_note: string;
  methods?: string[];
}

export interface CompareForecast {
  business_date: string;
  horizon: number;
  suite: string;
  series: number;
  compute_seconds: number;
  history: { date: string; actual: number }[];
  engines: Record<"seasonal" | "trend" | "product" | "super", EngineForecast>;
  production: EngineForecast;
  weights: Weights | null;
  meta_learner: string | null;
}

export interface SuiteSummary {
  suite: string;
  benchmark: Benchmark;
  created_at: string;
  dataset: string | null;
  dataset_key: string | null;
  duration_seconds: number;
  budget: string | null;
  /** Lowest validation WAPE in the suite: the promotion policy's challenger, not necessarily deployed. */
  production: Engine;
  verdict: Verdict;
  validation_period: { start: string; end: string };
  test_period: { start: string; end: string };
  versions: Record<string, string>;
  test_wape: Record<string, number>;
  validation_wape: Record<string, number>;
}

export interface CompareRow {
  model: Engine;
  title: string;
  algorithm: string;
  candidate: string;
  version: string | null;
  model_id: number | null;
  status: string | null;
  validation: Metrics;
  test: Metrics;
  by_horizon: Record<string, Metrics>;
  windows: Record<string, Metrics & { total_wape: number }>;
  folds: Record<string, Metrics & { role: string }>;
  rank: number;
}

export interface CandidateRow {
  key: string;
  algorithm: string;
  description: string;
  validation: Metrics;
  test?: Metrics;
  fit_seconds?: number;
}

export interface SuiteCompare extends SuiteSummary {
  origins: { origin: string; role: string; train_end: string; test_start: string; test_end: string }[];
  rows: CompareRow[];
  candidates: Record<string, { selected: string; candidates: CandidateRow[] }>;
  weights: Weights;
  /** How the suite's lowest-validation model (`production`) relates to the promotion policy. */
  production_rule: string;
  /** The model actually serving production forecasts, when it belongs to this suite or is the original model. */
  deployed: { engine: Engine; version: string } | null;
  training: { records: number; series: number; stores: number; items: number; train_start: string; train_end: string; has_known_covariate: boolean; has_categories: boolean };
  environment: Record<string, string | null>;
  baseline_note: string;
}

export interface PromotionDecision {
  id: number;
  created_at: string;
  trigger: "suite" | "retrain" | "manual";
  outcome: "promote" | "retain" | "manual" | "ineligible";
  suite: string | null;
  benchmark: Benchmark | null;
  incumbent_version: string | null;
  incumbent_engine: Engine | null;
  challenger_version: string | null;
  challenger_engine: Engine | null;
  selected_version: string | null;
  margin_wape: number | null;
  require_every_window: boolean | null;
  improvement_wape: number | null;
  validation: Record<string, { wape: number; windows: number[] } | null> | null;
  reason: string;
  actor: string | null;
}

export interface DecisionsView {
  policy: { margin_wape: number; require_every_window: boolean; rule: string; uses: string };
  items: PromotionDecision[];
}

export interface TrainingJob {
  id: number;
  dataset_key: string;
  benchmark: Benchmark;
  budget: string;
  status: "running" | "completed" | "failed";
  stage: string | null;
  progress: number;
  suite: string | null;
  production: string | null;
  message: string | null;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface DatasetRow {
  key: string;
  name: string;
  kind: "public" | "business" | "synthetic_retail" | "synthetic_urban";
  kind_label: string;
  benchmark: Benchmark;
  synthetic: boolean;
  seed: number | null;
  config: Record<string, unknown> | null;
  summary: Record<string, unknown>;
  created_at: string;
  models: number;
  deployable: boolean;
  label: string | null;
  provenance?: Record<string, unknown> | null;
  path?: string | null;
}

export interface BacktestCompare {
  suite: string;
  benchmark: Benchmark;
  role: "test" | "validation";
  series: number;
  models: Engine[];
  labels: Record<string, string>;
  pooled: Record<string, Metrics>;
  windows: { start: string; end: string; metrics: Record<string, Metrics>; points: ({ date: string; actual: number } & Partial<Record<Engine, number>>)[] }[];
  note: string;
}

/* ---------- intelligence pages ---------- */
export interface SeasonalIntel {
  business_date: string;
  model: ModelInfo;
  weekday: { day: string; index: number }[];
  months: { month: string; index: number | null }[];
  holiday: { holiday_days: number; holiday_index: number | null; note: string };
  series: { date: string; actual?: number; forecast?: number; last_year?: number }[];
  outlook: { month: string; days: number; forecast: number; last_year: number | null; change_vs_last_year_pct: number | null }[];
  products: {
    product_id: number;
    name: string;
    category: string;
    forecast_30: number;
    forecast_90: number;
    last_year_30: number;
    last_year_90: number;
    last_30: number;
    change_vs_last_year_pct: number | null;
    change_vs_last_30_pct: number | null;
    peak_month: string | null;
    low_month: string | null;
    seasonality_strength: number | null;
  }[];
  history_window: { start: string; end: string; full_years: number[] };
}

export type TrendClass = "growing" | "stable" | "declining";

export interface TrendIntel {
  business_date: string;
  model: ModelInfo;
  threshold_pct: number;
  counts: Record<TrendClass, number>;
  products: {
    product_id: number;
    name: string;
    category: string;
    last_28: number;
    previous_28: number;
    momentum_28_pct: number | null;
    last_91: number;
    same_91_last_year: number;
    yoy_91_pct: number | null;
    weekly_slope_units: number;
    forecast_90: number;
    same_90_last_year: number;
    forecast_vs_last_year_pct: number | null;
    trend: TrendClass;
  }[];
  weekly: { week: string; actual?: number; rolling_13w?: number | null; forecast?: number }[];
  years: { year: number; units: number; days: number; avg_daily: number }[];
  note: string;
}

export interface ProductIntel {
  business_date: string;
  horizon: number;
  model: ModelInfo;
  total_forecast: number;
  products: {
    product_id: number;
    name: string;
    sku: string;
    category: string;
    forecast_7: number;
    forecast_30: number;
    forecast_90: number;
    forecast: number;
    forecast_revenue: number;
    share_pct: number;
    recent: number | null;
    change_vs_recent_pct: number | null;
    volatility_cv: number | null;
    zero_days_pct: number;
    rank: number;
  }[];
  locations: { warehouse_id: number | null; name: string | null; forecast: number; share_pct: number; last_30: number }[] | null;
}

export interface RegistryView {
  engines: Record<Engine, { engine: Engine; title: string; versions: number; latest: Record<string, ModelVersion | undefined> }>;
  datasets: { key: string; name: string | null; benchmark: Benchmark }[];
  baseline_eval: Record<
    string,
    { suite: string; validation: Metrics; test: Metrics; validation_period: { start: string; end: string }; test_period: { start: string; end: string }; records: number; trained_at: string }
  >;
  suites: SuiteSummary[];
  deployed_suite: string | null;
  active: ModelVersion | null;
  training: boolean;
  benchmarks: Record<Benchmark, string>;
}
