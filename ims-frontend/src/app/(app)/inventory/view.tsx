"use client";

import { Plus, Search, ShoppingCart, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { ProductFormModal, AdjustStockModal, RecordSaleModal, useRefData } from "@/components/forms";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  Button,
  cx,
  DemoTag,
  EmptyState,
  ErrorState,
  IconButton,
  Input,
  LoadingBlock,
  PageHeader,
  Pagination,
  Select,
  StatusBadge,
  Table,
  Tabs,
  Td,
  Th,
  STATUS_LABELS,
} from "@/components/ui";
import { date, dateTime, money, num, titleCase } from "@/lib/format";
import { useApi, useDebounced, usePage, useResetOn } from "@/lib/hooks";
import type { InventoryRow, Movement, PageOf, StockStatus } from "@/lib/types";

type Tab = "stock" | "movements" | "sales";

export default function InventoryView() {
  usePageTitle("Inventory");
  const params = useSearchParams();
  const [tab, setTab] = useState<Tab>("stock");
  const [version, setVersion] = useState(0);
  const [newProduct, setNewProduct] = useState(false);
  const bump = () => setVersion((v) => v + 1);
  return (
    <>
      <PageHeader
        title="Inventory"
        description="Stock on hand at every location. Every change is written to the stock movement ledger."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setNewProduct(true)}>
            New product
          </Button>
        }
      />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "stock", label: "Stock levels" },
          { value: "movements", label: "Stock movements" },
          { value: "sales", label: "Recorded sales" },
        ]}
      />
      <div className="mt-4">
        {tab === "stock" && <StockTable initialStatus={params.get("status") ?? ""} version={version} onChanged={bump} />}
        {tab === "movements" && <Movements version={version} />}
        {tab === "sales" && <Sales version={version} />}
      </div>
      <ProductFormModal open={newProduct} onClose={() => setNewProduct(false)} onSaved={bump} />
    </>
  );
}

const STATUSES: StockStatus[] = ["critical", "low", "healthy", "overstocked"];

