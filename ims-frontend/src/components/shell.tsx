"use client";

import {
  Bell,
  Boxes,
  BrainCircuit,
  CalendarDays,
  CalendarRange,
  ChartColumn,
  ChartLine,
  ChevronsLeft,
  ChevronsRight,
  ClipboardList,
  Database,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Package,
  PackageSearch,
  RefreshCcw,
  Settings as SettingsIcon,
  TrendingUp,
  Truck,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { date, dateTime } from "@/lib/format";
import { useApi, useResetOn } from "@/lib/hooks";
import type { Notification } from "@/lib/types";
import { useApp } from "./app-context";
import { cx, IconButton } from "./ui";

const NAV = [
  { group: null, items: [{ href: "/", label: "Dashboard", icon: LayoutDashboard }] },
  {
    group: "Operations",
    items: [
      { href: "/inventory", label: "Inventory", icon: Boxes },
      { href: "/products", label: "Products", icon: Package },
      { href: "/purchase-orders", label: "Purchase orders", icon: ClipboardList },
      { href: "/suppliers", label: "Suppliers", icon: Truck },
    ],
  },
  {
    group: "Planning",
    items: [
      { href: "/forecasting", label: "Forecasting centre", icon: TrendingUp },
      { href: "/replenishment", label: "Replenishment", icon: RefreshCcw },
      { href: "/analytics", label: "Analytics", icon: ChartColumn },
    ],
  },
  {
    group: "Forecast intelligence",
    items: [
      { href: "/super-model", label: "Super Model", icon: Layers },
      { href: "/intelligence/seasonal", label: "Seasonal", icon: CalendarRange },
      { href: "/intelligence/trend", label: "Sales trend", icon: ChartLine },
      { href: "/intelligence/product", label: "Product demand", icon: PackageSearch },
    ],
  },
  {
    group: "System",
    items: [
      { href: "/models", label: "Model registry", icon: BrainCircuit },
      { href: "/datasets", label: "Datasets", icon: Database },
      { href: "/settings", label: "Settings", icon: SettingsIcon },
    ],
  },
];

function isActive(path: string, href: string) {
  return href === "/" ? path === "/" : path === href || path.startsWith(href + "/");
}

function Logo({ collapsed }: { collapsed: boolean }) {
  return (
    <div className="flex h-14 items-center gap-2.5 px-4">
      <svg viewBox="0 0 24 24" className="size-6 shrink-0" aria-hidden>
        <rect x="2" y="2" width="20" height="20" rx="4" fill="#257de0" />
        <path d="M7 16.5h10M7 12.5h6M7 8.5h3" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
      </svg>
      {!collapsed && <span className="text-[15px] font-semibold tracking-[-0.01em] text-white">Ledgerline</span>}
    </div>
  );
}

function SideNav({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex-1 overflow-y-auto px-2 pb-4">
      {NAV.map((g, gi) => (
        <div key={gi} className="mt-3">
          {g.group && !collapsed && (
            <p className="px-2.5 pb-1 text-[10.5px] font-semibold tracking-[0.08em] text-[#7d818b] uppercase">{g.group}</p>
          )}
          {g.group && collapsed && <div className="mx-3 mb-2 border-t border-nav-2" />}
          <ul className="space-y-0.5">
            {g.items.map((it) => {
              const active = isActive(path, it.href);
              return (
                <li key={it.href}>
                  <Link
                    href={it.href}
                    onClick={onNavigate}
                    title={collapsed ? it.label : undefined}
                    aria-current={active ? "page" : undefined}
                    className={cx(
                      "flex h-8.5 items-center gap-2.5 rounded-md px-2.5 text-[13px] transition-colors",
                      active ? "bg-nav-2 text-white" : "text-nav-ink hover:bg-nav-2/60 hover:text-white",
                      collapsed && "justify-center px-0",
                    )}
                  >
                    <it.icon className={cx("size-4 shrink-0", active ? "text-[#6aabf1]" : "")} aria-hidden />
                    {!collapsed && <span className="truncate">{it.label}</span>}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function Notifications() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [tick, setTick] = useState(0);
  const { data, reload } = useApi<{ items: Notification[]; unread: number }>("/notifications", { limit: 30, t: tick });
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const id = setInterval(() => setTick((t) => t + 1), 60000);
    return () => clearInterval(id);
  }, []);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  useLayoutEffect(() => () => setOpen(false), []);

  const openItem = async (n: Notification) => {
    if (!n.is_read) await api(`/notifications/${n.id}/read`, { method: "POST" }).catch(() => {});
    setOpen(false);
    reload();
    if (n.link) router.push(n.link);
  };
  const unread = data?.unread ?? 0;
  const tone: Record<string, string> = { critical: "bg-crit", warning: "bg-warn", success: "bg-good", info: "bg-accent" };
  return (
    <div className="relative" ref={ref}>
      <IconButton label={`Notifications${unread ? `, ${unread} unread` : ""}`} onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Bell className="size-4" />
        {unread > 0 && (
          <span className="num absolute top-0.5 right-0.5 min-w-4 rounded-full bg-crit px-1 text-[10px] leading-4 font-semibold text-white">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </IconButton>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-[min(380px,calc(100vw-1.5rem))] overflow-hidden rounded-lg border border-line bg-surface shadow-[0_12px_40px_-12px_rgb(0_0_0/0.25)]">
          <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
            <p className="text-[13px] font-semibold">Notifications</p>
            {unread > 0 && (
              <button
                className="text-[12px] font-medium text-accent hover:underline"
                onClick={async () => {
                  await api("/notifications/read-all", { method: "POST" });
                  reload();
                }}
              >
                Mark all read
              </button>
            )}
          </div>
          <ul className="max-h-[420px] overflow-y-auto">
            {(data?.items ?? []).length === 0 && <li className="px-4 py-8 text-center text-[13px] text-ink-3">No notifications</li>}
            {data?.items.map((n) => (
              <li key={n.id}>
                <button
                  onClick={() => openItem(n)}
                  className={cx("flex w-full gap-2.5 border-b border-line/70 px-3.5 py-2.5 text-left hover:bg-paper", !n.is_read && "bg-accent-soft/40")}
                >
                  <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", tone[n.severity] ?? "bg-ink-3")} aria-hidden />
                  <span className="min-w-0">
                    <span className={cx("block text-[13px]", !n.is_read ? "font-semibold" : "font-medium")}>{n.title}</span>
                    <span className="mt-0.5 line-clamp-2 block text-[12px] text-ink-3">{n.message}</span>
                    <span className="mt-0.5 block text-[11px] text-ink-3">{dateTime(n.created_at)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const { user, settings, logout } = useApp();
  // the shell renders only in the browser (AppProvider gates on it), so localStorage is available here
  const [collapsed, setCollapsed] = useState(() => window.localStorage.getItem("ledgerline.sidebar") === "collapsed");
  const [mobileOpen, setMobileOpen] = useState(false);
  const path = usePathname();
  useResetOn(path, () => setMobileOpen(false));

  const toggle = () => {
    setCollapsed((c) => {
      window.localStorage.setItem("ledgerline.sidebar", c ? "expanded" : "collapsed");
      return !c;
    });
  };

  return (
    <div className="flex min-h-screen">
      {/* desktop sidebar */}
      <aside
        className={cx(
          "sticky top-0 hidden h-screen shrink-0 flex-col bg-nav transition-[width] duration-150 lg:flex",
          collapsed ? "w-[60px]" : "w-[228px]",
        )}
      >
        <Logo collapsed={collapsed} />
        <SideNav collapsed={collapsed} />
        <div className="border-t border-nav-2 p-2">
          <button
            onClick={toggle}
            className={cx(
              "flex h-8 w-full items-center gap-2.5 rounded-md px-2.5 text-[12.5px] text-nav-ink hover:bg-nav-2/60 hover:text-white",
              collapsed && "justify-center px-0",
            )}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronsRight className="size-4" /> : <ChevronsLeft className="size-4" />}
            {!collapsed && "Collapse"}
          </button>
        </div>
      </aside>

      {/* mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setMobileOpen(false)} aria-hidden />
          <aside className="absolute inset-y-0 left-0 flex w-[248px] flex-col bg-nav">
            <div className="flex items-center justify-between pr-2">
              <Logo collapsed={false} />
              <IconButton label="Close menu" onClick={() => setMobileOpen(false)} className="text-nav-ink hover:bg-nav-2">
                <X className="size-4" />
              </IconButton>
            </div>
            <SideNav collapsed={false} onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-paper/95 px-4 backdrop-blur-[2px] lg:px-6">
          <IconButton label="Open menu" onClick={() => setMobileOpen(true)} className="lg:hidden">
            <Menu className="size-4" />
          </IconButton>
          <p className="truncate text-[13px] font-medium text-ink-2">{settings.business_name}</p>
          <div
            className="ml-auto hidden items-center gap-1.5 rounded-md border border-line bg-surface px-2 py-1 text-[12px] text-ink-2 sm:flex"
            title="Forecasts start at the business date. The demo runs on the dataset's timeline: the day after the last real observation."
          >
            <CalendarDays className="size-3.5 text-ink-3" aria-hidden />
            Business date <span className="num font-medium text-ink">{date(settings.business_date, "long")}</span>
          </div>
          <div className="ml-auto flex items-center gap-1 sm:ml-0">
            <Notifications />
            <div className="ml-1 hidden items-center gap-2 border-l border-line pl-3 md:flex">
              <span className="flex size-7 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-white" aria-hidden>
                {user.full_name
                  .split(" ")
                  .map((p) => p[0])
                  .slice(0, 2)
                  .join("")}
              </span>
              <span className="text-[12.5px] text-ink-2">{user.full_name}</span>
            </div>
            <IconButton label="Sign out" onClick={logout}>
              <LogOut className="size-4" />
            </IconButton>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5 lg:px-6 lg:py-6">{children}</main>
      </div>
    </div>
  );
}
