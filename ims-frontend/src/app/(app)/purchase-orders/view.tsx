"use client";

import { Check, PackageCheck, Pencil, Plus, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useApp } from "@/components/app-context";
import { PurchaseOrderModal, ReceiveModal, useRefData } from "@/components/forms";
import { usePageTitle } from "@/components/page-title";
import {
  Badge,
  Button,
  cx,
  DemoTag,
  EmptyState,
  ErrorState,
  InlineError,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  Pagination,
  Select,
  Table,
  Tabs,
  Td,
  Th,
  useToast,
} from "@/components/ui";
import { api } from "@/lib/api";
import { date, dateTime, money, num } from "@/lib/format";
import { useApi, useDebounced, useMutation, usePage } from "@/lib/hooks";
import type { POStatus, PurchaseOrder } from "@/lib/types";

interface ListResponse {
  items: PurchaseOrder[];
  total: number;
  page: number;
  page_size: number;
  status_counts: Record<POStatus, number>;
}

const FLOW: POStatus[] = ["draft", "pending", "approved", "ordered", "received"];
const LABEL: Record<POStatus, string> = {
  draft: "Draft",
  pending: "Pending approval",
  approved: "Approved",
  ordered: "Ordered",
  received: "Received",
  cancelled: "Cancelled",
};
const TONE: Record<POStatus, "neutral" | "accent" | "good" | "warn" | "crit" | "info"> = {
  draft: "neutral",
  pending: "warn",
  approved: "info",
  ordered: "accent",
  received: "good",
  cancelled: "crit",
};
const ACTION: Partial<Record<POStatus, string>> = {
  pending: "Submit for approval",
  approved: "Approve",
  ordered: "Mark as ordered",
  draft: "Return to draft",
};

export function POStatusBadge({ status }: { status: POStatus }) {
  return <Badge tone={TONE[status]}>{LABEL[status]}</Badge>;
}

