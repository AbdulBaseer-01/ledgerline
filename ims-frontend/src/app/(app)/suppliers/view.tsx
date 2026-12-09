"use client";

import { Mail, Pencil, Phone, Plus, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  Button,
  Checkbox,
  cx,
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
  Table,
  Td,
  Textarea,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { date, money, num, pct } from "@/lib/format";
import { useApi, useDebounced, useMutation, useResetOn } from "@/lib/hooks";
import type { PurchaseOrder, Supplier } from "@/lib/types";
import { POStatusBadge } from "../purchase-orders/view";

interface Detail {
  supplier: Supplier;
  products: { id: number; sku: string; name: string; purchase_price: number; is_active: boolean }[];
  purchase_orders: PurchaseOrder[];
  stats: { orders: number; received: number; on_time_rate: number | null };
}

export default function SuppliersView() {
  usePageTitle("Suppliers");
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const toast = useToast();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const { data, error, loading, reload } = useApi<Supplier[]>("/suppliers", { q: dq });
  const [editing, setEditing] = useState<Supplier | null | undefined>(undefined);
  const [removing, setRemoving] = useState<Supplier | null>(null);
  const [version, setVersion] = useState(0);
  const m = useMutation();

  const selectedId = params.get("id") ?? (data?.[0] ? String(data[0].id) : null);
  const select = (id: number) => {
    const next = new URLSearchParams(params.toString());
    next.set("id", String(id));
    router.replace(`${pathname}?${next}`, { scroll: false });
  };

  const remove = async () => {
    if (!removing) return;
    const r = await m.run(() => api(`/suppliers/${removing.id}`, { method: "DELETE" }));
    if (r !== undefined) {
      toast(`${removing.name} deleted`);
      setRemoving(null);
      router.replace(pathname, { scroll: false });
      reload();
    }
  };

  return (
    <>
      <PageHeader
        title="Suppliers"
        description="Who you buy from, their lead times and how reliably they deliver."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEditing(null)}>
            New supplier
          </Button>
        }
      />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="min-w-0 self-start rounded-lg border border-line bg-surface">
          <div className="border-b border-line p-3">
            <div className="relative">
              <Search className="pointer-events-none absolute top-2.5 left-2.5 size-3.5 text-ink-3" aria-hidden />
              <Input aria-label="Search suppliers" placeholder="Search supplier or contact" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
            </div>
          </div>
          {error ? (
            <ErrorState message={error} onRetry={reload} />
          ) : !data ? (
            <LoadingBlock rows={6} className="p-4" />
          ) : data.length === 0 ? (
            <EmptyState title="No suppliers" message={dq ? "Nothing matches that search." : "Add a supplier to start ordering."} />
          ) : (
            <div className={cx(loading && "opacity-60")}>
              <Table>
                <thead>
                  <tr>
                    <Th>Supplier</Th>
                    <Th align="right">Lead time</Th>
                    <Th align="right">Products</Th>
                    <Th align="right">Open POs</Th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((s) => {
                    const active = String(s.id) === selectedId;
                    return (
                      <tr key={s.id} className={cx("cursor-pointer", active ? "bg-accent-soft" : "hover:bg-paper")} onClick={() => select(s.id)}>
                        <Td>
                          <button
                            type="button"
                            aria-current={active ? "true" : undefined}
                            className="text-left font-medium hover:underline"
                            onClick={(e) => {
                              e.stopPropagation();
                              select(s.id);
                            }}
                          >
                            {s.name}
                          </button>
                          <span className="block text-[11.5px] text-ink-3">
                            {s.contact_name ?? "No contact"}
                            {!s.is_active && " · Inactive"}
                          </span>
                        </Td>
                        <Td align="right" className="num">
                          {s.lead_time_days} d
                        </Td>
                        <Td align="right" className="num">
                          {s.product_count}
                        </Td>
                        <Td align="right" className="num">
                          {s.open_po_count || "—"}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </div>
          )}
        </div>
        {selectedId && <SupplierDetail id={Number(selectedId)} version={version} onEdit={setEditing} onDelete={setRemoving} />}
      </div>

      <SupplierFormModal
        open={editing !== undefined}
        supplier={editing ?? null}
        onClose={() => setEditing(undefined)}
        onSaved={(s) => {
          setEditing(undefined);
          reload();
          setVersion((v) => v + 1);
          select(s.id);
        }}
      />
      <Modal
        open={!!removing}
        onClose={() => {
          setRemoving(null);
          m.setError(null);
        }}
        title={`Delete ${removing?.name ?? "supplier"}?`}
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
          Suppliers with purchase orders cannot be deleted, to keep the purchasing history intact; mark them inactive instead. Products from this supplier will
          have no supplier until you assign one.
        </p>
        <InlineError message={m.error} />
      </Modal>
    </>
  );
}

function SupplierDetail({ id, version, onEdit, onDelete }: { id: number; version: number; onEdit: (s: Supplier) => void; onDelete: (s: Supplier) => void }) {
  const { data, error, reload } = useApi<Detail>(`/suppliers/${id}`, { v: version });
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data || data.supplier.id !== id)
    return (
      <Panel>
        <LoadingBlock rows={10} />
      </Panel>
    );
  const s = data.supplier;
  const open = data.purchase_orders.filter((o) => !["received", "cancelled"].includes(o.status));
  return (
    <div className="space-y-4">
      <Panel
        title={
          <span className="flex flex-wrap items-center gap-2 text-[15px]">
            {s.name}
            {!s.is_active && <Badge>Inactive</Badge>}
            <DemoTag origin={s.data_origin} />
          </span>
        }
        subtitle={s.address ?? undefined}
        actions={
          <>
            <IconButton label={`Edit ${s.name}`} onClick={() => onEdit(s)}>
              <Pencil className="size-4" />
            </IconButton>
            <IconButton label={`Delete ${s.name}`} onClick={() => onDelete(s)}>
              <Trash2 className="size-4" />
            </IconButton>
          </>
        }
      >
        <div className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
          <Stat label="Lead time" value={`${s.lead_time_days} days`} />
          <Stat label="On-time delivery" value={data.stats.on_time_rate === null ? "—" : pct(data.stats.on_time_rate, 0)} sub={`${data.stats.received} received orders`} />
          <Stat label="Open orders" value={num(open.length)} sub={money(open.reduce((a, o) => a + o.total_cost, 0))} />
          <Stat label="Purchased to date" value={money(s.total_purchased)} sub="Value of received stock" />
        </div>
        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 border-t border-line pt-3 text-[13px] text-ink-2">
          <span>{s.contact_name ?? "No contact person"}</span>
          {s.email && (
            <a href={`mailto:${s.email}`} className="inline-flex items-center gap-1 hover:text-ink hover:underline">
              <Mail className="size-3.5" aria-hidden /> {s.email}
            </a>
          )}
          {s.phone && (
            <a href={`tel:${s.phone}`} className="inline-flex items-center gap-1 hover:text-ink hover:underline">
              <Phone className="size-3.5" aria-hidden /> {s.phone}
            </a>
          )}
        </div>
        {s.notes && <p className="mt-2 text-[12.5px] text-ink-3">{s.notes}</p>}
      </Panel>

      <Panel
        title="Purchase orders"
        actions={
          <Link href={`/purchase-orders?supplier=${s.id}`} className="text-[12.5px] font-medium text-accent hover:underline">
            Open in purchase orders
          </Link>
        }
        bodyClassName="p-0"
      >
        {data.purchase_orders.length === 0 ? (
          <EmptyState title="No orders yet" />
        ) : (
          <Table className="max-h-[320px] overflow-y-auto">
            <thead>
              <tr>
                <Th>Order</Th>
                <Th>Deliver to</Th>
                <Th>Expected</Th>
                <Th>Received</Th>
                <Th align="right">Total</Th>
                <Th>Status</Th>
              </tr>
            </thead>
            <tbody>
              {data.purchase_orders.map((o) => {
                const late = o.received_date && o.expected_date && o.received_date > o.expected_date;
                return (
                  <tr key={o.id} className="hover:bg-paper">
                    <Td>
                      <Link href={`/purchase-orders?id=${o.id}`} className="mono font-medium hover:underline">
                        {o.po_number}
                      </Link>
                    </Td>
                    <Td className="text-ink-2">{o.warehouse_name}</Td>
                    <Td className="num whitespace-nowrap">{date(o.expected_date, "long")}</Td>
                    <Td className={cx("num whitespace-nowrap", late && "text-crit-ink")}>
                      {o.received_date ? date(o.received_date, "long") : "—"}
                      {late && <span className="block text-[11px]">Late</span>}
                    </Td>
                    <Td align="right" className="num">
                      {money(o.total_cost)}
                    </Td>
                    <Td>
                      <POStatusBadge status={o.status} />
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
      </Panel>

      <Panel title={`Products supplied (${data.products.length})`} bodyClassName="p-0">
        {data.products.length === 0 ? (
          <EmptyState title="No products" message="Assign this supplier on a product to order it from here." />
        ) : (
          <Table className="max-h-[320px] overflow-y-auto">
            <thead>
              <tr>
                <Th>Product</Th>
                <Th>SKU</Th>
                <Th align="right">Unit cost</Th>
              </tr>
            </thead>
            <tbody>
              {data.products.map((p) => (
                <tr key={p.id} className={cx("hover:bg-paper", !p.is_active && "opacity-60")}>
                  <Td>
                    <Link href={`/products/${p.id}`} className="font-medium hover:underline">
                      {p.name}
                    </Link>
                    {!p.is_active && <span className="ml-1.5 text-[11.5px] text-ink-3">Archived</span>}
                  </Td>
                  <Td className="mono text-ink-2">{p.sku}</Td>
                  <Td align="right" className="num">
                    {money(p.purchase_price, { cents: true })}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div>
      <p className="text-[12px] text-ink-3">{label}</p>
      <p className="num mt-0.5 text-[17px] font-semibold">{value}</p>
      {sub && <p className="num text-[12px] text-ink-3">{sub}</p>}
    </div>
  );
}

type Draft = { name: string; contact_name: string; email: string; phone: string; address: string; lead_time_days: string; notes: string; is_active: boolean };

function SupplierFormModal({ open, supplier, onClose, onSaved }: { open: boolean; supplier: Supplier | null; onClose: () => void; onSaved: (s: Supplier) => void }) {
  const toast = useToast();
  const m = useMutation();
  const [d, setD] = useState<Draft>(blank());
  const [errors, setErrors] = useState<Record<string, string>>({});
  useResetOn(open ? `open:${supplier?.id ?? "new"}` : "closed", () => {
    if (!open) return;
    setD(
      supplier
        ? {
            name: supplier.name,
            contact_name: supplier.contact_name ?? "",
            email: supplier.email ?? "",
            phone: supplier.phone ?? "",
            address: supplier.address ?? "",
            lead_time_days: String(supplier.lead_time_days),
            notes: supplier.notes ?? "",
            is_active: supplier.is_active,
          }
        : blank(),
    );
    setErrors({});
    m.setError(null);
  });
  const set = (k: keyof Draft) => (v: string | boolean) => setD((x) => ({ ...x, [k]: v }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const err: Record<string, string> = {};
    if (!d.name.trim()) err.name = "Name is required";
    const lt = Number(d.lead_time_days);
    if (d.lead_time_days === "" || !Number.isInteger(lt) || lt < 0 || lt > 365) err.lead_time_days = "Whole number of days, 0–365";
    if (d.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(d.email)) err.email = "Enter a valid email address";
    setErrors(err);
    if (Object.keys(err).length) return;
    const body = {
      name: d.name.trim(),
      contact_name: d.contact_name.trim() || null,
      email: d.email.trim() || null,
      phone: d.phone.trim() || null,
      address: d.address.trim() || null,
      lead_time_days: lt,
      notes: d.notes.trim() || null,
      is_active: d.is_active,
    };
    const r = await m.run(() => api<Supplier>(supplier ? `/suppliers/${supplier.id}` : "/suppliers", { method: supplier ? "PUT" : "POST", body }));
    if (r) {
      toast(supplier ? "Supplier updated" : `${r.name} added`);
      onSaved(r);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={supplier ? `Edit ${supplier.name}` : "New supplier"}
      width="max-w-xl"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="supplier-form" busy={m.busy}>
            {supplier ? "Save changes" : "Add supplier"}
          </Button>
        </>
      }
    >
      <form id="supplier-form" onSubmit={submit} noValidate className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Field label="Name" error={errors.name}>
            {(id) => <Input id={id} value={d.name} onChange={(e) => set("name")(e.target.value)} autoFocus />}
          </Field>
        </div>
        <Field label="Contact person">{(id) => <Input id={id} value={d.contact_name} onChange={(e) => set("contact_name")(e.target.value)} />}</Field>
        <Field label="Lead time (days)" error={errors.lead_time_days} hint="Order to delivery">
          {(id) => <Input id={id} type="number" min={0} max={365} value={d.lead_time_days} onChange={(e) => set("lead_time_days")(e.target.value)} />}
        </Field>
        <Field label="Email" error={errors.email}>
          {(id) => <Input id={id} type="email" value={d.email} onChange={(e) => set("email")(e.target.value)} />}
        </Field>
        <Field label="Phone">{(id) => <Input id={id} type="tel" value={d.phone} onChange={(e) => set("phone")(e.target.value)} />}</Field>
        <div className="sm:col-span-2">
          <Field label="Address">{(id) => <Input id={id} value={d.address} onChange={(e) => set("address")(e.target.value)} />}</Field>
        </div>
        <div className="sm:col-span-2">
          <Field label="Notes">{(id) => <Textarea id={id} rows={2} value={d.notes} onChange={(e) => set("notes")(e.target.value)} />}</Field>
        </div>
        <div className="sm:col-span-2">
          <Checkbox label="Active" hint="Inactive suppliers keep their history but are hidden from new orders" checked={d.is_active} onChange={set("is_active")} />
        </div>
      </form>
      <InlineError message={m.error} />
    </Modal>
  );
}

function blank(): Draft {
  return { name: "", contact_name: "", email: "", phone: "", address: "", lead_time_days: "7", notes: "", is_active: true };
}
