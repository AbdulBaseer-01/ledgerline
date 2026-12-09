"use client";

import { ChevronDown, ChevronRight, ClipboardList, Search, Settings2, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Fragment, useMemo, useState } from "react";
import { useRefData } from "@/components/forms";
import { usePageTitle } from "@/components/page-title";
import {
  Button,
  Checkbox,
  cx,
  EmptyState,
  ErrorState,
  InlineError,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  Pagination,
  Segmented,
  Select,
  STATUS_LABELS,
  StatusBadge,
  Table,
  Td,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { date, money, num, pct, titleCase } from "@/lib/format";
import { useApi, useDebounced, useMutation, usePage } from "@/lib/hooks";
import type { Engine, PurchaseOrder, Recommendation, StockStatus } from "@/lib/types";
import { ENGINE_LABEL, HistoryWarning } from "@/components/engines";

interface Response {
  items: Recommendation[];
  total: number;
  page: number;
  page_size: number;
  business_date: string;
  summary: { counts: Record<StockStatus, number>; to_order_lines: number; to_order_units: number; to_order_cost: number; excess_value: number };
  settings: {
    service_level: number;
    safety_stock_method: string;
    safety_stock_days: number;
    review_period_days: number;
    overstock_days: number;
    low_stock_buffer_pct: number;
    include_draft_po_as_incoming: boolean;
  };
  forecast_model: { id: number; version: string; engine: Engine; algorithm: string | null; run_id: number | null; origin_date: string | null; history_warning?: string | null } | null;
}

const STATUS_ORDER: StockStatus[] = ["critical", "low", "overstocked", "healthy"];
const key = (r: { product_id: number; warehouse_id: number }) => `${r.product_id}-${r.warehouse_id}`;

export default function ReplenishmentView() {
  usePageTitle("Replenishment");
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const toast = useToast();
  const { warehouses, suppliers } = useRefData();

  const status = params.get("status") ?? "";
  const actionable = params.get("actionable") === "1";
  const product = params.get("product") ?? "";
  const [q, setQ] = useState("");
  const [location, setLocation] = useState("");
  const [supplier, setSupplier] = useState("");
  const [sort, setSort] = useState("priority");
  const [version, setVersion] = useState(0);
  const dq = useDebounced(q);
  const [page, setPage] = usePage([dq, location, supplier, status, actionable, product, sort]);

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params.toString());
    if (v) next.set(k, v);
    else next.delete(k);
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  };

  const { data, error, loading, reload } = useApi<Response>("/replenishment", {
    q: dq,
    warehouse_id: location,
    supplier_id: supplier,
    product_id: product,
    status,
    actionable,
    sort,
    page,
    page_size: 50,
    v: version,
  });

  // selection and edited quantities persist across pages and filters
  const [selected, setSelected] = useState<Map<string, Recommendation>>(new Map());
  const [qty, setQty] = useState<Record<string, string>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);

  const qtyOf = (r: Recommendation) => {
    const v = qty[key(r)];
    return v === undefined ? r.recommended_qty : Number(v);
  };
  const toggle = (r: Recommendation) =>
    setSelected((s) => {
      const n = new Map(s);
      if (n.has(key(r))) n.delete(key(r));
      else n.set(key(r), r);
      return n;
    });
  const selectable = (data?.items ?? []).filter((r) => qtyOf(r) > 0);
  const allOnPage = selectable.length > 0 && selectable.every((r) => selected.has(key(r)));
  const togglePage = () =>
    setSelected((s) => {
      const n = new Map(s);
      for (const r of selectable) {
        if (allOnPage) n.delete(key(r));
        else n.set(key(r), r);
      }
      return n;
    });

  const lines = [...selected.values()].map((r) => ({ rec: r, quantity: qtyOf(r) }));
  const invalid = lines.filter((l) => !Number.isInteger(l.quantity) || l.quantity <= 0);
  const selectionCost = lines.reduce((a, l) => a + (l.quantity > 0 ? l.quantity * l.rec.unit_cost : 0), 0);

  const statusSet = new Set(status ? status.split(",") : []);
  const toggleStatus = (s: StockStatus) => {
    const n = new Set(statusSet);
    if (n.has(s)) n.delete(s);
    else n.add(s);
    setParam("status", STATUS_ORDER.filter((x) => n.has(x)).join(","));
  };

  const s = data?.settings;
  const productName = product && data?.items.find((r) => String(r.product_id) === product)?.product_name;

  return (
    <>
      <PageHeader
        title="Replenishment"
        description="What to order, where and how much, from forecast demand over each supplier's lead time."
        actions={
          <Button variant="primary" icon={<ClipboardList className="size-4" />} disabled={lines.length === 0} onClick={() => setConfirming(true)}>
            {lines.length ? `Create purchase orders (${lines.length} line${lines.length === 1 ? "" : "s"})` : "Create purchase orders"}
          </Button>
        }
      />

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3 xl:grid-cols-6 [&>*]:bg-surface">
        {STATUS_ORDER.map((st) => (
          <button
            key={st}
            type="button"
            aria-pressed={statusSet.has(st)}
            onClick={() => toggleStatus(st)}
            className={cx("min-w-0 px-4 py-3 text-left transition-colors hover:bg-paper", statusSet.has(st) && "!bg-accent-soft")}
          >
            <StatusBadge status={st} />
            <p className="num mt-1.5 text-[18px] font-semibold">{data ? num(data.summary.counts[st]) : "—"}</p>
            <p className="text-[12px] text-ink-3">product-location positions</p>
          </button>
        ))}
        <div className="px-4 py-3">
          <p className="text-[12px] text-ink-3">Recommended to order</p>
          <p className="num mt-1 text-[18px] font-semibold">{data ? money(data.summary.to_order_cost) : "—"}</p>
          <p className="num text-[12px] text-ink-3">{data ? `${num(data.summary.to_order_units)} units · ${num(data.summary.to_order_lines)} lines` : ""}</p>
        </div>
        <div className="px-4 py-3">
          <p className="text-[12px] text-ink-3">Capital in excess stock</p>
          <p className="num mt-1 text-[18px] font-semibold">{data ? money(data.summary.excess_value) : "—"}</p>
          <p className="text-[12px] text-ink-3">{s ? `Above ${s.overstock_days} days of demand` : ""}</p>
        </div>
      </div>

      {s && (
        <p className="mt-3 text-[12.5px] text-ink-3">
          <Settings2 className="mr-1.5 inline size-3.5 align-[-2px]" aria-hidden />
          Policy: {s.safety_stock_method === "service_level" ? `${pct(s.service_level * 100, 0)} service level` : `${s.safety_stock_days} days of safety stock`},{" "}
          {s.review_period_days}-day review period, low-stock warning {s.low_stock_buffer_pct}% above the reorder point,{" "}
          {s.include_draft_po_as_incoming ? "draft orders count as incoming" : "draft orders ignored"}.
          {data?.forecast_model && (
            <>
              {" "}
              Demand comes from the production model, {ENGINE_LABEL[data.forecast_model.engine]} ({data.forecast_model.algorithm},{" "}
              <span className="mono">{data.forecast_model.version}</span>).
            </>
          )}
          <Link href="/settings?tab=replenishment" className="ml-1.5 font-medium text-accent hover:underline">
            Change
          </Link>
        </p>
      )}

      {data?.forecast_model?.history_warning && (
        <div className="mt-4">
          <HistoryWarning model={data.forecast_model} />
        </div>
      )}

      <div className="mt-4 rounded-lg border border-line bg-surface">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative w-full sm:w-60">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 size-3.5 text-ink-3" aria-hidden />
            <Input aria-label="Search products" placeholder="Search product or SKU" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
          </div>
          <Select aria-label="Location" value={location} onChange={(e) => setLocation(e.target.value)} className="w-40">
            <option value="">All locations</option>
            {warehouses.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </Select>
          <Select aria-label="Supplier" value={supplier} onChange={(e) => setSupplier(e.target.value)} className="w-48">
            <option value="">All suppliers</option>
            {suppliers.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </Select>
          <Checkbox label="Only positions to reorder" checked={actionable} onChange={(v) => setParam("actionable", v ? "1" : "")} />
          {(status || product) && (
            <Button
              size="sm"
              variant="ghost"
              icon={<X className="size-3.5" />}
              onClick={() => {
                const next = new URLSearchParams(params.toString());
                next.delete("status");
                next.delete("product");
                router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
              }}
            >
              Clear {product ? (productName ? `“${productName}”` : "product") : ""}
              {product && status ? " and " : ""}
              {status ? status.split(",").map((x) => STATUS_LABELS[x as StockStatus] ?? x).join(", ") : ""} filter
            </Button>
          )}
          <div className="ml-auto">
            <Segmented
              label="Sort"
              value={sort}
              onChange={setSort}
              options={[
                { value: "priority", label: "Priority" },
                { value: "days_to_stockout", label: "Stockout" },
                { value: "-recommended_cost", label: "Order value" },
                { value: "-excess_value", label: "Excess" },
              ]}
            />
          </div>
        </div>

        {error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !data ? (
          <LoadingBlock rows={12} className="p-4" />
        ) : data.items.length === 0 ? (
          <EmptyState title="Nothing matches" message="No product-location positions match these filters." />
        ) : (
          <div className={cx(loading && "opacity-60")}>
            <Table>
              <thead>
                <tr>
                  <Th className="w-8">
                    <input
                      type="checkbox"
                      aria-label="Select all reorderable rows on this page"
                      className="size-4 accent-[var(--color-accent)]"
                      checked={allOnPage}
                      disabled={selectable.length === 0}
                      onChange={togglePage}
                    />
                  </Th>
                  <Th>Product</Th>
                  <Th>Location</Th>
                  <Th align="right">On hand</Th>
                  <Th align="right">Incoming</Th>
                  <Th align="right">
                    Daily demand
                  </Th>
                  <Th align="right">Reorder point</Th>
                  <Th align="right">Stockout</Th>
                  <Th align="right">
                    <span title="Probability that demand over the lead time exceeds the inventory position">Stockout risk</span>
                  </Th>
                  <Th align="right">Order qty</Th>
                  <Th align="right">Cost</Th>
                  <Th>Status</Th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => {
                  const k = key(r);
                  const open = expanded.has(k);
                  const q2 = qty[k] ?? String(r.recommended_qty);
                  const qn = Number(q2);
                  const bad = q2 !== "" && (!Number.isInteger(qn) || qn < 0);
                  return (
                    <Fragment key={k}>
                      <tr className={cx("hover:bg-paper", selected.has(k) && "bg-accent-soft/50")}>
                        <Td>
                          <input
                            type="checkbox"
                            aria-label={`Select ${r.product_name} at ${r.warehouse_name}`}
                            className="size-4 accent-[var(--color-accent)]"
                            checked={selected.has(k)}
                            disabled={!(qn > 0)}
                            onChange={() => toggle(r)}
                          />
                        </Td>
                        <Td>
                          <div className="flex items-start gap-1">
                            <button
                              type="button"
                              aria-expanded={open}
                              aria-label={`${open ? "Hide" : "Show"} calculation for ${r.product_name} at ${r.warehouse_name}`}
                              className="-ml-1 rounded p-0.5 text-ink-3 hover:bg-sunken hover:text-ink"
                              onClick={() =>
                                setExpanded((e) => {
                                  const n = new Set(e);
                                  if (n.has(k)) n.delete(k);
                                  else n.add(k);
                                  return n;
                                })
                              }
                            >
                              {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                            </button>
                            <div className="min-w-0">
                              <Link href={`/products/${r.product_id}`} className="font-medium hover:underline">
                                {r.product_name}
                              </Link>
                              <span className="block text-[11.5px] text-ink-3">
                                <span className="mono">{r.sku}</span> · {r.supplier_name ?? "No supplier"}
                              </span>
                            </div>
                          </div>
                        </Td>
                        <Td className="whitespace-nowrap text-ink-2">{r.warehouse_name}</Td>
                        <Td align="right" className="num">
                          {num(r.on_hand)}
                        </Td>
                        <Td align="right" className="num text-ink-2">
                          {r.incoming ? `+${num(r.incoming)}` : "—"}
                        </Td>
                        <Td align="right" className="num">
                          {num(r.avg_daily_demand, 1)}
                        </Td>
                        <Td align="right" className="num">
                          {num(r.reorder_point)}
                        </Td>
                        <Td align="right" className={cx("num whitespace-nowrap", r.days_to_stockout !== null && r.days_to_stockout < r.lead_time_days && "font-medium text-crit-ink")}>
                          {r.days_to_stockout === null ? "> 90 d" : r.days_to_stockout === 0 ? "Out now" : `${r.days_to_stockout} d`}
                        </Td>
                        <Td align="right" className={cx("num", (r.stockout_risk ?? 0) >= 0.5 ? "font-medium text-crit-ink" : (r.stockout_risk ?? 0) >= 0.2 ? "text-warn-ink" : "text-ink-2")}>
                          {r.stockout_risk == null ? "—" : pct(r.stockout_risk * 100, 0)}
                        </Td>
                        <Td align="right">
                          <input
                            type="number"
                            min={0}
                            step={1}
                            inputMode="numeric"
                            aria-label={`Order quantity for ${r.product_name} at ${r.warehouse_name}`}
                            aria-invalid={bad}
                            value={q2}
                            onChange={(e) => {
                              const v = e.target.value;
                              setQty((m) => ({ ...m, [k]: v }));
                              if (!(Number(v) > 0)) setSelected((s) => (s.has(k) ? new Map([...s].filter(([x]) => x !== k)) : s));
                            }}
                            className={cx(
                              "num h-7 w-20 rounded border bg-surface px-2 text-right text-[13px] focus:border-accent focus:outline-none",
                              bad ? "border-crit" : "border-line-strong",
                              qn > 0 && "font-semibold",
                            )}
                          />
                        </Td>
                        <Td align="right" className="num text-ink-2">
                          {qn > 0 ? money(qn * r.unit_cost) : "—"}
                        </Td>
                        <Td>
                          <StatusBadge status={r.status} />
                        </Td>
                      </tr>
                      {open && (
                        <tr className="bg-paper">
                          <Td colSpan={12} className="!py-3">
                            <Explain r={r} />
                          </Td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </Table>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </div>

      {lines.length > 0 && (
        <div className="sticky bottom-3 z-10 mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line-strong bg-surface px-4 py-2.5 shadow-md">
          <p className="text-[13px]">
            <span className="font-semibold">{lines.length}</span> line{lines.length === 1 ? "" : "s"} selected ·{" "}
            <span className="num">{num(lines.reduce((a, l) => a + Math.max(0, l.quantity), 0))}</span> units ·{" "}
            <span className="num font-semibold">{money(selectionCost)}</span>
          </p>
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" onClick={() => setSelected(new Map())}>
              Clear selection
            </Button>
            <Button size="sm" variant="primary" disabled={invalid.length > 0} onClick={() => setConfirming(true)}>
              Review and create
            </Button>
          </div>
        </div>
      )}

      <CreateOrdersModal
        open={confirming}
        onClose={() => setConfirming(false)}
        lines={lines}
        onCreated={(orders) => {
          setConfirming(false);
          setSelected(new Map());
          setQty({});
          setVersion((v) => v + 1);
          toast(`${orders.length} purchase order${orders.length === 1 ? "" : "s"} created: ${orders.map((o) => o.po_number).join(", ")}`);
          if (orders.length === 1) router.push(`/purchase-orders?id=${orders[0].id}`);
        }}
      />
    </>
  );
}

function Explain({ r }: { r: Recommendation }) {
  const rows: [string, string][] = [
    ["Forecast method", r.forecast_method === "model" ? "Production ML model" : "Recent daily average (no model history)"],
    ["Demand during lead time", `${num(r.demand_lead_time)} units over ${r.lead_time_days} days`],
    ["Safety stock", `${num(r.safety_stock)} units`],
    ["Reorder point", `${num(r.reorder_point)} = lead-time demand + safety stock`],
    ["Order-up-to level", `${num(r.order_up_to)} (lead time + ${r.review_period_days}-day review)`],
    ["Inventory position", `${num(r.inventory_position)} = ${num(r.on_hand)} on hand + ${num(r.incoming)} incoming`],
    ["Next 30 days demand", `${num(r.demand_30d)} units`],
    ["Days of cover", r.days_of_cover === null ? "No forecast demand" : `${num(r.days_of_cover)} days`],
    ["Stockout date", r.stockout_date ? date(r.stockout_date, "long") : "Not within 90 days"],
    ["Order by", r.reorder_by ? date(r.reorder_by, "long") : "—"],
    ["Stockout risk", r.stockout_risk == null ? "—" : `${pct(r.stockout_risk * 100, 1)} chance lead-time demand exceeds the position`],
    ["Overstock risk", r.overstock_risk == null ? "—" : `${pct(r.overstock_risk * 100, 1)} chance stock outlasts the overstock window`],
    ...(r.excess_units > 0 ? ([["Excess stock", `${num(r.excess_units)} units (${money(r.excess_value)})`]] as [string, string][]) : []),
  ];
  return (
    <div>
      <p className="text-[13px] text-ink">{r.reason}</p>
      <dl className="mt-2 grid gap-x-6 gap-y-1.5 text-[12.5px] sm:grid-cols-2 lg:grid-cols-3">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3 border-b border-line/60 pb-1">
            <dt className="text-ink-3">{k}</dt>
            <dd className="num text-right">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function CreateOrdersModal({
  open,
  onClose,
  lines,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  lines: { rec: Recommendation; quantity: number }[];
  onCreated: (orders: PurchaseOrder[]) => void;
}) {
  const [status, setStatus] = useState<"draft" | "pending">("draft");
  const m = useMutation();
  const groups = useMemo(() => {
    const g = new Map<string, { supplier: string; warehouse: string; lines: typeof lines }>();
    for (const l of lines) {
      const k = `${l.rec.supplier_id}-${l.rec.warehouse_id}`;
      if (!g.has(k)) g.set(k, { supplier: l.rec.supplier_name ?? "No supplier", warehouse: l.rec.warehouse_name, lines: [] });
      g.get(k)!.lines.push(l);
    }
    return [...g.values()];
  }, [lines]);
  const missingSupplier = lines.filter((l) => l.rec.supplier_id === null);
  const invalid = lines.filter((l) => !Number.isInteger(l.quantity) || l.quantity <= 0);

  const submit = async () => {
    const r = await m.run(() =>
      api<PurchaseOrder[]>("/purchase-orders/from-recommendations", {
        method: "POST",
        body: { status, lines: lines.map((l) => ({ product_id: l.rec.product_id, warehouse_id: l.rec.warehouse_id, quantity: l.quantity })) },
      }),
    );
    if (r) onCreated(r);
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Create purchase orders"
      width="max-w-xl"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={m.busy} disabled={missingSupplier.length > 0 || invalid.length > 0 || lines.length === 0} onClick={submit}>
            Create {groups.length} order{groups.length === 1 ? "" : "s"}
          </Button>
        </>
      }
    >
      <p className="text-[13px] text-ink-2">Lines are grouped into one order per supplier and delivery location.</p>
      <div className="mt-3 max-h-[46vh] space-y-3 overflow-y-auto">
        {groups.map((g) => (
          <div key={`${g.supplier}-${g.warehouse}`} className="rounded-md border border-line">
            <div className="flex items-center justify-between border-b border-line bg-paper px-3 py-2 text-[12.5px]">
              <span className="font-medium">
                {g.supplier} → {g.warehouse}
              </span>
              <span className="num text-ink-2">{money(g.lines.reduce((a, l) => a + l.quantity * l.rec.unit_cost, 0))}</span>
            </div>
            <ul className="divide-y divide-line/70">
              {g.lines.map((l) => (
                <li key={key(l.rec)} className="flex items-center justify-between gap-3 px-3 py-1.5 text-[12.5px]">
                  <span className="truncate">{l.rec.product_name}</span>
                  <span className="num shrink-0 text-ink-2">
                    {num(l.quantity)} × {money(l.rec.unit_cost, { cents: true })}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <span className="text-[13px] text-ink-2">Create as</span>
        <Segmented
          label="Initial status"
          value={status}
          onChange={setStatus}
          options={[
            { value: "draft", label: titleCase("draft") },
            { value: "pending", label: "Pending approval" },
          ]}
        />
      </div>
      {missingSupplier.length > 0 && (
        <InlineError message={`${missingSupplier.map((l) => l.rec.product_name).join(", ")} ha${missingSupplier.length === 1 ? "s" : "ve"} no supplier. Assign one on the product before ordering.`} />
      )}
      <InlineError message={m.error} />
    </Modal>
  );
}
