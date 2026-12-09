"use client";

import { Plus, Trash2 } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { money, num } from "@/lib/format";
import { useApi, useMutation, useResetOn } from "@/lib/hooks";
import type { Category, PageOf, Product, PurchaseOrder, Supplier, Warehouse } from "@/lib/types";
import { Button, Field, IconButton, InlineError, Input, Modal, Segmented, Select, Textarea, useToast } from "./ui";

export function useRefData() {
  const categories = useApi<Category[]>("/categories");
  const suppliers = useApi<Supplier[]>("/suppliers");
  const warehouses = useApi<Warehouse[]>("/warehouses");
  return { categories: categories.data ?? [], suppliers: suppliers.data ?? [], warehouses: warehouses.data ?? [] };
}

/* ---------------- product ---------------- */
type ProductDraft = {
  name: string;
  sku: string;
  description: string;
  category_id: string;
  supplier_id: string;
  default_warehouse_id: string;
  selling_price: string;
  purchase_price: string;
  min_stock: string;
  max_stock: string;
  reorder_threshold: string;
  lead_time_days: string;
  order_multiple: string;
  initial_stock: string;
};

function draftFrom(p?: Product | null): ProductDraft {
  const s = (v: number | null | undefined) => (v === null || v === undefined ? "" : String(v));
  return {
    name: p?.name ?? "",
    sku: p?.sku ?? "",
    description: p?.description ?? "",
    category_id: s(p?.category_id),
    supplier_id: s(p?.supplier_id),
    default_warehouse_id: s(p?.default_warehouse_id),
    selling_price: s(p?.selling_price),
    purchase_price: s(p?.purchase_price),
    min_stock: s(p?.min_stock ?? 0),
    max_stock: s(p?.max_stock),
    reorder_threshold: s(p?.reorder_threshold ?? 0),
    lead_time_days: s(p?.lead_time_days),
    order_multiple: s(p?.order_multiple ?? 1),
    initial_stock: "0",
  };
}

function validateProduct(d: ProductDraft, creating: boolean): Record<string, string> {
  const e: Record<string, string> = {};
  if (!d.name.trim()) e.name = "Name is required";
  if (!d.sku.trim()) e.sku = "SKU is required";
  else if (!/^[A-Za-z0-9][A-Za-z0-9\-_.]*$/.test(d.sku)) e.sku = "Letters, numbers, dashes, dots and underscores only";
  const money = (k: keyof ProductDraft, label: string) => {
    if (d[k] === "") e[k] = `${label} is required`;
    else if (Number.isNaN(Number(d[k])) || Number(d[k]) < 0) e[k] = `${label} must be zero or more`;
  };
  money("selling_price", "Selling price");
  money("purchase_price", "Purchase price");
  const int = (k: keyof ProductDraft, label: string, min = 0) => {
    if (d[k] !== "" && (!Number.isInteger(Number(d[k])) || Number(d[k]) < min)) e[k] = `${label} must be a whole number ≥ ${min}`;
  };
  int("min_stock", "Minimum stock");
  int("max_stock", "Maximum stock");
  int("reorder_threshold", "Reorder threshold");
  int("lead_time_days", "Lead time");
  int("order_multiple", "Order multiple", 1);
  if (creating) int("initial_stock", "Initial stock");
  if (d.max_stock !== "" && Number(d.max_stock) < Number(d.min_stock || 0)) e.max_stock = "Must be at least the minimum stock";
  if (creating && Number(d.initial_stock) > 0 && !d.default_warehouse_id) e.default_warehouse_id = "Choose where the initial stock is held";
  return e;
}

