"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useRefData } from "@/components/forms";
import { Segmented, Select } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import type { PageOf, Product } from "@/lib/types";

export const HORIZONS = [7, 14, 30, 60, 90];

/** Product / location / horizon selection kept in the URL so views can be linked and reloaded. */
export function useScope(defaultHorizon = 30) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { warehouses } = useRefData();
  const products = useApi<PageOf<Product>>("/products", { page_size: 500, sort: "name" });
  const product = params.get("product") ?? "";
  const location = params.get("location") ?? "";
  const h = Number(params.get("horizon"));
  const horizon = HORIZONS.includes(h) ? h : defaultHorizon;
  const set = (key: string, value: string | number) => {
    const next = new URLSearchParams(params.toString());
    if (value === "" || value === null) next.delete(key);
    else next.set(key, String(value));
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  };
  const productName = products.data?.items.find((p) => String(p.id) === product)?.name;
  const locationName = warehouses.find((w) => String(w.id) === location)?.name;
  return {
    product,
    location,
    horizon,
    set,
    params,
    warehouses,
    products: products.data?.items ?? [],
    scope: `${productName ?? "All products"} · ${locationName ?? "all locations"}`,
    productName,
    locationName,
  };
}

export function ScopeFilters({
  s,
  showProduct = true,
  showHorizon = true,
  horizons = HORIZONS,
}: {
  s: ReturnType<typeof useScope>;
  showProduct?: boolean;
  showHorizon?: boolean;
  horizons?: number[];
}) {
  return (
    <div className="mb-4 flex flex-wrap items-center gap-2">
      {showProduct && (
        <Select aria-label="Product" value={s.product} onChange={(e) => s.set("product", e.target.value)} className="w-56">
          <option value="">All products</option>
          {s.products.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      )}
      <Select aria-label="Location" value={s.location} onChange={(e) => s.set("location", e.target.value)} className="w-44">
        <option value="">All locations</option>
        {s.warehouses.map((w) => (
          <option key={w.id} value={w.id}>
            {w.name}
          </option>
        ))}
      </Select>
      {showHorizon && (
        <Segmented label="Horizon" value={s.horizon} onChange={(v) => s.set("horizon", v)} options={horizons.map((h) => ({ value: h, label: `${h} days` }))} />
      )}
    </div>
  );
}
