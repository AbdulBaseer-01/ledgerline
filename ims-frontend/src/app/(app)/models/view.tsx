"use client";

import { CircleCheck, Info as InfoIcon, Loader2, Play, RefreshCw, TriangleAlert } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AXIS_TICK, Legend, SERIES, TooltipBox } from "@/components/charts";
import {
  BENCHMARK_LABEL,
  BenchmarkBadge,
  CANDIDATE_LABEL,
  ENGINE_COLOR,
  ENGINE_LABEL,
  ENGINE_NUMBER,
  EngineName,
  fmtMetric as fmt,
  METRIC_KEYS as METRIC_HELP,
} from "@/components/engines";
import { usePageTitle } from "@/components/page-title";
import { JobBanner, TrainSuiteModal, useTrainingJobs } from "@/components/training";
import {
  Badge,
  Button,
  cx,
  EmptyState,
  ErrorState,
  InlineError,
  LoadingBlock,
  Modal,
  PageHeader,
  Panel,
  Select,
  Table,
  Tabs,
  Td,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { date, dateTime, num } from "@/lib/format";
import { useApi, useMutation } from "@/lib/hooks";
import type { Benchmark, DecisionsView, Engine, Metrics, ModelVersion, RegistryView, SuiteCompare } from "@/lib/types";

type Tab = "registry" | "compare" | "original" | "versions";
const ALL_ENGINES: Engine[] = ["baseline", "seasonal", "trend", "product", "super"];
const ENGINE_ALGOS: Record<Engine, string> = {
  baseline: "XGBoost, seasonal naive, moving average, seasonal profile",
  seasonal: "SARIMAX, exponential smoothing, XGBoost with calendar features",
  trend: "LightGBM, XGBoost, random forest",
  product: "CatBoost, random forest, gradient boosting",
  super: "Ridge, ElasticNet, weighted average (stacking meta-learners)",
};

export default function ModelsView() {
  usePageTitle("Model registry");
  const toast = useToast();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const tab = (["registry", "compare", "original", "versions"].includes(params.get("tab") ?? "") ? params.get("tab") : "registry") as Tab;
  const setTab = (t: Tab) => {
    const next = new URLSearchParams(params.toString());
    if (t === "registry") next.delete("tab");
    else next.set("tab", t);
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  };
  const [version, setVersion] = useState(0);
  const refresh = () => setVersion((v) => v + 1);
  const reg = useApi<RegistryView>("/models/registry", { v: version });
  const list = useApi<{ items: ModelVersion[]; training: boolean }>("/models", { v: version });
  const jobs = useTrainingJobs(refresh);
  const [confirm, setConfirm] = useState(false);
  const [trainSuite, setTrainSuite] = useState(false);
  const m = useMutation();
  const baselineTraining = list.data?.items.find((x) => x.status === "training" && x.engine === "baseline");

  // the original model retrains in its own background thread: poll while it runs and report when it ends
  const wasTraining = useRef(false);
  useEffect(() => {
    if (!baselineTraining) {
      if (wasTraining.current) {
        wasTraining.current = false;
        const latest = list.data?.items.filter((x) => x.engine === "baseline")[0];
        if (latest?.status === "failed") toast(`Training failed: ${latest.error ?? "see the version list"}`, "crit");
        else if (latest?.status === "active") toast(`Model ${latest.version} trained and activated`);
        else if (latest) toast(`Model ${latest.version} trained; the production model was kept`);
        refresh();
      }
      return;
    }
    wasTraining.current = true;
    const id = setInterval(list.reload, 3000);
    return () => clearInterval(id);
  }, [baselineTraining, list.reload, list.data, toast]);

  const retrain = async () => {
    const r = await m.run(() => api<ModelVersion>("/models/retrain", { method: "POST" }));
    if (r) {
      setConfirm(false);
      toast(`Training ${r.version} started`);
      list.reload();
    }
  };
  const activate = async (mv: ModelVersion) => {
    const r = await m.run(() => api<ModelVersion>(`/models/${mv.id}/activate`, { method: "POST" }));
    if (r) {
      toast(`${r.version} is now the production model; forecasts regenerated`);
      refresh();
    } else toast("Could not activate that version", "crit");
  };
  const busy = jobs.training || !!baselineTraining;
  const prod = reg.data?.active;

  return (
    <>
      <PageHeader
        title="Model registry"
        description="The original model and the four forecasting engines: what each one is, what it was trained on, how it was evaluated and which one serves the application's forecasts."
        actions={
          <>
            <Button icon={<RefreshCw className={cx("size-4", baselineTraining && "animate-spin")} />} disabled={busy} onClick={() => setConfirm(true)}>
              {baselineTraining ? "Training…" : "Retrain original model"}
            </Button>
            <Button variant="primary" icon={<Play className="size-4" />} disabled={busy} onClick={() => setTrainSuite(true)}>
              {jobs.training ? "Training engines…" : "Train engines"}
            </Button>
          </>
        }
      />

      {jobs.running && <JobBanner job={jobs.running} />}
      {baselineTraining && (
        <div role="status" className="mb-4 flex items-start gap-3 rounded-lg border border-accent/30 bg-accent-soft px-4 py-3 text-[13px]">
          <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-accent" aria-hidden />
          <div>
            <p className="font-medium">Training {baselineTraining.version}</p>
            <p className="text-ink-2">Backtesting four candidate models and refitting the best one on all history before the business date. This usually takes about a minute.</p>
          </div>
        </div>
      )}

      {prod && (
        <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-line bg-surface px-4 py-3 text-[13px]">
          <CircleCheck className="size-4 text-good" aria-hidden />
          <span className="font-medium">Production model:</span>
          <EngineName engine={prod.engine} numbered />
          <span className="text-ink-2">{prod.algorithm}</span>
          <span className="mono text-[12px] text-ink-3">{prod.version}</span>
          <BenchmarkBadge benchmark={prod.benchmark} />
          {prod.metrics.wape != null && <span className="text-ink-2">test WAPE {fmt("wape", prod.metrics.wape)}</span>}
        </div>
      )}

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "registry", label: "Engines" },
          { value: "compare", label: "Evaluation comparison" },
          { value: "original", label: "Original model" },
          { value: "versions", label: "All versions", count: list.data?.items.length },
        ]}
      />
      <div className="mt-4">
        {tab === "registry" && <RegistryTab reg={reg} onCompare={() => setTab("compare")} />}
        {tab === "compare" && <CompareTab suites={reg.data?.suites ?? []} deployed={reg.data?.deployed_suite ?? null} />}
        {tab === "original" && <OriginalTab list={list.data?.items} prodId={prod?.id} />}
        {tab === "versions" && <VersionsTab list={list} busy={m.busy} onActivate={activate} />}
      </div>

      <Modal
        open={confirm}
        onClose={() => setConfirm(false)}
        title="Retrain the original model?"
        footer={
          <>
            <Button onClick={() => setConfirm(false)}>Cancel</Button>
            <Button variant="primary" busy={m.busy} onClick={retrain}>
              Start training
            </Button>
          </>
        }
      >
        <div className="space-y-2 text-[13px] text-ink-2">
          <p>
            Training uses all daily sales in the database before the business date: the source dataset plus sales recorded in the app. The same backtest runs
            again, so the new version&apos;s metrics are directly comparable.
          </p>
          <p>
            The new version becomes active only if the original model is in production and its holdout WAPE is no more than 0.5 points worse. Otherwise it is
            kept as an archived version.
          </p>
        </div>
        <InlineError message={m.error} />
      </Modal>
      <TrainSuiteModal open={trainSuite} onClose={() => setTrainSuite(false)} onStarted={() => jobs.reload()} />
    </>
  );
}