function StockTable({ initialStatus, version, onChanged }: { initialStatus: string; version: number; onChanged: () => void }) {
  const { warehouses, categories } = useRefData();
  const [q, setQ] = useState("");
  const [wh, setWh] = useState("");
  const [cat, setCat] = useState("");
  const [status, setStatus] = useState(initialStatus);
  const [sort, setSort] = useState("status");
  const dq = useDebounced(q);
  useResetOn(initialStatus, () => setStatus(initialStatus));
  const [page, setPage] = usePage([dq, wh, cat, status, sort]);
  const { data, error, loading, reload } = useApi<PageOf<InventoryRow> & { status_counts: Record<StockStatus, number>; totals: { units: number; value: number } }>(
    "/inventory",
    { q: dq, warehouse_id: wh, category_id: cat, status, sort, page, page_size: 50, v: version },
  );
  const [adjust, setAdjust] = useState<InventoryRow | null>(null);
  const [sale, setSale] = useState<InventoryRow | null>(null);

  return (
    <div className="rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 size-3.5 text-ink-3" aria-hidden />
          <Input aria-label="Search products" placeholder="Search name or SKU" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
        </div>
        <Select aria-label="Location" value={wh} onChange={(e) => setWh(e.target.value)} className="w-auto">
          <option value="">All locations</option>
          {warehouses.map((w) => (
            <option key={w.id} value={w.id}>
              {w.code} · {w.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Category" value={cat} onChange={(e) => setCat(e.target.value)} className="w-auto">
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by status">
          {STATUSES.map((s) => {
            const on = status.split(",").includes(s);
            return (
              <button
                key={s}
                type="button"
                aria-pressed={on}
                onClick={() => setStatus(on ? status.split(",").filter((x) => x && x !== s).join(",") : [...status.split(",").filter(Boolean), s].join(","))}
                className={cx(
                  "inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-[12.5px]",
                  on ? "border-ink bg-ink text-white" : "border-line-strong text-ink-2 hover:bg-sunken",
                )}
              >
                {STATUS_LABELS[s]}
                <span className={cx("num text-[11px]", on ? "text-white/70" : "text-ink-3")}>{data?.status_counts?.[s] ?? "·"}</span>
              </button>
            );
          })}
        </div>
        {data && (
          <p className="ml-auto text-[12.5px] text-ink-3">
            <span className="num text-ink">{num(data.totals.units)}</span> units ·{" "}
            <span className="num text-ink">{money(data.totals.value)}</span> at cost
          </p>
        )}
      </div>
      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={10} className="p-4" />
      ) : data.items.length === 0 ? (
        <EmptyState title="No stock matches these filters" message="Clear a filter or search for a different product." />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <Table>
            <thead>
              <tr>
                <Th sortKey="product_name" sort={sort} onSort={setSort}>
                  Product
                </Th>
                <Th sortKey="warehouse_name" sort={sort} onSort={setSort}>
                  Location
                </Th>
                <Th align="right" sortKey="on_hand" sort={sort} onSort={setSort}>
                  On hand
                </Th>
                <Th align="right">Incoming</Th>
                <Th align="right">Reorder point</Th>
                <Th align="right" sortKey="days_of_cover" sort={sort} onSort={setSort}>
                  Days of cover
                </Th>
                <Th align="right" sortKey="stock_value" sort={sort} onSort={setSort}>
                  Value
                </Th>
                <Th sortKey="status" sort={sort} onSort={setSort}>
                  Status
                </Th>
                <Th align="right">
                  <span className="sr-only">Actions</span>
                </Th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={`${r.product_id}-${r.warehouse_id}`} className="group hover:bg-paper">
                  <Td>
                    <Link href={`/products/${r.product_id}`} className="font-medium hover:underline">
                      {r.product_name}
                    </Link>
                    <span className="block text-[11.5px] text-ink-3">
                      <span className="mono">{r.sku}</span>
                      {r.category && ` · ${r.category}`}
                    </span>
                  </Td>
                  <Td className="text-ink-2">{r.warehouse_name}</Td>
                  <Td align="right" className="num font-medium">
                    {num(r.on_hand)}
                  </Td>
                  <Td align="right" className="num text-ink-2">
                    {r.incoming ? `+${num(r.incoming)}` : "—"}
                  </Td>
                  <Td align="right" className="num text-ink-2">
                    {num(r.reorder_point)}
                  </Td>
                  <Td align="right" className="num">
                    {r.days_of_cover === null ? "—" : `${num(r.days_of_cover)} d`}
                  </Td>
                  <Td align="right" className="num">
                    {money(r.stock_value)}
                  </Td>
                  <Td>
                    <StatusBadge status={r.status} />
                  </Td>
                  <Td align="right" className="whitespace-nowrap">
                    <IconButton label={`Adjust stock of ${r.product_name} at ${r.warehouse_name}`} onClick={() => setAdjust(r)}>
                      <SlidersHorizontal className="size-4" />
                    </IconButton>
                    <IconButton label={`Record sale of ${r.product_name} at ${r.warehouse_name}`} onClick={() => setSale(r)}>
                      <ShoppingCart className="size-4" />
                    </IconButton>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        </div>
      )}
      <AdjustStockModal
        open={!!adjust}
        onClose={() => setAdjust(null)}
        productId={adjust?.product_id ?? null}
        productName={adjust?.product_name}
        warehouseId={adjust?.warehouse_id}
        onDone={onChanged}
      />
      <RecordSaleModal
        open={!!sale}
        onClose={() => setSale(null)}
        product={sale ? { id: sale.product_id, name: sale.product_name, selling_price: null } : null}
        warehouseId={sale?.warehouse_id}
        onDone={onChanged}
      />
    </div>
  );
}

const MOVE_TONE: Record<string, "good" | "crit" | "neutral" | "accent" | "info"> = {
  purchase_receipt: "good",
  addition: "good",
  sale: "accent",
  reduction: "crit",
  adjustment: "info",
  opening_balance: "neutral",
};

export function MovementTypeBadge({ type }: { type: string }) {
  return <Badge tone={MOVE_TONE[type] ?? "neutral"}>{titleCase(type)}</Badge>;
}

function Movements({ version }: { version: number }) {
  const { warehouses } = useRefData();
  const [q, setQ] = useState("");
  const [wh, setWh] = useState("");
  const [type, setType] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = usePage([dq, wh, type]);
  const { data, error, loading, reload } = useApi<PageOf<Movement>>("/stock-movements", { q: dq, warehouse_id: wh, movement_type: type, page, page_size: 50, v: version });
  return (
    <div className="rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 size-3.5 text-ink-3" aria-hidden />
          <Input aria-label="Search movements" placeholder="Search name or SKU" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
        </div>
        <Select aria-label="Movement type" value={type} onChange={(e) => setType(e.target.value)} className="w-auto">
          <option value="">All types</option>
          {["sale", "purchase_receipt", "addition", "reduction", "adjustment", "opening_balance"].map((t) => (
            <option key={t} value={t}>
              {titleCase(t)}
            </option>
          ))}
        </Select>
        <Select aria-label="Location" value={wh} onChange={(e) => setWh(e.target.value)} className="w-auto">
          <option value="">All locations</option>
          {warehouses.map((w) => (
            <option key={w.id} value={w.id}>
              {w.code} · {w.name}
            </option>
          ))}
        </Select>
      </div>
      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={10} className="p-4" />
      ) : data.items.length === 0 ? (
        <EmptyState title="No stock movements" message="Movements appear here when stock is received, sold or adjusted." />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <Table>
            <thead>
              <tr>
                <Th>Business date</Th>
                <Th>Product</Th>
                <Th>Location</Th>
                <Th>Type</Th>
                <Th align="right">Change</Th>
                <Th align="right">Balance</Th>
                <Th>Reason</Th>
                <Th>Recorded</Th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((m) => (
                <tr key={m.id} className="hover:bg-paper">
                  <Td className="num whitespace-nowrap">{date(m.business_date, "long")}</Td>
                  <Td>
                    <Link href={`/products/${m.product_id}`} className="font-medium hover:underline">
                      {m.product_name}
                    </Link>
                    <span className="mono block text-[11.5px] text-ink-3">{m.sku}</span>
                  </Td>
                  <Td className="text-ink-2">{m.warehouse_name}</Td>
                  <Td>
                    <MovementTypeBadge type={m.movement_type} />
                  </Td>
                  <Td align="right" className={cx("num font-medium", m.quantity > 0 ? "text-good-ink" : "text-crit-ink")}>
                    {m.quantity > 0 ? "+" : "−"}
                    {num(Math.abs(m.quantity))}
                  </Td>
                  <Td align="right" className="num">
                    {num(m.balance_after)}
                  </Td>
                  <Td className="max-w-[260px] text-ink-2">
                    <span className="line-clamp-2">{m.reason ?? "—"}</span>
                  </Td>
                  <Td className="text-[12px] whitespace-nowrap text-ink-3">
                    {dateTime(m.created_at)}
                    <span className="block">
                      {m.created_by ?? "System"} <DemoTag origin={m.data_origin} />
                    </span>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        </div>
      )}
    </div>
  );
}

interface Sale {
  id: number;
  product_id: number;
  sku: string;
  product_name: string;
  warehouse_name: string;
  quantity: number;
  unit_price: number;
  total: number;
  sale_date: string;
  customer_ref: string | null;
  created_at: string;
}

function Sales({ version }: { version: number }) {
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<PageOf<Sale>>("/sales", { page, page_size: 50, v: version });
  return (
    <div className="rounded-lg border border-line bg-surface">
      <p className="border-b border-line px-4 py-2.5 text-[12.5px] text-ink-3">
        Sales recorded in the application. Historical daily sales from the source dataset are used for analytics and forecasting and are not listed
        individually here.
      </p>
      {error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <LoadingBlock rows={6} className="p-4" />
      ) : data.items.length === 0 ? (
        <EmptyState title="No sales recorded yet" message="Use the cart icon on a stock row to record a sale." />
      ) : (
        <div className={cx(loading && "opacity-60")}>
          <Table>
            <thead>
              <tr>
                <Th>Date</Th>
                <Th>Product</Th>
                <Th>Location</Th>
                <Th>Customer</Th>
                <Th align="right">Qty</Th>
                <Th align="right">Unit price</Th>
                <Th align="right">Total</Th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((s) => (
                <tr key={s.id} className="hover:bg-paper">
                  <Td className="num whitespace-nowrap">{date(s.sale_date, "long")}</Td>
                  <Td>
                    <Link href={`/products/${s.product_id}`} className="font-medium hover:underline">
                      {s.product_name}
                    </Link>
                  </Td>
                  <Td className="text-ink-2">{s.warehouse_name}</Td>
                  <Td className="text-ink-2">{s.customer_ref ?? "—"}</Td>
                  <Td align="right" className="num">
                    {num(s.quantity)}
                  </Td>
                  <Td align="right" className="num">
                    {money(s.unit_price, { cents: true })}
                  </Td>
                  <Td align="right" className="num font-medium">
                    {money(s.total, { cents: true })}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        </div>
      )}
    </div>
  );
}