export function ProductFormModal({
  open,
  onClose,
  product,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  product?: Product | null;
  onSaved: (p: Product) => void;
}) {
  const creating = !product;
  const ref = useRefData();
  const toast = useToast();
  const [d, setD] = useState<ProductDraft>(draftFrom(product));
  const [touched, setTouched] = useState(false);
  const m = useMutation();
  useResetOn(open ? `open:${product?.id ?? "new"}` : "closed", () => {
    if (!open) return;
    setD(draftFrom(product));
    setTouched(false);
    m.setError(null);
  });
  const errors = validateProduct(d, creating);
  const set = (k: keyof ProductDraft) => (e: { target: { value: string } }) => setD((x) => ({ ...x, [k]: e.target.value }));
  const err = (k: string) => (touched ? errors[k] : undefined);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length) return;
    const n = (v: string) => (v === "" ? null : Number(v));
    const body = {
      name: d.name.trim(),
      sku: d.sku.trim(),
      description: d.description || null,
      category_id: n(d.category_id),
      supplier_id: n(d.supplier_id),
      default_warehouse_id: n(d.default_warehouse_id),
      selling_price: Number(d.selling_price),
      purchase_price: Number(d.purchase_price),
      min_stock: Number(d.min_stock || 0),
      max_stock: n(d.max_stock),
      reorder_threshold: Number(d.reorder_threshold || 0),
      lead_time_days: n(d.lead_time_days),
      order_multiple: Number(d.order_multiple || 1),
      ...(creating ? { initial_stock: Number(d.initial_stock || 0) } : { is_active: product!.is_active }),
    };
    const saved = await m.run(() =>
      creating ? api<Product>("/products", { method: "POST", body }) : api<Product>(`/products/${product!.id}`, { method: "PUT", body }),
    );
    if (saved) {
      toast(creating ? `${saved.name} created` : `${saved.name} saved`);
      onSaved(saved);
      onClose();
    }
  };

  const supplierLead = ref.suppliers.find((s) => String(s.id) === d.supplier_id)?.lead_time_days;
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={creating ? "New product" : `Edit ${product?.name}`}
      width="max-w-2xl"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="product-form" busy={m.busy}>
            {creating ? "Create product" : "Save changes"}
          </Button>
        </>
      }
    >
      <form id="product-form" onSubmit={submit} noValidate className="space-y-4">
        <InlineError message={m.error} />
        <div className="grid gap-3 sm:grid-cols-[1fr_180px]">
          <Field label="Product name" error={err("name")}>
            {(id) => <Input id={id} value={d.name} onChange={set("name")} autoFocus />}
          </Field>
          <Field label="SKU" error={err("sku")}>
            {(id) => <Input id={id} value={d.sku} onChange={set("sku")} className="num" />}
          </Field>
        </div>
        <Field label="Description">{(id) => <Textarea id={id} value={d.description} onChange={set("description")} rows={2} />}</Field>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Category">
            {(id) => (
              <Select id={id} value={d.category_id} onChange={set("category_id")}>
                <option value="">None</option>
                {ref.categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Supplier">
            {(id) => (
              <Select id={id} value={d.supplier_id} onChange={set("supplier_id")}>
                <option value="">None</option>
                {ref.suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Default location" error={err("default_warehouse_id")}>
            {(id) => (
              <Select id={id} value={d.default_warehouse_id} onChange={set("default_warehouse_id")}>
                <option value="">None</option>
                {ref.warehouses.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.code} · {w.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Selling price" error={err("selling_price")}>
            {(id) => <Input id={id} type="number" min="0" step="0.01" value={d.selling_price} onChange={set("selling_price")} className="num" />}
          </Field>
          <Field label="Purchase price (unit cost)" error={err("purchase_price")}>
            {(id) => <Input id={id} type="number" min="0" step="0.01" value={d.purchase_price} onChange={set("purchase_price")} className="num" />}
          </Field>
        </div>
        <fieldset className="rounded-md border border-line p-3">
          <legend className="px-1 text-[12px] font-medium text-ink-2">Stock policy (per location)</legend>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Minimum stock" hint="Floor for safety stock" error={err("min_stock")}>
              {(id) => <Input id={id} type="number" min="0" value={d.min_stock} onChange={set("min_stock")} className="num" />}
            </Field>
            <Field label="Maximum stock" hint="Caps order-up-to level" error={err("max_stock")}>
              {(id) => <Input id={id} type="number" min="0" value={d.max_stock} onChange={set("max_stock")} className="num" placeholder="No limit" />}
            </Field>
            <Field label="Reorder threshold" hint="Floor for reorder point" error={err("reorder_threshold")}>
              {(id) => <Input id={id} type="number" min="0" value={d.reorder_threshold} onChange={set("reorder_threshold")} className="num" />}
            </Field>
            <Field
              label="Lead time (days)"
              hint={supplierLead !== undefined ? `Blank uses supplier's ${supplierLead} days` : "Blank uses supplier lead time"}
              error={err("lead_time_days")}
            >
              {(id) => <Input id={id} type="number" min="0" value={d.lead_time_days} onChange={set("lead_time_days")} className="num" />}
            </Field>
            <Field label="Order multiple" hint="Case or pack size" error={err("order_multiple")}>
              {(id) => <Input id={id} type="number" min="1" value={d.order_multiple} onChange={set("order_multiple")} className="num" />}
            </Field>
            {creating && (
              <Field label="Initial stock" hint="Recorded as an opening balance" error={err("initial_stock")}>
                {(id) => <Input id={id} type="number" min="0" value={d.initial_stock} onChange={set("initial_stock")} className="num" />}
              </Field>
            )}
          </div>
        </fieldset>
      </form>
    </Modal>
  );
}

/* ---------------- stock adjustment ---------------- */
export function AdjustStockModal({
  open,
  onClose,
  productId,
  productName,
  warehouseId,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  productId: number | null;
  productName?: string;
  warehouseId?: number | null;
  onDone: () => void;
}) {
  const { warehouses } = useRefData();
  const toast = useToast();
  const [kind, setKind] = useState<"addition" | "reduction" | "set">("addition");
  const [wh, setWh] = useState<string>("");
  const [qty, setQty] = useState("");
  const [reason, setReason] = useState("");
  const m = useMutation();
  useResetOn(open ? `open:${productId}:${warehouseId}` : "closed", () => {
    if (!open) return;
    setKind("addition");
    setWh(warehouseId ? String(warehouseId) : "");
    setQty("");
    setReason("");
    m.setError(null);
  });
  const inv = useApi<PageOf<{ warehouse_id: number; on_hand: number }>>(
    open && productId ? "/inventory" : null,
    { page_size: 500, q: undefined },
  );
  const current = useMemo(() => {
    const rows = (inv.data?.items ?? []) as unknown as { product_id: number; warehouse_id: number; on_hand: number }[];
    return rows.find((r) => r.product_id === productId && String(r.warehouse_id) === wh)?.on_hand ?? 0;
  }, [inv.data, productId, wh]);
  const q = Number(qty);
  const qtyError = qty === "" ? null : !Number.isInteger(q) || q < 0 ? "Enter a whole number" : kind !== "set" && q === 0 ? "Must be more than zero" : kind === "reduction" && q > current ? `Only ${current} on hand` : null;
  const after = kind === "addition" ? current + q : kind === "reduction" ? current - q : q;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!productId || !wh || qty === "" || qtyError) return;
    const ok = await m.run(() =>
      api("/inventory/adjust", { method: "POST", body: { product_id: productId, warehouse_id: Number(wh), kind, quantity: q, reason: reason || null } }),
    );
    if (ok) {
      toast(`Stock updated: ${productName ?? "product"} now ${num(after)} units`);
      onDone();
      onClose();
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Adjust stock"
      description={productName}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="adjust-form" busy={m.busy} disabled={!wh || qty === "" || !!qtyError}>
            Record movement
          </Button>
        </>
      }
    >
      <form id="adjust-form" onSubmit={submit} className="space-y-4" noValidate>
        <InlineError message={m.error} />
        <Segmented
          label="Adjustment type"
          value={kind}
          onChange={setKind}
          options={[
            { value: "addition", label: "Add stock" },
            { value: "reduction", label: "Remove stock" },
            { value: "set", label: "Set counted quantity" },
          ]}
        />
        <Field label="Location">
          {(id) => (
            <Select id={id} value={wh} onChange={(e) => setWh(e.target.value)} required>
              <option value="">Choose location</option>
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code} · {w.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={kind === "set" ? "Counted quantity" : "Quantity"} error={qtyError}>
            {(id) => <Input id={id} type="number" min="0" value={qty} onChange={(e) => setQty(e.target.value)} className="num" />}
          </Field>
          <div className="flex flex-col justify-end pb-1 text-[12.5px] text-ink-3">
            {wh && (
              <span>
                On hand <span className="num text-ink">{num(current)}</span>
                {qty !== "" && !qtyError && (
                  <>
                    {" "}→ <span className="num font-semibold text-ink">{num(after)}</span>
                  </>
                )}
              </span>
            )}
          </div>
        </div>
        <Field label="Reason" hint="Saved on the stock movement for audit">
          {(id) => <Input id={id} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. damaged in transit, cycle count" />}
        </Field>
      </form>
    </Modal>
  );
}

/* ---------------- sale ---------------- */
export function RecordSaleModal({
  open,
  onClose,
  product,
  warehouseId,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  product: { id: number; name: string; selling_price: number | null } | null;
  warehouseId?: number | null;
  onDone: () => void;
}) {
  const { warehouses } = useRefData();
  const toast = useToast();
  const [wh, setWh] = useState("");
  const [qty, setQty] = useState("1");
  const [price, setPrice] = useState("");
  const [customer, setCustomer] = useState("");
  const m = useMutation();
  useResetOn(open ? `open:${product?.id}:${warehouseId}` : "closed", () => {
    if (!open) return;
    setWh(warehouseId ? String(warehouseId) : "");
    setQty("1");
    setPrice(product && product.selling_price !== null ? String(product.selling_price) : "");
    setCustomer("");
    m.setError(null);
  });
  const q = Number(qty);
  const qtyError = qty !== "" && (!Number.isInteger(q) || q <= 0) ? "Enter a whole number above zero" : null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!product || !wh || qtyError) return;
    const sale = await m.run(() =>
      api<{ on_hand_after: number }>("/sales", {
        method: "POST",
        body: { product_id: product.id, warehouse_id: Number(wh), quantity: q, unit_price: price === "" ? null : Number(price), customer_ref: customer || null },
      }),
    );
    if (sale) {
      toast(`Sale recorded. ${num(sale.on_hand_after)} units left at this location.`);
      onDone();
      onClose();
    }
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Record sale"
      description={product?.name}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="sale-form" busy={m.busy} disabled={!wh || !qty || !!qtyError}>
            Record sale
          </Button>
        </>
      }
    >
      <form id="sale-form" onSubmit={submit} className="space-y-4" noValidate>
        <InlineError message={m.error} />
        <Field label="Location">
          {(id) => (
            <Select id={id} value={wh} onChange={(e) => setWh(e.target.value)}>
              <option value="">Choose location</option>
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code} · {w.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Quantity" error={qtyError}>
            {(id) => <Input id={id} type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} className="num" />}
          </Field>
          <Field label="Unit price" hint={price === "" ? "Blank uses the list price" : undefined}>
            {(id) => <Input id={id} type="number" min="0" step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} className="num" />}
          </Field>
        </div>
        <Field label="Customer reference" hint="Optional">
          {(id) => <Input id={id} value={customer} onChange={(e) => setCustomer(e.target.value)} />}
        </Field>
        {!qtyError && (
          <p className="text-[12.5px] text-ink-3">
            {price !== "" && (
              <>
                Total <span className="num font-semibold text-ink">{money(q * Number(price), { cents: true })}</span>.{" "}
              </>
            )}
            The sale is dated on the business
            date, reduces stock through the ledger and is added to the sales history used for forecasting.
          </p>
        )}
      </form>
    </Modal>
  );
}

/* ---------------- purchase order editor ---------------- */
type Line = { product_id: string; quantity_ordered: string; unit_cost: string };

export function PurchaseOrderModal({
  open,
  onClose,
  order,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  order?: PurchaseOrder | null;
  onSaved: (po: PurchaseOrder) => void;
}) {
  const creating = !order;
  const { suppliers, warehouses } = useRefData();
  const products = useApi<PageOf<Product>>(open ? "/products" : null, { page_size: 500 });
  const toast = useToast();
  const [supplier, setSupplier] = useState("");
  const [wh, setWh] = useState("");
  const [expected, setExpected] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [touched, setTouched] = useState(false);
  const m = useMutation();
  useResetOn(open ? `open:${order?.id ?? "new"}` : "closed", () => {
    if (!open) return;
    setTouched(false);
    m.setError(null);
    setSupplier(order ? String(order.supplier_id) : "");
    setWh(order ? String(order.warehouse_id) : "");
    setExpected(order?.expected_date ?? "");
    setNotes(order?.notes ?? "");
    setLines(
      order
        ? order.items.map((i) => ({ product_id: String(i.product_id), quantity_ordered: String(i.quantity_ordered), unit_cost: String(i.unit_cost) }))
        : [{ product_id: "", quantity_ordered: "", unit_cost: "" }],
    );
  });

  const all = products.data?.items ?? [];
  const forSupplier = supplier ? all.filter((p) => String(p.supplier_id) === supplier) : all;
  const lineErrors = lines.map((l) => {
    if (!l.product_id) return "Choose a product";
    const q = Number(l.quantity_ordered);
    if (!Number.isInteger(q) || q <= 0) return "Quantity must be a whole number above zero";
    if (l.unit_cost !== "" && (Number.isNaN(Number(l.unit_cost)) || Number(l.unit_cost) < 0)) return "Cost must be zero or more";
    return null;
  });
  const dupe = new Set(lines.map((l) => l.product_id)).size !== lines.length;
  const formError = !supplier ? "Choose a supplier" : !wh ? "Choose a destination" : lines.length === 0 ? "Add at least one line" : dupe ? "Each product can appear once" : null;
  const total = lines.reduce((s, l) => s + (Number(l.quantity_ordered) || 0) * (Number(l.unit_cost) || 0), 0);

  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (formError || lineErrors.some(Boolean)) return;
    const items = lines.map((l) => ({
      product_id: Number(l.product_id),
      quantity_ordered: Number(l.quantity_ordered),
      unit_cost: l.unit_cost === "" ? null : Number(l.unit_cost),
    }));
    const body = { supplier_id: Number(supplier), warehouse_id: Number(wh), items, notes: notes || null, expected_date: expected || null };
    const po = await m.run(() =>
      creating ? api<PurchaseOrder>("/purchase-orders", { method: "POST", body }) : api<PurchaseOrder>(`/purchase-orders/${order!.id}`, { method: "PUT", body }),
    );
    if (po) {
      toast(creating ? `${po.po_number} created as draft` : `${po.po_number} saved`);
      onSaved(po);
      onClose();
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={creating ? "New purchase order" : `Edit ${order?.po_number}`}
      width="max-w-3xl"
      footer={
        <>
          <span className="mr-auto self-center text-[13px] text-ink-3">
            Total <span className="num font-semibold text-ink">{money(total, { cents: true })}</span>
          </span>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="po-form" busy={m.busy}>
            {creating ? "Create draft" : "Save"}
          </Button>
        </>
      }
    >
      <form id="po-form" onSubmit={submit} className="space-y-4" noValidate>
        <InlineError message={m.error ?? (touched ? formError : null)} />
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Supplier">
            {(id) => (
              <Select id={id} value={supplier} onChange={(e) => setSupplier(e.target.value)}>
                <option value="">Choose supplier</option>
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Deliver to">
            {(id) => (
              <Select id={id} value={wh} onChange={(e) => setWh(e.target.value)}>
                <option value="">Choose location</option>
                {warehouses.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.code} · {w.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Expected delivery" hint="Blank uses supplier lead time">
            {(id) => <Input id={id} type="date" value={expected} onChange={(e) => setExpected(e.target.value)} />}
          </Field>
        </div>
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <p className="text-[12px] font-medium text-ink-2">Lines</p>
            <Button size="sm" type="button" icon={<Plus className="size-3.5" />} onClick={() => setLines((l) => [...l, { product_id: "", quantity_ordered: "", unit_cost: "" }])}>
              Add line
            </Button>
          </div>
          <div className="space-y-2">
            {lines.map((l, i) => (
              <div key={i}>
                <div className="grid grid-cols-[1fr_96px_110px_32px] items-center gap-2">
                  <Select
                    aria-label={`Line ${i + 1} product`}
                    value={l.product_id}
                    onChange={(e) => {
                      const p = all.find((x) => String(x.id) === e.target.value);
                      setLine(i, { product_id: e.target.value, unit_cost: p ? String(p.purchase_price) : l.unit_cost });
                    }}
                  >
                    <option value="">Choose product</option>
                    {forSupplier.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.sku} · {p.name}
                      </option>
                    ))}
                  </Select>
                  <Input aria-label={`Line ${i + 1} quantity`} type="number" min="1" placeholder="Qty" value={l.quantity_ordered} onChange={(e) => setLine(i, { quantity_ordered: e.target.value })} className="num" />
                  <Input aria-label={`Line ${i + 1} unit cost`} type="number" min="0" step="0.01" placeholder="Unit cost" value={l.unit_cost} onChange={(e) => setLine(i, { unit_cost: e.target.value })} className="num" />
                  <IconButton label={`Remove line ${i + 1}`} type="button" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
                    <Trash2 className="size-4" />
                  </IconButton>
                </div>
                {touched && lineErrors[i] && <p className="mt-1 text-[12px] text-crit-ink">{lineErrors[i]}</p>}
              </div>
            ))}
          </div>
        </div>
        <Field label="Notes">{(id) => <Textarea id={id} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} />}</Field>
      </form>
    </Modal>
  );
}

export function ReceiveModal({ open, onClose, order, onDone }: { open: boolean; onClose: () => void; order: PurchaseOrder | null; onDone: (po: PurchaseOrder) => void }) {
  const toast = useToast();
  const [qty, setQty] = useState<Record<number, string>>({});
  const m = useMutation();
  useResetOn(open && order ? `open:${order.id}` : "closed", () => {
    if (!open || !order) return;
    setQty(Object.fromEntries(order.items.map((i) => [i.id, String(i.quantity_ordered - i.quantity_received)])));
    m.setError(null);
  });
  if (!order) return null;
  const errs = order.items.map((i) => {
    const v = Number(qty[i.id] ?? 0);
    const out = i.quantity_ordered - i.quantity_received;
    return !Number.isInteger(v) || v < 0 ? "Whole number" : v > out ? `Max ${out}` : null;
  });
  const totalNow = order.items.reduce((s, i) => s + (Number(qty[i.id]) || 0), 0);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (errs.some(Boolean) || totalNow === 0) return;
    const quantities = Object.fromEntries(order.items.map((i) => [i.id, Number(qty[i.id] || 0)]));
    const po = await m.run(() => api<PurchaseOrder>(`/purchase-orders/${order.id}/receive`, { method: "POST", body: { quantities } }));
    if (po) {
      toast(po.status === "received" ? `${po.po_number} fully received, stock updated` : `${num(totalNow)} units received on ${po.po_number}`);
      onDone(po);
      onClose();
    }
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Receive ${order.po_number}`}
      description={`Into ${order.warehouse_name}. Each line creates a purchase-receipt stock movement.`}
      width="max-w-xl"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="receive-form" busy={m.busy} disabled={totalNow === 0 || errs.some(Boolean)}>
            Receive {num(totalNow)} units
          </Button>
        </>
      }
    >
      <form id="receive-form" onSubmit={submit} className="space-y-3" noValidate>
        <InlineError message={m.error} />
        {order.items.map((i, k) => (
          <div key={i.id} className="grid grid-cols-[1fr_110px] items-center gap-3">
            <div className="min-w-0">
              <p className="truncate text-[13px] font-medium">{i.product_name}</p>
              <p className="num text-[12px] text-ink-3">
                {i.sku} · ordered {num(i.quantity_ordered)} · received {num(i.quantity_received)}
              </p>
            </div>
            <div>
              <Input aria-label={`Receive ${i.product_name}`} type="number" min="0" value={qty[i.id] ?? ""} onChange={(e) => setQty((q) => ({ ...q, [i.id]: e.target.value }))} className="num" />
              {errs[k] && <p className="mt-0.5 text-[11.5px] text-crit-ink">{errs[k]}</p>}
            </div>
          </div>
        ))}
      </form>
    </Modal>
  );
}