export default function PurchaseOrdersView() {
  usePageTitle("Purchase orders");
  const { settings } = useApp();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { suppliers, warehouses } = useRefData();
  const [tab, setTab] = useState<"open" | POStatus | "all">("open");
  const [q, setQ] = useState("");
  const [supplier, setSupplier] = useState(params.get("supplier") ?? "");
  const [location, setLocation] = useState("");
  const [creating, setCreating] = useState(false);
  const dq = useDebounced(q);
  const [page, setPage] = usePage([tab, dq, supplier, location]);

  const status = tab === "open" ? "draft,pending,approved,ordered" : tab === "all" ? "" : tab;
  const { data, error, loading, reload } = useApi<ListResponse>("/purchase-orders", {
    status,
    q: dq,
    supplier_id: supplier,
    warehouse_id: location,
    page,
    page_size: 25,
  });

  const openId = params.get("id");
  const setOpenId = (id: number | null) => {
    const next = new URLSearchParams(params.toString());
    if (id === null) next.delete("id");
    else next.set("id", String(id));
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  };

  const c = data?.status_counts;
  const openCount = c ? c.draft + c.pending + c.approved + c.ordered : undefined;

  return (
    <>
      <PageHeader
        title="Purchase orders"
        description="Orders to suppliers, from draft through approval to receipt. Receiving adds stock through the ledger."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setCreating(true)}>
            New purchase order
          </Button>
        }
      />
      <div className="rounded-lg border border-line bg-surface">
        <div className="px-3 pt-1">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { value: "open", label: "Open", count: openCount },
              ...(["draft", "pending", "approved", "ordered", "received", "cancelled"] as POStatus[]).map((s) => ({ value: s, label: LABEL[s], count: c?.[s] })),
              { value: "all", label: "All" },
            ]}
          />
        </div>
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative w-full sm:w-60">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 size-3.5 text-ink-3" aria-hidden />
            <Input aria-label="Search orders" placeholder="PO number or supplier" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
          </div>
          <Select aria-label="Supplier" value={supplier} onChange={(e) => setSupplier(e.target.value)} className="w-48">
            <option value="">All suppliers</option>
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
          <Select aria-label="Delivery location" value={location} onChange={(e) => setLocation(e.target.value)} className="w-44">
            <option value="">All locations</option>
            {warehouses.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </Select>
        </div>
        {error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !data ? (
          <LoadingBlock rows={10} className="p-4" />
        ) : data.items.length === 0 ? (
          <EmptyState
            title="No purchase orders here"
            message={tab === "open" ? "Create one, or generate orders from the replenishment recommendations." : "Nothing matches these filters."}
            action={
              <Link href="/replenishment?actionable=1" className="text-[13px] font-medium text-accent hover:underline">
                Go to replenishment
              </Link>
            }
          />
        ) : (
          <div className={cx(loading && "opacity-60")}>
            <Table>
              <thead>
                <tr>
                  <Th>Order</Th>
                  <Th>Supplier</Th>
                  <Th>Deliver to</Th>
                  <Th>Ordered</Th>
                  <Th>Expected</Th>
                  <Th align="right">Lines</Th>
                  <Th align="right">Units</Th>
                  <Th align="right">Total</Th>
                  <Th>Status</Th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((o) => {
                  const received = o.items.reduce((a, i) => a + i.quantity_received, 0);
                  const late = o.expected_date && ["approved", "ordered"].includes(o.status) && o.expected_date < settings.business_date;
                  return (
                    <tr key={o.id} className="cursor-pointer hover:bg-paper" onClick={() => setOpenId(o.id)}>
                      <Td>
                        <button
                          type="button"
                          className="mono font-medium hover:underline"
                          onClick={(e) => {
                            e.stopPropagation();
                            setOpenId(o.id);
                          }}
                        >
                          {o.po_number}
                        </button>
                        {o.source === "recommendation" && <span className="block text-[11.5px] text-ink-3">From recommendations</span>}
                      </Td>
                      <Td className="text-ink-2">{o.supplier_name}</Td>
                      <Td className="text-ink-2">{o.warehouse_name}</Td>
                      <Td className="num whitespace-nowrap">{date(o.order_date, "long")}</Td>
                      <Td className={cx("num whitespace-nowrap", late ? "font-medium text-crit-ink" : "text-ink-2")}>{date(o.expected_date, "long")}</Td>
                      <Td align="right" className="num">
                        {o.items.length}
                      </Td>
                      <Td align="right" className="num">
                        {num(o.total_units)}
                        {received > 0 && received < o.total_units && <span className="block text-[11.5px] text-ink-3">{num(received)} received</span>}
                      </Td>
                      <Td align="right" className="num font-medium">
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
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </div>

      <PurchaseOrderModal
        open={creating}
        onClose={() => setCreating(false)}
        onSaved={(po) => {
          setCreating(false);
          reload();
          setOpenId(po.id);
        }}
      />
      <OrderDetail id={openId ? Number(openId) : null} onClose={() => setOpenId(null)} onChanged={reload} />
    </>
  );
}

function OrderDetail({ id, onClose, onChanged }: { id: number | null; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const [version, setVersion] = useState(0);
  const { data: po, error, reload } = useApi<PurchaseOrder>(id ? `/purchase-orders/${id}` : null, { v: version });
  const [editing, setEditing] = useState(false);
  const [receiving, setReceiving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const m = useMutation();
  const refresh = () => {
    setVersion((v) => v + 1);
    onChanged();
  };

  const transition = async (status: string) => {
    const r = await m.run(() => api<PurchaseOrder>(`/purchase-orders/${id}/status`, { method: "POST", body: { status } }));
    if (r) {
      toast(`${r.po_number} is now ${LABEL[r.status].toLowerCase()}`);
      refresh();
    }
  };
  const remove = async () => {
    const r = await m.run(() => api(`/purchase-orders/${id}`, { method: "DELETE" }));
    if (r !== undefined) {
      toast("Draft purchase order deleted");
      setConfirmDelete(false);
      onChanged();
      onClose();
    }
  };

  const show = id !== null && !editing && !receiving;
  const current = po && po.id === id ? po : undefined;
  const editable = current && ["draft", "pending"].includes(current.status);
  const step = current ? FLOW.indexOf(current.status) : -1;

  return (
    <>
      <Modal
        open={show}
        onClose={onClose}
        width="max-w-3xl"
        title={current ? current.po_number : "Purchase order"}
        description={current ? `${current.supplier_name} → ${current.warehouse_name}` : undefined}
        footer={
          current &&
          (current.status === "draft" || current.allowed_transitions.length > 0) && (
            <div className="flex w-full flex-wrap items-center gap-2">
              {current.status === "draft" && (
                <Button variant="ghost" icon={<Trash2 className="size-4" />} onClick={() => setConfirmDelete(true)}>
                  Delete
                </Button>
              )}
              {current.allowed_transitions.includes("cancelled") && (
                <Button variant="ghost" busy={m.busy} onClick={() => transition("cancelled")}>
                  Cancel order
                </Button>
              )}
              <div className="ml-auto flex flex-wrap gap-2">
                {editable && (
                  <Button icon={<Pencil className="size-4" />} onClick={() => setEditing(true)}>
                    Edit
                  </Button>
                )}
                {current.allowed_transitions
                  .filter((t) => t !== "cancelled" && t !== "received")
                  .map((t) => (
                    <Button key={t} variant={t === "draft" ? "secondary" : "primary"} busy={m.busy} icon={t === "draft" ? undefined : <Check className="size-4" />} onClick={() => transition(t)}>
                      {ACTION[t as POStatus] ?? LABEL[t as POStatus]}
                    </Button>
                  ))}
                {current.allowed_transitions.includes("received") && (
                  <Button variant="primary" icon={<PackageCheck className="size-4" />} onClick={() => setReceiving(true)}>
                    Receive stock
                  </Button>
                )}
              </div>
            </div>
          )
        }
      >
        {error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !current ? (
          <LoadingBlock rows={6} />
        ) : (
          <div className="space-y-4">
            {current.status === "cancelled" ? (
              <p className="rounded-md border border-crit/30 bg-crit-soft px-3 py-2 text-[13px] text-crit-ink">This order was cancelled. It no longer counts as incoming stock.</p>
            ) : (
              <ol className="flex flex-wrap items-center gap-x-1 gap-y-2 text-[12.5px]" aria-label="Order progress">
                {FLOW.map((s, i) => (
                  <li key={s} className="flex items-center gap-1">
                    <span
                      className={cx(
                        "inline-flex items-center gap-1 rounded-full px-2 py-0.5",
                        i < step && "text-ink-2",
                        i === step && "bg-ink font-medium text-white",
                        i > step && "text-ink-3",
                      )}
                      aria-current={i === step ? "step" : undefined}
                    >
                      {i < step && <Check className="size-3" aria-hidden />}
                      {LABEL[s]}
                    </span>
                    {i < FLOW.length - 1 && <span className="h-px w-4 bg-line-strong" aria-hidden />}
                  </li>
                ))}
              </ol>
            )}
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] sm:grid-cols-4">
              <Info label="Order date" value={date(current.order_date, "long")} />
              <Info label="Expected" value={date(current.expected_date, "long")} />
              <Info label="Received" value={current.received_date ? date(current.received_date, "long") : "—"} />
              <Info label="Total" value={money(current.total_cost, { cents: true })} />
              <Info label="Source" value={current.source === "recommendation" ? "Replenishment" : current.source === "manual" ? "Manual" : current.source} />
              <Info label="Created" value={dateTime(current.created_at)} />
              <div className="col-span-2">
                <dt className="text-[12px] text-ink-3">Data</dt>
                <dd className="mt-0.5">{current.data_origin === "demo" ? <DemoTag origin="demo" /> : "Created in the app"}</dd>
              </div>
            </dl>
            {current.notes && <p className="rounded-md bg-paper px-3 py-2 text-[13px] text-ink-2">{current.notes}</p>}
            <div className="rounded-md border border-line">
              <Table>
                <thead>
                  <tr>
                    <Th>Product</Th>
                    <Th align="right">Ordered</Th>
                    <Th align="right">Received</Th>
                    <Th align="right">Unit cost</Th>
                    <Th align="right">Line total</Th>
                  </tr>
                </thead>
                <tbody>
                  {current.items.map((i) => (
                    <tr key={i.id}>
                      <Td>
                        <Link href={`/products/${i.product_id}`} className="font-medium hover:underline">
                          {i.product_name}
                        </Link>
                        <span className="mono block text-[11.5px] text-ink-3">{i.sku}</span>
                      </Td>
                      <Td align="right" className="num">
                        {num(i.quantity_ordered)}
                      </Td>
                      <Td align="right" className={cx("num", i.quantity_received >= i.quantity_ordered ? "text-good-ink" : i.quantity_received > 0 ? "text-warn-ink" : "text-ink-3")}>
                        {num(i.quantity_received)}
                      </Td>
                      <Td align="right" className="num text-ink-2">
                        {money(i.unit_cost, { cents: true })}
                      </Td>
                      <Td align="right" className="num font-medium">
                        {money(i.line_total, { cents: true })}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
            <InlineError message={m.error} />
          </div>
        )}
      </Modal>

      <PurchaseOrderModal
        open={editing}
        order={current}
        onClose={() => setEditing(false)}
        onSaved={() => {
          setEditing(false);
          refresh();
        }}
      />
      <ReceiveModal
        open={receiving}
        order={current ?? null}
        onClose={() => setReceiving(false)}
        onDone={() => {
          setReceiving(false);
          refresh();
        }}
      />
      <Modal
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title={`Delete ${current?.po_number ?? "order"}?`}
        footer={
          <>
            <Button onClick={() => setConfirmDelete(false)}>Keep it</Button>
            <Button variant="danger" busy={m.busy} onClick={remove}>
              Delete draft
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-2">Draft orders have not been sent to the supplier, so they can be removed completely.</p>
        <InlineError message={m.error} />
      </Modal>
    </>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-[12px] text-ink-3">{label}</dt>
      <dd className="num mt-0.5">{value}</dd>
    </div>
  );
}