/* ---------------- Engines tab ---------------- */
function RegistryTab({ reg, onCompare }: { reg: ReturnType<typeof useApi<RegistryView>>; onCompare: () => void }) {
  const [pick, setPick] = useState<string | null>(null);
  if (reg.error) return <ErrorState message={reg.error} onRetry={reg.reload} />;
  if (!reg.data) return <LoadingBlock rows={8} />;
  const r = reg.data;
  const available = r.datasets.filter((d) => ALL_ENGINES.some((e) => r.engines[e]?.latest[d.key]));
  const ds = available.find((d) => d.key === pick) ?? available[0];
  const key = ds?.key ?? "public";
  const bench: Benchmark = ds?.benchmark ?? "public";
  const rows = ALL_ENGINES.map((e) => ({ e, mv: r.engines[e]?.latest[key] }));
  const be = r.baseline_eval[key];
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Select aria-label="Dataset" value={key} onChange={(e) => setPick(e.target.value)} className="w-auto min-w-[300px]">
          {available.map((d) => (
            <option key={d.key} value={d.key}>
              {BENCHMARK_LABEL[d.benchmark]}: {d.name ?? d.key}
            </option>
          ))}
        </Select>
        <span className="text-[12.5px] text-ink-3">{r.benchmarks[bench]}</span>
      </div>
      {bench === "synthetic" && (
        <p className="mb-3 flex items-start gap-2 rounded-md bg-warn-soft px-3 py-2 text-[12.5px] text-warn-ink">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          Synthetic benchmark: these numbers come from generated data and say nothing about accuracy on real sales. They cannot be activated.
        </p>
      )}
      <Panel title="Latest version of each model" subtitle="Test metrics are pooled over the held-out test windows (daily, per product and location)" bodyClassName="p-0">
        <Table>
          <thead>
            <tr>
              <Th>Model</Th>
              <Th>Algorithm</Th>
              <Th>Dataset</Th>
              <Th>Trained</Th>
              <Th align="right">Records</Th>
              <Th align="right">MAE</Th>
              <Th align="right">RMSE</Th>
              <Th align="right">WAPE</Th>
              <Th align="right">sMAPE</Th>
              <Th>Validation period</Th>
              <Th>Test period</Th>
              <Th align="right">Horizon</Th>
              <Th>Version</Th>
              <Th>Status</Th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ e, mv }) => (
              <tr key={e} className="hover:bg-paper">
                <Td>
                  <span className="font-medium whitespace-nowrap">
                    <EngineName engine={e} />
                  </span>
                  <span className="block text-[11.5px] text-ink-3">{ENGINE_NUMBER[e]}</span>
                </Td>
                {!mv && e === "baseline" && be ? (
                  <>
                    <Td className="min-w-[180px] text-ink-2">XGBoost gradient boosting (global, recursive)</Td>
                    <Td className="min-w-[140px] text-ink-2">{ds?.name}</Td>
                    <Td className="num whitespace-nowrap">{date(be.trained_at, "long")}</Td>
                    <Td align="right" className="num">
                      {num(be.records)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("mae", be.test.mae)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("rmse", be.test.rmse)}
                    </Td>
                    <Td align="right" className="num font-semibold">
                      {fmt("wape", be.test.wape)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("smape", be.test.smape)}
                    </Td>
                    <Td className="num whitespace-nowrap text-ink-2">{period(be.validation_period.start, be.validation_period.end)}</Td>
                    <Td className="num whitespace-nowrap text-ink-2">{period(be.test_period.start, be.test_period.end)}</Td>
                    <Td align="right" className="num">
                      90 d
                    </Td>
                    <Td className="mono text-[12px] whitespace-nowrap">{be.suite}</Td>
                    <Td>
                      <Badge>Re-evaluated</Badge>
                    </Td>
                  </>
                ) : !mv ? (
                  <Td colSpan={13} className="text-ink-3">
                    Not trained on this dataset yet. Candidates: {ENGINE_ALGOS[e]}.
                  </Td>
                ) : (
                  <>
                    <Td className="min-w-[180px] text-ink-2">{mv.algorithm}</Td>
                    <Td className="min-w-[140px] text-ink-2">{mv.dataset_name}</Td>
                    <Td className="num whitespace-nowrap">{date(mv.trained_at, "long")}</Td>
                    <Td align="right" className="num">
                      {num(mv.training_records)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("mae", mv.metrics.mae)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("rmse", mv.metrics.rmse)}
                    </Td>
                    <Td align="right" className="num font-semibold">
                      {fmt("wape", mv.metrics.wape)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("smape", mv.metrics.smape)}
                    </Td>
                    <Td className="num whitespace-nowrap text-ink-2">{period(mv.validation_start, mv.validation_end)}</Td>
                    <Td className="num whitespace-nowrap text-ink-2">{period(mv.test_start ?? mv.validation_start, mv.test_end ?? mv.validation_end)}</Td>
                    <Td align="right" className="num">
                      {mv.horizon_days} d
                    </Td>
                    <Td className="mono text-[12px] whitespace-nowrap">{mv.version}</Td>
                    <Td>
                      <ModelStatusBadge status={mv.status} />
                    </Td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
          The original model&apos;s registered version reports its own holdout folds; the engines report the last two 90-day windows of their suite (the same
          dates on the public dataset). On other datasets the original model is retrained inside the suite and marked <em>Re-evaluated</em>: it is a benchmark row,
          not a deployable version.{" "}
          <button type="button" onClick={onCompare} className="text-accent hover:underline">
            Compare on identical windows
          </button>
        </p>
      </Panel>

      <div className="mt-4 grid gap-4 lg:grid-cols-2 2xl:grid-cols-4">
        {(["seasonal", "trend", "product", "super"] as Engine[]).map((e) => (
          <EngineCard key={e} engine={e} title={r.engines[e]?.title ?? ENGINE_LABEL[e]} mv={r.engines[e]?.latest[key]} versions={r.engines[e]?.versions ?? 0} />
        ))}
      </div>

      {r.suites.length > 0 && (
        <Panel className="mt-4" title="Training runs (suites)" subtitle="Each run trains all four engines and re-evaluates the original model on the same windows" bodyClassName="p-0">
          <Table>
            <thead>
              <tr>
                <Th>Suite</Th>
                <Th>Benchmark</Th>
                <Th>Dataset</Th>
                <Th align="right">Original</Th>
                <Th align="right">Seasonal</Th>
                <Th align="right">Trend</Th>
                <Th align="right">Product</Th>
                <Th align="right">Super</Th>
                <Th>Lowest validation WAPE</Th>
                <Th align="right">Duration</Th>
              </tr>
            </thead>
            <tbody>
              {r.suites.map((s) => (
                <tr key={s.suite}>
                  <Td className="mono text-[12px] whitespace-nowrap">
                    {s.suite}
                    {s.suite === r.deployed_suite && (
                      <Badge tone="good" className="ml-1.5">
                        Deployed
                      </Badge>
                    )}
                  </Td>
                  <Td>
                    <BenchmarkBadge benchmark={s.benchmark} />
                  </Td>
                  <Td className="text-ink-2">{s.dataset}</Td>
                  {ALL_ENGINES.map((e) => (
                    <Td key={e} align="right" className={cx("num", e === s.production && "font-semibold")}>
                      {fmt("wape", s.test_wape[e])}
                    </Td>
                  ))}
                  <Td className="whitespace-nowrap">
                    <EngineName engine={s.production} />
                  </Td>
                  <Td align="right" className="num text-ink-2">
                    {Math.round(s.duration_seconds / 60)} min
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
            Test WAPE per model. The bold one has the lowest validation WAPE, which is not always the best on test. It replaces the production model only when the promotion policy
            below agrees.
          </p>
        </Panel>
      )}

      <DecisionsPanel />
    </>
  );
}

const OUTCOME: Record<string, { label: string; tone: "good" | "neutral" | "info" | "warn" }> = {
  promote: { label: "Promoted", tone: "good" },
  retain: { label: "Kept", tone: "neutral" },
  manual: { label: "Manual", tone: "info" },
  ineligible: { label: "Not eligible", tone: "warn" },
};
const TRIGGER: Record<string, string> = { suite: "Engine training", retrain: "Original model retrain", manual: "Manual activation" };

/** Every production-model decision, with the validation evidence and the reason recorded at the time. */
function DecisionsPanel() {
  const { data, error, reload } = useApi<DecisionsView>("/models/decisions", { limit: 20 });
  return (
    <Panel
      className="mt-4"
      title="Production decisions"
      subtitle={data ? `Policy: ${data.policy.rule}. Uses ${data.policy.uses}.` : "Promotion policy and its decisions"}
      bodyClassName="p-0"
    >
      {error ? (
        <div className="p-4">
          <ErrorState message={error} onRetry={reload} />
        </div>
      ) : !data ? (
        <div className="p-4">
          <LoadingBlock rows={3} />
        </div>
      ) : data.items.length === 0 ? (
        <p className="px-4 py-6 text-center text-[13px] text-ink-3">No decisions recorded yet. They appear after engines are trained, the original model is retrained or a version is activated.</p>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>When</Th>
              <Th>Trigger</Th>
              <Th>Outcome</Th>
              <Th>Production before</Th>
              <Th>Challenger</Th>
              <Th align="right">Validation gain</Th>
              <Th>Reason</Th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((d) => (
              <tr key={d.id}>
                <Td className="num whitespace-nowrap text-ink-2">{dateTime(d.created_at)}</Td>
                <Td className="whitespace-nowrap">{TRIGGER[d.trigger] ?? d.trigger}</Td>
                <Td>
                  <Badge tone={OUTCOME[d.outcome]?.tone ?? "neutral"}>{OUTCOME[d.outcome]?.label ?? d.outcome}</Badge>
                </Td>
                <Td className="mono text-[12px] whitespace-nowrap">{d.incumbent_version ?? "—"}</Td>
                <Td className="mono text-[12px] whitespace-nowrap">{d.challenger_version ?? (d.challenger_engine ? ENGINE_LABEL[d.challenger_engine] : "—")}</Td>
                <Td align="right" className="num whitespace-nowrap">
                  {d.improvement_wape == null ? "—" : `${d.improvement_wape >= 0 ? "" : "−"}${Math.abs(d.improvement_wape).toFixed(2)} pts`}
                  {d.margin_wape != null && d.trigger !== "manual" && <span className="block text-[11px] text-ink-3">needs {d.margin_wape.toFixed(2)}</span>}
                </Td>
                <Td className="min-w-[320px] text-[12.5px] text-ink-2">{d.reason}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

const period = (a: string | null | undefined, b: string | null | undefined) => (a && b ? `${date(a)} – ${date(b, "long")}` : "—");

function EngineCard({ engine, title, mv, versions }: { engine: Engine; title: string; mv?: ModelVersion; versions: number }) {
  const d = mv?.details;
  const cands = d?.comparison ? Object.entries(d.comparison).sort((a, b) => a[1].overall.wape - b[1].overall.wape) : [];
  return (
    <Panel
      title={
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-sm" style={{ background: ENGINE_COLOR[engine] }} aria-hidden />
          {title}
        </span>
      }
      subtitle={d?.summary ?? `Candidates: ${ENGINE_ALGOS[engine]}`}
    >
      {!mv ? (
        <p className="text-[13px] text-ink-3">Not trained on this benchmark yet.</p>
      ) : (
        <>
          <Table>
            <thead>
              <tr>
                <Th>Candidate</Th>
                <Th align="right">Validation WAPE</Th>
              </tr>
            </thead>
            <tbody>
              {cands.map(([k, c]) => (
                <tr key={k} className={cx(k === mv.candidate && "bg-accent-soft/50")}>
                  <Td>
                    {CANDIDATE_LABEL[k] ?? c.algorithm}
                    {k === mv.candidate && (
                      <Badge tone="accent" className="ml-1.5">
                        Selected
                      </Badge>
                    )}
                  </Td>
                  <Td align="right" className="num">
                    {fmt("wape", c.overall.wape)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          {d?.features && d.features.length > 0 && (
            <p className="mt-3 text-[12px] text-ink-3">
              <span className="font-medium text-ink-2">Inputs:</span> {d.features.slice(0, 14).join(", ")}
              {d.features.length > 14 ? ` and ${d.features.length - 14} more` : ""}
            </p>
          )}
          <p className="mt-2 text-[12px] text-ink-3">
            {versions} version{versions === 1 ? "" : "s"} registered. Candidates are compared on the validation windows only.
          </p>
        </>
      )}
    </Panel>
  );
}

/* ---------------- Comparison tab ---------------- */
function CompareTab({ suites, deployed }: { suites: RegistryView["suites"]; deployed: string | null }) {
  const [suite, setSuite] = useState<string>("");
  const pick = suite || deployed || suites[0]?.suite || "";
  const { data: c, error, loading, reload } = useApi<SuiteCompare>("/models/compare", { suite: pick || undefined });
  if (error) return error.includes("no four-engine suite") ? <EmptyState title="No four-engine suite trained yet" message="Use Train engines to run the first one." /> : <ErrorState message={error} onRetry={reload} />;
  if (!c) return <LoadingBlock rows={8} />;
  const rows = [...c.rows].sort((a, b) => a.rank - b.rank);
  const buckets = Object.keys(rows[0]?.by_horizon ?? {});
  const hChart = buckets.map((b) => ({ bucket: b, ...Object.fromEntries(rows.map((r) => [r.model, r.by_horizon[b]?.wape])) }));
  const windows = Object.keys(rows[0]?.windows ?? {});
  return (
    <div className={cx(loading && "opacity-60")}>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Select aria-label="Suite" value={pick} onChange={(e) => setSuite(e.target.value)} className="w-auto min-w-[260px]">
          {suites.map((s) => (
            <option key={s.suite} value={s.suite}>
              {s.suite} · {BENCHMARK_LABEL[s.benchmark]} · {s.dataset}
            </option>
          ))}
        </Select>
        <BenchmarkBadge benchmark={c.benchmark} />
      </div>

      <div role="status" className={cx("mb-4 flex items-start gap-3 rounded-lg border px-4 py-3 text-[13px]", c.verdict.super_is_better ? "border-good/30 bg-good-soft" : "border-warn/30 bg-warn-soft")}>
        {c.verdict.super_is_better ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-good" aria-hidden /> : <InfoIcon className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden />}
        <div>
          <p className="font-medium">{c.verdict.statement}</p>
          <p className="mt-0.5 text-ink-2">{c.production_rule}</p>
        </div>
      </div>

      <Panel
        title="Every model on identical windows"
        subtitle={`${num(c.training.series)} series. Validation ${period(c.validation_period.start, c.validation_period.end)}; test ${period(c.test_period.start, c.test_period.end)}`}
        bodyClassName="p-0"
      >
        <Table>
          <thead>
            <tr>
              <Th align="right">Rank</Th>
              <Th>Model</Th>
              <Th align="right">Val. WAPE</Th>
              {METRIC_HELP.map((k) => (
                <Th key={k.key} align="right">
                  Test {k.label}
                </Th>
              ))}
              {windows.map((w) => (
                <Th key={w} align="right">
                  WAPE {date(w.split("..")[0] ?? w, "month")}
                </Th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.model} className={cx(r.model === c.deployed?.engine && "bg-good-soft/40")}>
                <Td align="right" className="num text-ink-3">
                  {r.rank}
                </Td>
                <Td>
                  <span className="flex flex-wrap items-center gap-1.5 font-medium">
                    <EngineName engine={r.model} />
                    {r.model === c.production && <Badge tone="info">Lowest validation</Badge>}
                    {r.model === c.deployed?.engine && <Badge tone="good">Production</Badge>}
                  </span>
                  <span className="block text-[11.5px] text-ink-3">
                    {r.algorithm}
                    {r.version ? ` · ${r.version}` : ""}
                  </span>
                </Td>
                <Td align="right" className="num font-semibold">
                  {fmt("wape", r.validation.wape)}
                </Td>
                {METRIC_HELP.map((k) => (
                  <Td key={k.key} align="right" className={cx("num", k.key === "wape" && "font-semibold")}>
                    {fmt(k.key, r.test[k.key])}
                  </Td>
                ))}
                {windows.map((w) => (
                  <Td key={w} align="right" className="num text-ink-2">
                    {fmt("wape", r.windows[w]?.wape)}
                  </Td>
                ))}
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
          {METRIC_HELP.map((k) => `${k.label}: ${k.help}`).join(" ")} {c.baseline_note}
        </p>
      </Panel>

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Panel title="Test WAPE by days ahead" subtitle="How fast each model's accuracy decays with the horizon">
          <Legend items={rows.map((r) => ({ label: ENGINE_LABEL[r.model], color: ENGINE_COLOR[r.model], kind: r.model === "super" ? ("line" as const) : ("dash" as const) }))} />
          <div className="mt-2 h-[240px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={hChart} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="bucket" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} tickFormatter={(v: string) => v.replace("d", "").replace("_", "–") + " d"} />
                <YAxis tick={AXIS_TICK} width={40} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} domain={["auto", "auto"]} />
                <Tooltip
                  cursor={{ stroke: "#9a9da5", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const p = payload[0].payload as Record<string, number | string>;
                    return (
                      <TooltipBox
                        title={`${String(p.bucket).replace("d", "").replace("_", "–")} days ahead`}
                        rows={rows.map((r) => ({ name: ENGINE_LABEL[r.model], value: fmt("wape", p[r.model] as number), color: ENGINE_COLOR[r.model], dashed: r.model !== "super" }))}
                      />
                    );
                  }}
                />
                {rows.map((r) => (
                  <Line
                    key={r.model}
                    dataKey={r.model}
                    stroke={ENGINE_COLOR[r.model]}
                    strokeWidth={r.model === "super" ? 2.25 : 1.5}
                    strokeDasharray={r.model === "super" ? undefined : "5 3"}
                    dot={{ r: 3 }}
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Evaluation protocol" subtitle="Chronological origins; nothing after an origin is visible to models evaluated there">
          <Table>
            <thead>
              <tr>
                <Th>Role</Th>
                <Th>Trained to</Th>
                <Th>Forecast window</Th>
              </tr>
            </thead>
            <tbody>
              {c.origins.map((o) => (
                <tr key={o.origin}>
                  <Td>
                    <Badge tone={o.role === "test" ? "accent" : o.role === "validation" ? "info" : "neutral"}>{o.role === "meta" ? "Meta-training" : o.role[0].toUpperCase() + o.role.slice(1)}</Badge>
                  </Td>
                  <Td className="num">{date(o.train_end, "long")}</Td>
                  <Td className="num">{period(o.test_start, o.test_end)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <p className="mt-3 text-[12px] text-ink-3">
            Meta-training windows give the Super Model out-of-fold forecasts to learn from. Validation windows choose each engine&apos;s algorithm, the meta-learner and the
            production model. Test windows are only reported. Trained on {num(c.training.records)} rows, {date(c.training.train_start, "long")} –{" "}
            {date(c.training.train_end, "long")}.
          </p>
        </Panel>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2 2xl:grid-cols-4">
        {(["seasonal", "trend", "product", "super"] as const).map((e) => {
          const info = c.candidates[e];
          if (!info) return null;
          return (
            <Panel key={e} title={<EngineName engine={e} numbered />} subtitle="Candidates on validation windows" bodyClassName="p-0">
              <Table>
                <thead>
                  <tr>
                    <Th>Candidate</Th>
                    <Th align="right">WAPE</Th>
                    <Th align="right">MAE</Th>
                  </tr>
                </thead>
                <tbody>
                  {[...info.candidates]
                    .sort((a, b) => a.validation.wape - b.validation.wape)
                    .map((k) => (
                      <tr key={k.key} className={cx(k.key === info.selected && "bg-accent-soft/50")}>
                        <Td>
                          <span title={k.description}>{CANDIDATE_LABEL[k.key] ?? k.algorithm}</span>
                          {k.key === info.selected && (
                            <Badge tone="accent" className="ml-1.5">
                              Selected
                            </Badge>
                          )}
                          {k.fit_seconds != null && <span className="block text-[11.5px] text-ink-3">fit {k.fit_seconds.toFixed(0)} s</span>}
                        </Td>
                        <Td align="right" className="num font-semibold">
                          {fmt("wape", k.validation.wape)}
                        </Td>
                        <Td align="right" className="num">
                          {fmt("mae", k.validation.mae)}
                        </Td>
                      </tr>
                    ))}
                </tbody>
              </Table>
            </Panel>
          );
        })}
      </div>
    </div>
  );
}

/* ---------------- Original model tab ---------------- */
function OriginalTab({ list, prodId }: { list?: ModelVersion[]; prodId?: number }) {
  const baselines = (list ?? []).filter((x) => x.engine === "baseline" && x.deployable && x.status !== "failed" && x.status !== "training");
  const pick = baselines.find((x) => x.id === prodId) ?? baselines.find((x) => x.status === "active") ?? baselines[0];
  const { data: a, error, reload } = useApi<ModelVersion>(pick ? `/models/${pick.id}` : null);
  if (!list) return <LoadingBlock rows={8} />;
  if (!pick) return <EmptyState title="No original model trained" message="Use Retrain original model to train one." />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!a || a.id !== pick.id || !a.details) return <LoadingBlock rows={10} />;
  return <OriginalModel a={a} d={a.details} />;
}

function OriginalModel({ a, d }: { a: ModelVersion; d: NonNullable<ModelVersion["details"]> }) {
  return (
    <>
          <Panel
            title={
              <span className="flex flex-wrap items-center gap-2 text-[15px]">
                <span className="mono">{a.version}</span>
                <ModelStatusBadge status={a.status} />
              </span>
            }
            subtitle={`${a.algorithm} · selected from ${Object.keys(d.comparison).length} candidates by lowest pooled WAPE`}
          >
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-5 [&>*]:bg-surface">
              {METRIC_HELP.map((x) => (
                <div key={x.key} className="px-3 py-2.5" title={x.help}>
                  <p className="text-[12px] text-ink-3">{x.label}</p>
                  <p className="num mt-0.5 text-[18px] font-semibold">{fmt(x.key, a.metrics[x.key])}</p>
                  <p className="text-[11.5px] leading-snug text-ink-3">{x.help}</p>
                </div>
              ))}
            </div>
            <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] md:grid-cols-4">
              <Info label="Trained" value={dateTime(a.trained_at)} />
              <Info label="Training data" value={`${date(a.train_start, "long")} – ${date(a.train_end, "long")}`} />
              <Info label="Records" value={`${num(a.training_records)} rows · ${num(d.training.series)} series`} />
              <Info label="Training time" value={a.duration_seconds ? `${a.duration_seconds.toFixed(0)} s` : "—"} />
              <Info label="Validation" value={`${date(a.validation_start, "long")} – ${date(a.validation_end, "long")}`} />
              <Info label="Forecast horizon" value={`${d.horizon_days ?? 90} days, recursive`} />
              <Info label="Trigger" value={a.trigger === "api" ? "Retrained in the app" : a.trigger === "cli" ? "Training script" : a.trigger} />
              <Info label="Trees" value={a.params?.n_estimators !== undefined ? String(a.params.n_estimators) : "—"} />
            </dl>
            <p className="mt-3 text-[12.5px] text-ink-3">
              {d.validation.scheme} {d.leakage_guard}
            </p>
          </Panel>

          <div className="mt-4 grid gap-4 xl:grid-cols-5">
            <Panel className="xl:col-span-3" title="Candidate comparison" subtitle="Same backtest folds for every candidate; lower is better" bodyClassName="p-0">
              <Table>
                <thead>
                  <tr>
                    <Th>Model</Th>
                    <Th align="right">WAPE</Th>
                    {d.validation.folds.map((f) => (
                      <Th key={f.fold} align="right">
                        Fold {f.fold}
                      </Th>
                    ))}
                    <Th align="right">sMAPE</Th>
                    <Th align="right">MAE</Th>
                    <Th align="right">RMSE</Th>
                    <Th align="right">Bias</Th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(d.comparison)
                    .sort((x, y) => x[1].overall.wape - y[1].overall.wape)
                    .map(([k, c]) => {
                      const sel = k === d.selected_candidate;
                      return (
                        <tr key={k} className={cx(sel && "bg-accent-soft/60")}>
                          <Td>
                            <span className="font-medium">{CANDIDATE_LABEL[k] ?? k}</span>
                            {sel && (
                              <Badge tone="accent" className="ml-1.5">
                                Selected
                              </Badge>
                            )}
                            <span className="block text-[11.5px] text-ink-3">{c.algorithm}</span>
                          </Td>
                          <Td align="right" className="num font-semibold">
                            {fmt("wape", c.overall.wape)}
                          </Td>
                          {c.folds.map((f, i) => (
                            <Td key={i} align="right" className="num text-ink-2">
                              {fmt("wape", f.wape)}
                            </Td>
                          ))}
                          <Td align="right" className="num">
                            {fmt("smape", c.overall.smape)}
                          </Td>
                          <Td align="right" className="num">
                            {fmt("mae", c.overall.mae)}
                          </Td>
                          <Td align="right" className="num">
                            {fmt("rmse", c.overall.rmse)}
                          </Td>
                          <Td align="right" className="num">
                            {fmt("bias", c.overall.bias)}
                          </Td>
                        </tr>
                      );
                    })}
                </tbody>
              </Table>
              <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
                Folds:{" "}
                {d.validation.folds.map((f) => `${f.fold}) trained to ${date(f.train_end, "long")}, tested ${date(f.test_start)} – ${date(f.test_end, "long")}`).join("; ")}.
              </p>
            </Panel>

            <Panel className="xl:col-span-2" title="Prediction interval calibration" subtitle="Share of actual days that fell inside the band">
              <Table>
                <thead>
                  <tr>
                    <Th>Band</Th>
                    <Th align="right">Target</Th>
                    <Th align="right">On calibration data</Th>
                    <Th align="right">Out of sample</Th>
                  </tr>
                </thead>
                <tbody>
                  {[80, 95].map((b) => {
                    const ins = d.interval_coverage[`coverage${b}` as "coverage80"];
                    const oos = d.interval_coverage[`oos_coverage${b}` as "oos_coverage80"];
                    const short = oos !== undefined && oos < b - 2;
                    return (
                      <tr key={b}>
                        <Td className="font-medium">{b}%</Td>
                        <Td align="right" className="num">
                          {b}%
                        </Td>
                        <Td align="right" className="num">
                          {ins.toFixed(1)}%
                        </Td>
                        <Td align="right" className={cx("num", short && "text-warn-ink")}>
                          {oos === undefined ? "—" : `${oos.toFixed(1)}%`}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
              <p className="mt-3 flex gap-2 text-[12.5px] text-ink-2">
                <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" aria-hidden />
                Bands come from the model&apos;s relative errors in the backtest, by horizon. Out of sample is measured on a fold the band was not fitted on, so
                it is the honest figure: real bands are slightly narrower than their label.
              </p>
            </Panel>
          </div>

          <div className="mt-4 grid gap-4 xl:grid-cols-2">
            <Panel title="Accuracy by forecast horizon" subtitle="WAPE of the selected model, by days ahead">
              <HorizonChart data={d.metrics_by_horizon} />
            </Panel>
            <Panel title="What drives the forecast" subtitle="Top features by gain importance">
              <FeatureChart importance={d.feature_importance} descriptions={d.feature_descriptions ?? {}} />
            </Panel>
          </div>

          {d.dataset_profile && (
            <Panel className="mt-4" title="Training dataset" subtitle={a.dataset_name ?? undefined}>
              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] md:grid-cols-4">
                <Info label="Rows" value={num(d.dataset_profile.records)} />
                <Info label="Period" value={`${date(d.dataset_profile.date_start, "long")} – ${date(d.dataset_profile.date_end, "long")}`} />
                <Info label="Stores × items" value={`${d.dataset_profile.stores} × ${d.dataset_profile.items}`} />
                <Info label="Units sold" value={num(d.dataset_profile.total_units)} />
                {Object.entries(d.dataset_profile.cleaning)
                  .filter(([k]) => ["missing_values_dropped", "duplicate_rows_merged", "negative_sales_clipped", "missing_dates_filled", "zero_sales_rows", "outliers_flagged"].includes(k))
                  .map(([k, v]) => (
                    <Info key={k} label={k.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase())} value={num(Number(v))} />
                  ))}
              </dl>
              <p className="mt-3 text-[12.5px] text-ink-3">
                Source: {a.dataset_source}
                {d.dataset.retrieved_from ? `. Retrieved from: ${d.dataset.retrieved_from}` : ""}. Outlier rule:{" "}
                {String(d.dataset_profile.cleaning.outlier_rule ?? "")}.
              </p>
            </Panel>
          )}
    </>
  );
}

/* ---------------- Versions tab ---------------- */
function VersionsTab({
  list,
  busy,
  onActivate,
}: {
  list: ReturnType<typeof useApi<{ items: ModelVersion[]; training: boolean }>>;
  busy: boolean;
  onActivate: (mv: ModelVersion) => void;
}) {
  const [engine, setEngine] = useState<Engine | "">("");
  const [bench, setBench] = useState<Benchmark | "">("");
  const [viewing, setViewing] = useState<number | null>(null);
  if (list.error) return <ErrorState message={list.error} onRetry={list.reload} />;
  if (!list.data) return <LoadingBlock rows={6} />;
  const items = list.data.items.filter((x) => (!engine || x.engine === engine) && (!bench || x.benchmark === bench));
  return (
    <>
      <div className="mb-3 flex flex-wrap gap-2">
        <Select aria-label="Engine" value={engine} onChange={(e) => setEngine(e.target.value as Engine | "")} className="w-48">
          <option value="">All models</option>
          {ALL_ENGINES.map((e) => (
            <option key={e} value={e}>
              {ENGINE_LABEL[e]}
            </option>
          ))}
        </Select>
        <Select aria-label="Benchmark" value={bench} onChange={(e) => setBench(e.target.value as Benchmark | "")} className="w-48">
          <option value="">All benchmarks</option>
          {(["public", "business", "synthetic"] as Benchmark[]).map((b) => (
            <option key={b} value={b}>
              {BENCHMARK_LABEL[b]}
            </option>
          ))}
        </Select>
      </div>
      <Panel bodyClassName="p-0">
        {items.length === 0 ? (
          <EmptyState title="No versions match" />
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Version</Th>
                <Th>Model</Th>
                <Th>Benchmark</Th>
                <Th>Created</Th>
                <Th>Trained to</Th>
                <Th align="right">Test WAPE</Th>
                <Th align="right">Test MAE</Th>
                <Th>Status</Th>
                <Th align="right">
                  <span className="sr-only">Actions</span>
                </Th>
              </tr>
            </thead>
            <tbody>
              {items.map((mv) => (
                <tr key={mv.id} className="hover:bg-paper">
                  <Td>
                    <button type="button" className="mono font-medium hover:underline" onClick={() => setViewing(mv.id)}>
                      {mv.version}
                    </button>
                    <span className="block text-[11.5px] text-ink-3">{mv.algorithm}</span>
                  </Td>
                  <Td className="whitespace-nowrap">
                    <EngineName engine={mv.engine} />
                  </Td>
                  <Td>
                    <BenchmarkBadge benchmark={mv.benchmark} />
                  </Td>
                  <Td className="num whitespace-nowrap">{dateTime(mv.created_at)}</Td>
                  <Td className="num whitespace-nowrap text-ink-2">{mv.train_end ? date(mv.train_end, "long") : "—"}</Td>
                  <Td align="right" className="num">
                    {fmt("wape", mv.metrics.wape)}
                  </Td>
                  <Td align="right" className="num">
                    {fmt("mae", mv.metrics.mae)}
                  </Td>
                  <Td>
                    <ModelStatusBadge status={mv.status} />
                    {mv.error && (
                      <span className="block max-w-[260px] truncate text-[11.5px] text-crit-ink" title={mv.error}>
                        {mv.error}
                      </span>
                    )}
                  </Td>
                  <Td align="right">
                    {mv.status === "archived" && mv.deployable && (
                      <Button size="sm" busy={busy} onClick={() => onActivate(mv)}>
                        Activate
                      </Button>
                    )}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">
          Activating a version makes it the production model and regenerates the forecasts. Versions trained on synthetic data cannot be activated.
        </p>
      </Panel>
      <VersionModal id={viewing} onClose={() => setViewing(null)} />
    </>
  );
}

export function ModelStatusBadge({ status }: { status: ModelVersion["status"] }) {
  const tone = { active: "good", archived: "neutral", training: "accent", failed: "crit" } as const;
  return <Badge tone={tone[status]}>{status[0].toUpperCase() + status.slice(1)}</Badge>;
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-[12px] text-ink-3">{label}</dt>
      <dd className="num mt-0.5">{value}</dd>
    </div>
  );
}

function HorizonChart({ data }: { data: Record<string, Metrics> }) {
  const rows = Object.entries(data).map(([k, v]) => ({ label: k.replace("d", "").concat(" d"), ...v }));
  return (
    <>
      <div className="h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="label" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: "#d3d0c8" }} />
            <YAxis tick={AXIS_TICK} width={36} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
            <Tooltip
              cursor={{ fill: "rgb(0 0 0 / 0.04)" }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const p = payload[0].payload as (typeof rows)[number];
                return (
                  <TooltipBox
                    title={`${p.label} ahead`}
                    rows={[
                      { name: "WAPE", value: `${p.wape.toFixed(2)}%`, color: SERIES[0] },
                      { name: "MAE", value: p.mae.toFixed(2) },
                      { name: "Bias", value: `${p.bias > 0 ? "+" : ""}${p.bias.toFixed(2)}%` },
                    ]}
                  />
                );
              }}
            />
            <Bar dataKey="wape" fill={SERIES[0]} radius={[2, 2, 0, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      {rows.length > 1 && (
        <p className="mt-2 text-[12px] text-ink-3">
          WAPE goes from {rows[0].wape.toFixed(2)}% in the first week to {rows[rows.length - 1].wape.toFixed(2)}% at {rows[rows.length - 1].label} ahead. Forecasts
          are recursive: later days are predicted from earlier predictions.
        </p>
      )}
    </>
  );
}

function FeatureChart({ importance, descriptions }: { importance: Record<string, number>; descriptions: Record<string, string> }) {
  const rows = Object.entries(importance)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 12);
  const max = rows[0]?.[1] ?? 1;
  return (
    <ul className="space-y-2">
      {rows.map(([k, v]) => (
        <li key={k} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_3rem] items-center gap-3 text-[12.5px]">
          <span className="truncate" title={descriptions[k] ?? k}>
            <span className="mono">{k}</span>
            {descriptions[k] && <span className="block truncate text-[11.5px] text-ink-3">{descriptions[k]}</span>}
          </span>
          <span className="h-2 rounded-sm bg-sunken">
            <span className="block h-2 rounded-sm" style={{ width: `${(100 * v) / max}%`, background: SERIES[0] }} />
          </span>
          <span className="num text-right text-ink-2">{(100 * v).toFixed(1)}%</span>
        </li>
      ))}
    </ul>
  );
}

function VersionModal({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data, error } = useApi<ModelVersion>(id ? `/models/${id}` : null);
  const mv = data && data.id === id ? data : undefined;
  return (
    <Modal open={id !== null} onClose={onClose} title={mv ? mv.version : "Model version"} description={mv?.algorithm ?? undefined} width="max-w-2xl">
      {error ? (
        <ErrorState message={error} />
      ) : !mv ? (
        <LoadingBlock rows={6} />
      ) : (
        <div className="space-y-4 text-[13px]">
          <div className="flex items-center gap-2">
            <ModelStatusBadge status={mv.status} />
            <span className="text-ink-3">created {dateTime(mv.created_at)}</span>
          </div>
          {mv.error && <p className="rounded-md bg-crit-soft px-3 py-2 text-crit-ink">{mv.error}</p>}
          {mv.details?.comparison && (
            <Table>
              <thead>
                <tr>
                  <Th>Candidate</Th>
                  <Th align="right">WAPE</Th>
                  <Th align="right">MAE</Th>
                  <Th align="right">RMSE</Th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(mv.details.comparison).map(([k, c]) => (
                  <tr key={k}>
                    <Td>
                      {CANDIDATE_LABEL[k] ?? k}
                      {k === mv.details?.selected_candidate && (
                        <Badge tone="accent" className="ml-1.5">
                          Selected
                        </Badge>
                      )}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("wape", c.overall.wape)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("mae", c.overall.mae)}
                    </Td>
                    <Td align="right" className="num">
                      {fmt("rmse", c.overall.rmse)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
          {mv.params && (
            <div>
              <p className="mb-1 text-[12px] font-medium text-ink-2">Hyperparameters</p>
              <dl className="grid grid-cols-2 gap-x-6 gap-y-1 sm:grid-cols-3">
                {Object.entries(mv.params).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2 border-b border-line/60 py-1">
                    <dt className="mono text-[12px] text-ink-3">{k}</dt>
                    <dd className="num text-[12.5px]">{String(v)}</dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
          {mv.details?.environment && (
            <p className="text-[12px] text-ink-3">
              Environment: {Object.entries(mv.details.environment).map(([k, v]) => `${k} ${v}`).join(" · ")}
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}
