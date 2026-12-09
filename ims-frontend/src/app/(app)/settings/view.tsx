"use client";

import { Lock, Pencil, Plus, Trash2 } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { useApp } from "@/components/app-context";
import { usePageTitle } from "@/components/page-title";
import {
  Button,
  Checkbox,
  DemoTag,
  EmptyState,
  ErrorState,
  Field,
  IconButton,
  InlineError,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  Panel,
  Segmented,
  Select,
  Table,
  Tabs,
  Td,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { date, money, num } from "@/lib/format";
import { useApi, useMutation, useResetOn } from "@/lib/hooks";
import type { Category, Settings, Warehouse } from "@/lib/types";

type Tab = "business" | "forecasting" | "replenishment" | "categories" | "locations";
const TABS: { value: Tab; label: string }[] = [
  { value: "business", label: "Business" },
  { value: "forecasting", label: "Forecasting" },
  { value: "replenishment", label: "Replenishment" },
  { value: "categories", label: "Categories" },
  { value: "locations", label: "Locations" },
];

export default function SettingsView() {
  usePageTitle("Settings");
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const tab = (TABS.some((t) => t.value === params.get("tab")) ? params.get("tab") : "business") as Tab;
  const setTab = (t: Tab) => router.replace(`${pathname}?tab=${t}`, { scroll: false });
  return (
    <>
      <PageHeader title="Settings" description="Business details, planning policy and reference data." />
      <div className="mb-4">
        <Tabs value={tab} onChange={setTab} tabs={TABS} />
      </div>
      {tab === "business" && <BusinessForm />}
      {tab === "forecasting" && <ForecastForm />}
      {tab === "replenishment" && <ReplenishmentForm />}
      {tab === "categories" && <Categories />}
      {tab === "locations" && <Locations />}
    </>
  );
}

/* ---------------- policy forms ---------------- */

function useSettingsForm<T extends Partial<Settings>>(pick: (s: Settings) => T) {
  const { settings, reloadSettings } = useApp();
  const toast = useToast();
  const [draft, setDraft] = useState<T>(() => pick(settings));
  const m = useMutation();
  const dirty = JSON.stringify(draft) !== JSON.stringify(pick(settings));
  const save = async (body: Partial<Settings>, message = "Settings saved") => {
    const r = await m.run(() => api<Settings>("/settings", { method: "PUT", body }));
    if (r) {
      await reloadSettings();
      toast(message);
    }
    return r;
  };
  return { settings, base: pick(settings), draft, setDraft, dirty, save, m, reset: () => setDraft(pick(settings)) };
}

function FormPanel({
  title,
  subtitle,
  children,
  onSubmit,
  dirty,
  busy,
  error,
  onReset,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
  onSubmit: (e: FormEvent) => void;
  dirty: boolean;
  busy: boolean;
  error: string | null;
  onReset: () => void;
}) {
  return (
    <form onSubmit={onSubmit} noValidate className="max-w-3xl">
      <Panel title={title} subtitle={subtitle}>
        <div className="space-y-4">{children}</div>
        <InlineError message={error} />
        <div className="mt-5 flex justify-end gap-2 border-t border-line pt-4">
          <Button type="button" disabled={!dirty || busy} onClick={onReset}>
            Discard changes
          </Button>
          <Button type="submit" variant="primary" disabled={!dirty} busy={busy}>
            Save
          </Button>
        </div>
      </Panel>
    </form>
  );
}

function BusinessForm() {
  const f = useSettingsForm((s) => ({ business_name: s.business_name, currency: s.currency, business_date: s.business_date }));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const dateChanged = f.draft.business_date !== f.settings.business_date;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const err: Record<string, string> = {};
    if (!f.draft.business_name?.trim()) err.business_name = "Business name is required";
    if (!f.draft.business_date) err.business_date = "Choose a date";
    setErrors(err);
    if (Object.keys(err).length) return;
    await f.save({ ...f.draft, business_name: f.draft.business_name?.trim() }, dateChanged ? "Business date changed; forecasts regenerated from the new date" : "Settings saved");
  };
  return (
    <FormPanel title="Business" subtitle="How the business is named and which day the system treats as today." onSubmit={submit} dirty={f.dirty} busy={f.m.busy} error={f.m.error} onReset={f.reset}>
      <Field label="Business name" error={errors.business_name}>
        {(id) => <Input id={id} value={f.draft.business_name ?? ""} onChange={(e) => f.setDraft({ ...f.draft, business_name: e.target.value })} className="max-w-md" />}
      </Field>
      <Field label="Currency" hint="Used to format prices and costs">
        {(id) => (
          <Select id={id} value={f.draft.currency} onChange={(e) => f.setDraft({ ...f.draft, currency: e.target.value })} className="w-48">
            {["USD", "EUR", "GBP", "CAD", "AUD", "SAR", "AED", "INR", "JPY"].map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field
        label="Business date"
        error={errors.business_date}
        hint="The day the app treats as today. Forecasts start on this date using only sales before it; stock movements and sales are dated with it."
      >
        {(id) => <Input id={id} type="date" value={f.draft.business_date ?? ""} onChange={(e) => f.setDraft({ ...f.draft, business_date: e.target.value })} className="w-48" />}
      </Field>
      {dateChanged && f.draft.business_date && (
        <p className="rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-[12.5px] text-warn-ink">
          Saving moves the business date from {date(f.settings.business_date, "long")} to {date(f.draft.business_date, "long")} and regenerates every forecast from
          the new date (a few seconds). The dataset history ends on 31 Dec 2017, so dates far beyond it forecast from older data.
        </p>
      )}
    </FormPanel>
  );
}

function ForecastForm() {
  const f = useSettingsForm((s) => ({ default_forecast_horizon: s.default_forecast_horizon, forecast_interval: s.forecast_interval }));
  return (
    <FormPanel
      title="Forecasting"
      subtitle="Defaults for the forecasting views. The model itself is managed in the model registry."
      onSubmit={(e) => {
        e.preventDefault();
        f.save(f.draft);
      }}
      dirty={f.dirty}
      busy={f.m.busy}
      error={f.m.error}
      onReset={f.reset}
    >
      <div>
        <p className="mb-1.5 text-[13px] font-medium">Default horizon</p>
        <Segmented
          label="Default horizon"
          value={f.draft.default_forecast_horizon ?? 30}
          onChange={(v) => f.setDraft({ ...f.draft, default_forecast_horizon: v })}
          options={[7, 14, 30, 60, 90].map((d) => ({ value: d, label: `${d} days` }))}
        />
      </div>
      <div>
        <p className="mb-1.5 text-[13px] font-medium">Default prediction interval</p>
        <Segmented
          label="Default prediction interval"
          value={f.draft.forecast_interval ?? 80}
          onChange={(v) => f.setDraft({ ...f.draft, forecast_interval: v })}
          options={[
            { value: 80, label: "80%" },
            { value: 95, label: "95%" },
          ]}
        />
        <p className="mt-1.5 text-[12px] text-ink-3">An 80% band is narrower and covers about four days in five; 95% is wider and more cautious.</p>
      </div>
    </FormPanel>
  );
}

function ReplenishmentForm() {
  const f = useSettingsForm((s) => ({
    safety_stock_method: s.safety_stock_method,
    service_level: s.service_level,
    safety_stock_days: s.safety_stock_days,
    review_period_days: s.review_period_days,
    overstock_days: s.overstock_days,
    low_stock_buffer_pct: s.low_stock_buffer_pct,
    include_draft_po_as_incoming: s.include_draft_po_as_incoming,
  }));
  // numeric inputs are edited as text, then validated on save
  const [text, setText] = useState(() => ({
    service_level: String(Math.round(f.settings.service_level * 1000) / 10),
    safety_stock_days: String(f.settings.safety_stock_days),
    review_period_days: String(f.settings.review_period_days),
    overstock_days: String(f.settings.overstock_days),
    low_stock_buffer_pct: String(f.settings.low_stock_buffer_pct),
  }));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const parsed = {
    service_level: Number(text.service_level) / 100,
    safety_stock_days: Number(text.safety_stock_days),
    review_period_days: Number(text.review_period_days),
    overstock_days: Number(text.overstock_days),
    low_stock_buffer_pct: Number(text.low_stock_buffer_pct),
  };
  const merged = { ...f.draft, ...parsed };
  const dirty = JSON.stringify(merged) !== JSON.stringify(f.base);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const err: Record<string, string> = {};
    const int = (k: keyof typeof text, lo: number, hi: number, label: string) => {
      const v = Number(text[k]);
      if (text[k] === "" || !Number.isInteger(v) || v < lo || v > hi) err[k] = `${label}: whole number from ${lo} to ${hi}`;
    };
    const sl = Number(text.service_level);
    if (text.service_level === "" || Number.isNaN(sl) || sl < 50 || sl > 99.9) err.service_level = "Service level: 50 to 99.9%";
    int("safety_stock_days", 0, 180, "Safety stock days");
    int("review_period_days", 1, 90, "Review period");
    int("overstock_days", 14, 365, "Overstock threshold");
    int("low_stock_buffer_pct", 0, 200, "Low-stock buffer");
    setErrors(err);
    if (Object.keys(err).length) return;
    await f.save(merged, "Replenishment policy saved; recommendations use it immediately");
  };
  const reset = () => {
    f.reset();
    setText({
      service_level: String(Math.round(f.settings.service_level * 1000) / 10),
      safety_stock_days: String(f.settings.safety_stock_days),
      review_period_days: String(f.settings.review_period_days),
      overstock_days: String(f.settings.overstock_days),
      low_stock_buffer_pct: String(f.settings.low_stock_buffer_pct),
    });
    setErrors({});
  };
  const t = (k: keyof typeof text) => (e: React.ChangeEvent<HTMLInputElement>) => setText((x) => ({ ...x, [k]: e.target.value }));

  return (
    <FormPanel
      title="Replenishment policy"
      subtitle="How safety stock, reorder points and order quantities are calculated for every product and location."
      onSubmit={submit}
      dirty={dirty}
      busy={f.m.busy}
      error={f.m.error}
      onReset={reset}
    >
      <div>
        <p className="mb-1.5 text-[13px] font-medium">Safety stock method</p>
        <Segmented
          label="Safety stock method"
          value={f.draft.safety_stock_method ?? "service_level"}
          onChange={(v) => f.setDraft({ ...f.draft, safety_stock_method: v })}
          options={[
            { value: "service_level", label: "Service level (from forecast uncertainty)" },
            { value: "days_of_cover", label: "Fixed days of cover" },
          ]}
        />
        <p className="mt-1.5 text-[12px] text-ink-3">
          {f.draft.safety_stock_method === "service_level"
            ? "Safety stock = z × the spread of lead-time demand, taken from the model's prediction intervals. Higher service levels hold more stock."
            : "Safety stock = this many days of forecast average demand, regardless of uncertainty."}
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {f.draft.safety_stock_method === "service_level" ? (
          <Field label="Target service level (%)" error={errors.service_level} hint="Chance of not running out during a replenishment cycle">
            {(id) => <Input id={id} type="number" step="0.1" min={50} max={99.9} value={text.service_level} onChange={t("service_level")} className="w-32" />}
          </Field>
        ) : (
          <Field label="Safety stock (days of demand)" error={errors.safety_stock_days}>
            {(id) => <Input id={id} type="number" min={0} max={180} value={text.safety_stock_days} onChange={t("safety_stock_days")} className="w-32" />}
          </Field>
        )}
        <Field label="Review period (days)" error={errors.review_period_days} hint="How often stock is reviewed; orders cover lead time plus this period">
          {(id) => <Input id={id} type="number" min={1} max={90} value={text.review_period_days} onChange={t("review_period_days")} className="w-32" />}
        </Field>
        <Field label="Overstock threshold (days)" error={errors.overstock_days} hint="Stock beyond this many days of forecast demand is excess">
          {(id) => <Input id={id} type="number" min={14} max={365} value={text.overstock_days} onChange={t("overstock_days")} className="w-32" />}
        </Field>
        <Field label="Low-stock warning buffer (%)" error={errors.low_stock_buffer_pct} hint="Warn when stock is within this margin above the reorder point">
          {(id) => <Input id={id} type="number" min={0} max={200} value={text.low_stock_buffer_pct} onChange={t("low_stock_buffer_pct")} className="w-32" />}
        </Field>
      </div>
      <Checkbox
        label="Count draft purchase orders as incoming stock"
        hint="When off, only pending, approved and ordered POs reduce the recommended quantity"
        checked={!!f.draft.include_draft_po_as_incoming}
        onChange={(v) => f.setDraft({ ...f.draft, include_draft_po_as_incoming: v })}
      />
      <p className="flex items-center gap-1.5 text-[12.5px] text-ink-3">
        <Lock className="size-3.5" aria-hidden /> Negative stock is always blocked: a sale or adjustment larger than the stock on hand is rejected.
      </p>
    </FormPanel>
  );
}

/* ---------------- reference data ---------------- */

function Categories() {
  const toast = useToast();
  const { data, error, reload } = useApi<Category[]>("/categories");
  const [editing, setEditing] = useState<Category | null | undefined>(undefined);
  const [removing, setRemoving] = useState<Category | null>(null);
  const m = useMutation();
  const remove = async () => {
    if (!removing) return;
    const r = await m.run(() => api(`/categories/${removing.id}`, { method: "DELETE" }));
    if (r !== undefined) {
      toast(`${removing.name} deleted`);
      setRemoving(null);
      reload();
    }
  };
  return (
    <Panel
      className="max-w-3xl"
      title="Product categories"
      actions={
        <Button size="sm" icon={<Plus className="size-3.5" />} onClick={() => setEditing(null)}>
          New category
        </Button>
      }
      bodyClassName="p-0"
    >
      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={6} className="p-4" />
      ) : data.length === 0 ? (
        <EmptyState title="No categories yet" />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Description</Th>
              <Th align="right">Products</Th>
              <Th align="right">
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {data.map((c) => (
              <tr key={c.id} className="hover:bg-paper">
                <Td className="font-medium">{c.name}</Td>
                <Td className="text-ink-2">{c.description ?? "—"}</Td>
                <Td align="right" className="num">
                  {c.product_count}
                </Td>
                <Td align="right" className="whitespace-nowrap">
                  <IconButton label={`Edit ${c.name}`} onClick={() => setEditing(c)}>
                    <Pencil className="size-4" />
                  </IconButton>
                  <IconButton label={`Delete ${c.name}`} onClick={() => setRemoving(c)}>
                    <Trash2 className="size-4" />
                  </IconButton>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <SimpleForm
        open={editing !== undefined}
        title={editing ? `Edit ${editing.name}` : "New category"}
        fields={[
          { key: "name", label: "Name", required: true },
          { key: "description", label: "Description" },
        ]}
        initial={{ name: editing?.name ?? "", description: editing?.description ?? "" }}
        onClose={() => setEditing(undefined)}
        submit={(v) =>
          api<Category>(editing ? `/categories/${editing.id}` : "/categories", {
            method: editing ? "PUT" : "POST",
            body: { name: v.name.trim(), description: v.description.trim() || null },
          })
        }
        onSaved={() => {
          toast(editing ? "Category updated" : "Category added");
          setEditing(undefined);
          reload();
        }}
      />
      <Modal
        open={!!removing}
        onClose={() => setRemoving(null)}
        title={`Delete ${removing?.name ?? "category"}?`}
        footer={
          <>
            <Button onClick={() => setRemoving(null)}>Cancel</Button>
            <Button variant="danger" busy={m.busy} onClick={remove}>
              Delete
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-2">
          {removing?.product_count
            ? `${removing.product_count} product${removing.product_count === 1 ? "" : "s"} will become uncategorised. Their stock and history are not affected.`
            : "No products use this category."}
        </p>
        <InlineError message={m.error} />
      </Modal>
    </Panel>
  );
}

function Locations() {
  const toast = useToast();
  const { data, error, reload } = useApi<Warehouse[]>("/warehouses");
  const [editing, setEditing] = useState<Warehouse | null | undefined>(undefined);
  const [removing, setRemoving] = useState<Warehouse | null>(null);
  const m = useMutation();
  const remove = async () => {
    if (!removing) return;
    const r = await m.run(() => api(`/warehouses/${removing.id}`, { method: "DELETE" }));
    if (r !== undefined) {
      toast(`${removing.name} deleted`);
      setRemoving(null);
      reload();
    }
  };
  return (
    <Panel
      title="Stock locations"
      subtitle="Stores and warehouses that hold stock. Locations linked to the dataset carry its sales history."
      actions={
        <Button size="sm" icon={<Plus className="size-3.5" />} onClick={() => setEditing(null)}>
          New location
        </Button>
      }
      bodyClassName="p-0"
    >
      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={6} className="p-4" />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>City</Th>
              <Th>Sales history</Th>
              <Th align="right">Units on hand</Th>
              <Th align="right">Stock value</Th>
              <Th>Status</Th>
              <Th align="right">
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {data.map((w) => (
              <tr key={w.id} className="hover:bg-paper">
                <Td className="mono">{w.code}</Td>
                <Td className="font-medium">
                  {w.name} <DemoTag origin={w.data_origin} />
                </Td>
                <Td className="text-ink-2">{w.city ?? "—"}</Td>
                <Td className="text-ink-2">{w.dataset_store_id ? `Dataset store ${w.dataset_store_id}` : "In-app sales only"}</Td>
                <Td align="right" className="num">
                  {num(w.stock_units)}
                </Td>
                <Td align="right" className="num">
                  {money(w.stock_value)}
                </Td>
                <Td className={w.is_active ? "text-good-ink" : "text-ink-3"}>{w.is_active ? "Active" : "Inactive"}</Td>
                <Td align="right" className="whitespace-nowrap">
                  <IconButton label={`Edit ${w.name}`} onClick={() => setEditing(w)}>
                    <Pencil className="size-4" />
                  </IconButton>
                  <IconButton label={`Delete ${w.name}`} onClick={() => setRemoving(w)}>
                    <Trash2 className="size-4" />
                  </IconButton>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <SimpleForm
        open={editing !== undefined}
        title={editing ? `Edit ${editing.name}` : "New location"}
        fields={[
          { key: "code", label: "Code", required: true, hint: "Short unique code, e.g. S11" },
          { key: "name", label: "Name", required: true },
          { key: "city", label: "City" },
        ]}
        checkbox={{ key: "is_active", label: "Active", hint: "Inactive locations keep their history" }}
        initial={{ code: editing?.code ?? "", name: editing?.name ?? "", city: editing?.city ?? "", is_active: editing ? String(editing.is_active) : "true" }}
        onClose={() => setEditing(undefined)}
        submit={(v) =>
          api<Warehouse>(editing ? `/warehouses/${editing.id}` : "/warehouses", {
            method: editing ? "PUT" : "POST",
            body: { code: v.code.trim(), name: v.name.trim(), city: v.city.trim() || null, is_active: v.is_active === "true" },
          })
        }
        onSaved={() => {
          toast(editing ? "Location updated" : "Location added");
          setEditing(undefined);
          reload();
        }}
      />
      <Modal
        open={!!removing}
        onClose={() => {
          setRemoving(null);
          m.setError(null);
        }}
        title={`Delete ${removing?.name ?? "location"}?`}
        footer={
          <>
            <Button onClick={() => setRemoving(null)}>Cancel</Button>
            <Button variant="danger" busy={m.busy} onClick={remove}>
              Delete
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-2">
          Locations with stock movements, purchase orders or dataset history cannot be deleted; mark them inactive instead.
        </p>
        <InlineError message={m.error} />
      </Modal>
    </Panel>
  );
}

function SimpleForm({
  open,
  title,
  fields,
  checkbox,
  initial,
  onClose,
  submit,
  onSaved,
}: {
  open: boolean;
  title: string;
  fields: { key: string; label: string; required?: boolean; hint?: string }[];
  checkbox?: { key: string; label: string; hint?: string };
  initial: Record<string, string>;
  onClose: () => void;
  submit: (v: Record<string, string>) => Promise<unknown>;
  onSaved: () => void;
}) {
  const [v, setV] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const m = useMutation();
  useResetOn(open, () => {
    if (!open) return;
    setV(initial);
    setErrors({});
    m.setError(null);
  });
  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const err: Record<string, string> = {};
    for (const f of fields) if (f.required && !v[f.key]?.trim()) err[f.key] = `${f.label} is required`;
    setErrors(err);
    if (Object.keys(err).length) return;
    const r = await m.run(() => submit(v));
    if (r !== undefined) onSaved();
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="simple-form" busy={m.busy}>
            Save
          </Button>
        </>
      }
    >
      <form id="simple-form" onSubmit={onSubmit} noValidate className="space-y-3">
        {fields.map((f) => (
          <Field key={f.key} label={f.label} hint={f.hint} error={errors[f.key]}>
            {(id) => <Input id={id} value={v[f.key] ?? ""} onChange={(e) => setV((x) => ({ ...x, [f.key]: e.target.value }))} />}
          </Field>
        ))}
        {checkbox && (
          <Checkbox label={checkbox.label} hint={checkbox.hint} checked={v[checkbox.key] === "true"} onChange={(c) => setV((x) => ({ ...x, [checkbox.key]: String(c) }))} />
        )}
      </form>
      <InlineError message={m.error} />
    </Modal>
  );
}
