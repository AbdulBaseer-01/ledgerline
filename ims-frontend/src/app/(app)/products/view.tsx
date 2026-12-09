"use client";

import { Archive, Pencil, Plus, RotateCcw, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ProductFormModal, useRefData } from "@/components/forms";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  Button,
  Checkbox,
  cx,
  EmptyState,
  ErrorState,
  IconButton,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  Pagination,
  Select,
  StatusBadge,
  Table,
  Td,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { money, num } from "@/lib/format";
import { useApi, useDebounced, useMutation, usePage } from "@/lib/hooks";
import type { PageOf, Product } from "@/lib/types";

export default function ProductsView() {
  usePageTitle("Products");
  const router = useRouter();
  const toast = useToast();
  const { categories, suppliers } = useRefData();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [sup, setSup] = useState("");
  const [status, setStatus] = useState("");
  const [archived, setArchived] = useState(false);
  const [sort, setSort] = useState("name");
  const [editing, setEditing] = useState<Product | null | undefined>(undefined);
  const [removing, setRemoving] = useState<Product | null>(null);
  const dq = useDebounced(q);
  const [page, setPage] = usePage([dq, cat, sup, status, archived, sort]);
  const { data, error, loading, reload } = useApi<PageOf<Product>>("/products", {
    q: dq,
    category_id: cat,
    supplier_id: sup,
    status,
    include_inactive: archived,
    sort,
    page,
    page_size: 25,
  });
  const m = useMutation();

  const remove = async () => {
    if (!removing) return;
    const r = await m.run(() => api<{ message: string }>(`/products/${removing.id}`, { method: "DELETE" }));
    if (r) {
      toast(r.message);
      setRemoving(null);
      reload();
    }
  };
  const restore = async (p: Product) => {
    await api(`/products/${p.id}/restore`, { method: "POST" });
    toast(`${p.name} restored`);
    reload();
  };

  return (
    <>
      <PageHeader
        title="Products"
        description="Catalogue with pricing, stock policy and current status across all locations."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEditing(null)}>
            New product
          </Button>
        }
      />
      <div className="rounded-lg border border-line bg-surface">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 size-3.5 text-ink-3" aria-hidden />
            <Input aria-label="Search products" placeholder="Search name or SKU" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
          </div>
          <Select aria-label="Category" value={cat} onChange={(e) => setCat(e.target.value)} className="w-auto">
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
          <Select aria-label="Supplier" value={sup} onChange={(e) => setSup(e.target.value)} className="w-auto">
            <option value="">All suppliers</option>
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
          <Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} className="w-auto">
            <option value="">Any status</option>
            <option value="critical">Critical somewhere</option>
            <option value="low">Low stock somewhere</option>
            <option value="overstocked">Overstocked</option>
            <option value="healthy">Healthy everywhere</option>
          </Select>
          <div className="ml-1">
            <Checkbox label="Show archived" checked={archived} onChange={setArchived} />
          </div>
        </div>
        {error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !data ? (
          <LoadingBlock rows={10} className="p-4" />
        ) : data.items.length === 0 ? (
          <EmptyState
            title="No products found"
            message={dq || cat || sup || status ? "Try a different search or clear the filters." : "Create your first product to start tracking stock."}
            action={
              <Button size="sm" icon={<Plus className="size-3.5" />} onClick={() => setEditing(null)}>
                New product
              </Button>
            }
          />
        ) : (
          <div className={cx(loading && "opacity-60")}>
            <Table>
              <thead>
                <tr>
                  <Th sortKey="name" sort={sort} onSort={setSort}>
                    Product
                  </Th>
                  <Th>Category</Th>
                  <Th>Supplier</Th>
                  <Th align="right" sortKey="selling_price" sort={sort} onSort={setSort}>
                    Price
                  </Th>
                  <Th align="right">Margin</Th>
                  <Th align="right" sortKey="on_hand" sort={sort} onSort={setSort}>
                    On hand
                  </Th>
                  <Th align="right" sortKey="stock_value" sort={sort} onSort={setSort}>
                    Stock value
                  </Th>
                  <Th>Status</Th>
                  <Th align="right">
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((p) => {
                  const margin = p.selling_price > 0 ? (100 * (p.selling_price - p.purchase_price)) / p.selling_price : null;
                  return (
                    <tr key={p.id} className={cx("cursor-pointer hover:bg-paper", !p.is_active && "opacity-60")} onClick={() => router.push(`/products/${p.id}`)}>
                      <Td>
                        <Link href={`/products/${p.id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                          {p.name}
                        </Link>
                        <span className="block text-[11.5px] text-ink-3">
                          <span className="mono">{p.sku}</span>
                          {!p.is_active && (
                            <Badge className="ml-1.5" tone="neutral">
                              Archived
                            </Badge>
                          )}
                          {p.data_origin === "user" && (
                            <Badge className="ml-1.5" tone="accent">
                              Added in app
                            </Badge>
                          )}
                        </span>
                      </Td>
                      <Td className="text-ink-2">{p.category_name ?? "—"}</Td>
                      <Td className="text-ink-2">{p.supplier_name ?? "—"}</Td>
                      <Td align="right" className="num">
                        {money(p.selling_price, { cents: true })}
                      </Td>
                      <Td align="right" className="num text-ink-2">
                        {margin === null ? "—" : `${margin.toFixed(0)}%`}
                      </Td>
                      <Td align="right" className="num">
                        {num(p.on_hand)}
                      </Td>
                      <Td align="right" className="num">
                        {money(p.stock_value)}
                      </Td>
                      <Td>
                        <StatusBadge status={p.status} />
                      </Td>
                      <Td align="right" className="whitespace-nowrap">
                        <span onClick={(e) => e.stopPropagation()}>
                          <IconButton label={`Edit ${p.name}`} onClick={() => setEditing(p)}>
                            <Pencil className="size-4" />
                          </IconButton>
                          {p.is_active ? (
                            <IconButton label={`Delete ${p.name}`} onClick={() => setRemoving(p)}>
                              <Trash2 className="size-4" />
                            </IconButton>
                          ) : (
                            <IconButton label={`Restore ${p.name}`} onClick={() => restore(p)}>
                              <RotateCcw className="size-4" />
                            </IconButton>
                          )}
                        </span>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </div>
      <ProductFormModal open={editing !== undefined} onClose={() => setEditing(undefined)} product={editing ?? null} onSaved={reload} />
      <Modal
        open={!!removing}
        onClose={() => setRemoving(null)}
        title={`Delete ${removing?.name ?? ""}?`}
        footer={
          <>
            <Button onClick={() => setRemoving(null)}>Cancel</Button>
            <Button variant="danger" busy={m.busy} onClick={remove} icon={removing?.dataset_item_id || removing?.on_hand ? <Archive className="size-4" /> : <Trash2 className="size-4" />}>
              Delete
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-2">
          Products with stock movements, sales or purchase orders are archived instead of deleted, so the stock ledger and the sales history used for
          forecasting stay complete. Archived products can be restored.
        </p>
        {m.error && <p className="mt-2 text-[13px] text-crit-ink">{m.error}</p>}
      </Modal>
    </>
  );
}
