"use client";

import { Database, FlaskConical, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { BenchmarkBadge } from "@/components/engines";
import { usePageTitle } from "@/components/page-title";
import { JobBanner, TrainSuiteModal, useTrainingJobs } from "@/components/training";
import { Badge, Button, cx, ErrorState, Field, InlineError, Input, LoadingBlock, Modal, PageHeader, Panel, Segmented, Table, Td, Th, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { date, dateTime, num } from "@/lib/format";
import { useApi, useMutation } from "@/lib/hooks";
import type { DatasetRow } from "@/lib/types";

type Kind = "synthetic_retail" | "synthetic_urban";
const DEFAULTS: Record<Kind, { seed: number; locations: number; items: number; locLabel: string; itemLabel: string; loc: [number, number]; item: [number, number] }> = {
  synthetic_retail: { seed: 42, locations: 8, items: 30, locLabel: "Stores", itemLabel: "Products", loc: [2, 20], item: [5, 80] },
  synthetic_urban: { seed: 7, locations: 5, items: 24, locLabel: "Warehouses", itemLabel: "Materials", loc: [2, 8], item: [6, 24] },
};

const S = (v: unknown) => (v === null || v === undefined ? "—" : typeof v === "number" ? num(v, Number.isInteger(v) ? 0 : 3) : String(v));

export default function DatasetsView() {
  usePageTitle("Datasets");
  const toast = useToast();
  const list = useApi<{ items: DatasetRow[]; note: string }>("/datasets");
  const [selected, setSelected] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [train, setTrain] = useState<string | null>(null);
  const [del, setDel] = useState<DatasetRow | null>(null);
  const m = useMutation();
  const jobs = useTrainingJobs(() => list.reload());
  const items = list.data?.items ?? [];
  const sel = selected ?? items[0]?.key ?? null;

  const remove = async () => {
    if (!del) return;
    const ok = await m.run(() => api(`/datasets/${del.key}`, { method: "DELETE" }));
    if (ok !== undefined) {
      toast(`Deleted ${del.name}`);
      if (selected === del.key) setSelected(null);
      setDel(null);
      list.reload();
    }
  };

  return (
    <>
      <PageHeader
        title="Datasets"
        description="The data the forecasting engines are trained and evaluated on. Real and synthetic data are kept apart, and only models trained on real data can serve forecasts."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setGenerating(true)}>
            Generate synthetic dataset
          </Button>
        }
      />
      {jobs.running && <JobBanner job={jobs.running} />}

      {list.error ? (
        <ErrorState message={list.error} onRetry={list.reload} />
      ) : !list.data ? (
        <LoadingBlock rows={6} />
      ) : (
        <>
          <Panel bodyClassName="p-0">
            <Table>
              <thead>
                <tr>
                  <Th>Dataset</Th>
                  <Th>Type</Th>
                  <Th align="right">Rows</Th>
                  <Th>Period</Th>
                  <Th align="right">Locations × items</Th>
                  <Th align="right">Seed</Th>
                  <Th align="right">Models</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {items.map((d) => {
                  const sm = d.summary as Record<string, number | string | undefined>;
                  return (
                    <tr key={d.key} className={cx("hover:bg-paper", d.key === sel && "bg-accent-soft/50")}>
                      <Td>
                        <button type="button" onClick={() => setSelected(d.key)} className="text-left font-medium hover:text-accent hover:underline" aria-pressed={d.key === sel}>
                          {d.name}
                        </button>
                        <span className="mono block text-[11.5px] text-ink-3">{d.key}</span>
                      </Td>
                      <Td>
                        <span className="flex flex-wrap items-center gap-1.5">
                          <BenchmarkBadge benchmark={d.benchmark} />
                          {d.synthetic && <span className="text-[12px] text-ink-3">{d.kind_label}</span>}
                        </span>
                      </Td>
                      <Td align="right" className="num">
                        {num(Number(sm.rows ?? sm.records ?? 0))}
                      </Td>
                      <Td className="num whitespace-nowrap text-ink-2">
                        {sm.date_start ? `${date(String(sm.date_start), "long")} – ${date(String(sm.date_end), "long")}` : "—"}
                      </Td>
                      <Td align="right" className="num">
                        {sm.stores ?? "—"} × {sm.items ?? "—"}
                      </Td>
                      <Td align="right" className="num text-ink-2">
                        {d.seed ?? "—"}
                      </Td>
                      <Td align="right" className="num">
                        {d.models}
                      </Td>
                      <Td align="right">
                        <span className="inline-flex gap-1">
                          <Button size="sm" disabled={jobs.training} onClick={() => setTrain(d.key)}>
                            Train engines
                          </Button>
                          {d.synthetic && (
                            <Button size="sm" variant="ghost" aria-label={`Delete ${d.name}`} disabled={d.models > 0} title={d.models > 0 ? "Models were trained on this dataset" : undefined} onClick={() => setDel(d)}>
                              <Trash2 className="size-3.5" aria-hidden />
                            </Button>
                          )}
                        </span>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
            <p className="border-t border-line px-4 py-2.5 text-[12px] text-ink-3">{list.data.note}</p>
          </Panel>
          {sel && <DatasetDetail key={sel} dkey={sel} />}
        </>
      )}

      <GenerateModal
        open={generating}
        onClose={() => setGenerating(false)}
        onCreated={(d) => {
          setSelected(d.key);
          list.reload();
        }}
      />
      <TrainSuiteModal open={train !== null} dataset={train ?? undefined} onClose={() => setTrain(null)} onStarted={() => jobs.reload()} />
      <Modal
        open={del !== null}
        onClose={() => setDel(null)}
        title={`Delete ${del?.name ?? "dataset"}?`}
        footer={
          <>
            <Button onClick={() => setDel(null)}>Cancel</Button>
            <Button variant="danger" busy={m.busy} onClick={remove}>
              Delete
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-2">The generated files are removed from disk. It can be regenerated exactly from its seed and configuration.</p>
        <InlineError message={m.error} />
      </Modal>
    </>
  );
}

function DatasetDetail({ dkey }: { dkey: string }) {
  const { data, error, reload } = useApi<DatasetRow>(`/datasets/${dkey}`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <LoadingBlock rows={6} className="mt-4" />;
  const p = (data.provenance ?? {}) as Record<string, unknown>;
  const summary = Object.entries(data.summary).filter(([, v]) => typeof v !== "object" || v === null);
  const nested = Object.entries(data.summary).filter(([, v]) => typeof v === "object" && v !== null) as [string, Record<string, unknown>][];
  const files = (p.files ?? {}) as Record<string, { rows?: number; sha256?: string; bytes?: number }>;
  const process = typeof p.process === "string" ? p.process : null;
  const schema = (p.schema ?? {}) as Record<string, string>;
  return (
    <div className="mt-4 grid gap-4 xl:grid-cols-2">
      <Panel
        title={
          <span className="flex items-center gap-2">
            {data.synthetic ? <FlaskConical className="size-4 text-warn" aria-hidden /> : <Database className="size-4 text-accent" aria-hidden />}
            {data.name}
          </span>
        }
        subtitle={data.label ?? (data.synthetic ? "SYNTHETIC" : data.kind_label)}
      >
        {typeof p.description === "string" && <p className="mb-3 text-[13px] text-ink-2">{p.description}</p>}
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2.5 text-[13px] sm:grid-cols-3">
          {summary.map(([k, v]) => (
            <KV key={k} k={k} v={k === "zero_share" || k === "known_event_share" ? `${(100 * Number(v)).toFixed(1)}%` : S(v)} />
          ))}
        </dl>
        {nested.map(([k, v]) => (
          <div key={k} className="mt-3">
            <p className="mb-1 text-[12px] font-medium text-ink-2">{label(k)}</p>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 text-[12.5px] sm:grid-cols-3">
              {Object.entries(v)
                .filter(([, x]) => typeof x !== "object")
                .map(([kk, x]) => (
                  <KV key={kk} k={kk} v={S(x)} />
                ))}
            </dl>
          </div>
        ))}
        <p className="mt-3 text-[12px] text-ink-3">
          Registered {dateTime(data.created_at)}
          {data.path ? (
            <>
              {" "}
              · <span className="mono break-all">{data.path}</span>
            </>
          ) : null}
        </p>
      </Panel>

      <div className="space-y-4">
        {data.config && (
          <Panel title="Generator configuration" subtitle="Everything needed to regenerate this dataset exactly">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 text-[12.5px] sm:grid-cols-3">
              {Object.entries(data.config).map(([k, v]) => (
                <KV key={k} k={k} v={typeof v === "object" ? JSON.stringify(v) : S(v)} mono />
              ))}
            </dl>
          </Panel>
        )}
        {process && (
          <Panel title="How the data is simulated">
            <pre className="mono overflow-x-auto text-[11.5px] leading-relaxed whitespace-pre text-ink-2">{process}</pre>
            {typeof p.known_event_meaning === "string" && <p className="mt-2 text-[12px] text-ink-3">Known event column: {p.known_event_meaning}</p>}
          </Panel>
        )}
        {Object.keys(files).length > 0 && (
          <Panel title="Files" bodyClassName="p-0">
            <Table>
              <thead>
                <tr>
                  <Th>File</Th>
                  <Th align="right">Rows</Th>
                  <Th>SHA-256</Th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(files).map(([f, x]) => (
                  <tr key={f}>
                    <Td className="mono">{f}</Td>
                    <Td align="right" className="num">
                      {num(x.rows)}
                    </Td>
                    <Td className="mono text-[11.5px] text-ink-3" >
                      <span title={x.sha256}>{x.sha256?.slice(0, 16)}…</span>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Panel>
        )}
        {Object.keys(schema).length > 0 && (
          <Panel title="Columns" bodyClassName="p-0">
            <Table>
              <tbody>
                {Object.entries(schema).map(([c, d]) => (
                  <tr key={c}>
                    <Td className="mono whitespace-nowrap">{c}</Td>
                    <Td className="text-ink-2">{d}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Panel>
        )}
      </div>
    </div>
  );
}

const label = (k: string) => k.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

function KV({ k, v, mono }: { k: string; v: string; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-[12px] text-ink-3">{label(k)}</dt>
      <dd className={cx("num mt-0.5 truncate", mono && "mono text-[12px]")} title={v}>
        {v}
      </dd>
    </div>
  );
}

function GenerateModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (d: DatasetRow) => void }) {
  const toast = useToast();
  const m = useMutation();
  const [kind, setKind] = useState<Kind>("synthetic_retail");
  const [form, setForm] = useState({ seed: "", years: "3", start_date: "2022-01-01", locations: "", items: "" });
  const d = DEFAULTS[kind];
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const intOr = (v: string, dflt: number) => (v.trim() === "" ? dflt : Number(v));

  const submit = async () => {
    const body = {
      kind,
      seed: intOr(form.seed, d.seed),
      years: intOr(form.years, 3),
      start_date: form.start_date,
      locations: intOr(form.locations, d.locations),
      items: intOr(form.items, d.items),
    };
    const r = await m.run(() => api<DatasetRow>("/datasets/generate", { method: "POST", body }));
    if (r) {
      toast(`Generated ${r.name}`);
      onCreated(r);
      onClose();
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Generate a synthetic dataset"
      description="Seeded and reproducible: the same seed and settings always give the same data. Every file is labelled synthetic."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={m.busy} onClick={submit}>
            Generate
          </Button>
        </>
      }
    >
      <div className="space-y-4 text-[13px]">
        <Segmented
          label="Dataset type"
          value={kind}
          onChange={setKind}
          options={[
            { value: "synthetic_retail", label: "Retail" },
            { value: "synthetic_urban", label: "Urban inventory" },
          ]}
        />
        <p className="text-ink-2">
          {kind === "synthetic_retail"
            ? "Stores and products with weekly and yearly seasonality, holidays, promotions, product launches, growth and decline, demand shocks and supplier lead times."
            : "Municipal departments drawing materials from warehouses: maintenance cycles, project consumption, seasonal demand, emergencies and procurement delays that cause stockouts."}
        </p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Seed" hint={`Default ${d.seed}`}>
            {(id) => <Input id={id} type="number" min={0} value={form.seed} placeholder={String(d.seed)} onChange={set("seed")} />}
          </Field>
          <Field label="Years of daily data" hint="2 to 5">
            {(id) => <Input id={id} type="number" min={2} max={5} value={form.years} onChange={set("years")} />}
          </Field>
          <Field label="Start date">{(id) => <Input id={id} type="date" value={form.start_date} onChange={set("start_date")} />}</Field>
          <div />
          <Field label={d.locLabel} hint={`${d.loc[0]} to ${d.loc[1]}`}>
            {(id) => <Input id={id} type="number" min={d.loc[0]} max={d.loc[1]} value={form.locations} placeholder={String(d.locations)} onChange={set("locations")} />}
          </Field>
          <Field label={d.itemLabel} hint={`${d.item[0]} to ${d.item[1]}`}>
            {(id) => <Input id={id} type="number" min={d.item[0]} max={d.item[1]} value={form.items} placeholder={String(d.items)} onChange={set("items")} />}
          </Field>
        </div>
        <p className="flex items-center gap-2 text-[12px] text-ink-3">
          <Badge tone="warn">Synthetic</Badge> Models trained on it are benchmarks only and never serve the application&apos;s forecasts.
        </p>
        <InlineError message={m.error} />
      </div>
    </Modal>
  );
}

