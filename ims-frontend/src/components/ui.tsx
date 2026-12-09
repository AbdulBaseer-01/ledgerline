"use client";

import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Inbox,
  Layers,
  Loader2,
  RotateCw,
  X,
} from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import type { StockStatus } from "@/lib/types";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

/* ---------------- buttons ---------------- */
type Variant = "primary" | "secondary" | "ghost" | "danger";
const variants: Record<Variant, string> = {
  primary: "bg-accent text-white hover:bg-accent-hover border border-accent hover:border-accent-hover",
  secondary: "bg-surface text-ink border border-line-strong hover:bg-sunken",
  ghost: "text-ink-2 hover:bg-sunken hover:text-ink border border-transparent",
  danger: "bg-surface text-crit-ink border border-line-strong hover:bg-crit-soft hover:border-crit/40",
};

export function Button({
  variant = "secondary",
  size = "md",
  busy,
  icon,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; busy?: boolean; icon?: ReactNode }) {
  return (
    <button
      {...rest}
      disabled={disabled || busy}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors disabled:opacity-50 disabled:cursor-not-allowed",
        size === "sm" ? "h-7 px-2.5 text-[13px]" : "h-8.5 px-3 text-[13px]",
        variants[variant],
        className,
      )}
    >
      {busy ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export function IconButton({
  label,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      {...rest}
      aria-label={label}
      title={label}
      className={cx(
        "inline-flex size-8 items-center justify-center rounded-md text-ink-2 hover:bg-sunken hover:text-ink disabled:opacity-40",
        className,
      )}
    >
      {children}
    </button>
  );
}

/* ---------------- form controls ---------------- */
/** Controls are full width unless the caller passes its own width class. */
function control(className?: string) {
  const width = className && /(^|\s)(w-|min-w-|max-w-|flex-1)/.test(className) ? "" : "w-full";
  return cx(controlBase, width, className);
}
const controlBase =
  "h-8.5 rounded-md border border-line-strong bg-surface px-2.5 text-[13px] text-ink placeholder:text-ink-3 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/15 disabled:bg-sunken disabled:text-ink-3";

export function Input({ className, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...rest} className={control(className)} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...rest} className={control(cx("pr-7", className))}>
      {children}
    </select>
  );
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...rest} className={control(cx("h-auto min-h-16 py-1.5", className))} />;
}

export function Field({
  label,
  hint,
  error,
  children,
  className,
}: {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  children: (id: string) => ReactNode;
  className?: string;
}) {
  const id = useId();
  return (
    <div className={cx("flex flex-col gap-1", className)}>
      <label htmlFor={id} className="text-[12px] font-medium text-ink-2">
        {label}
      </label>
      {children(id)}
      {error ? (
        <p className="text-[12px] text-crit-ink">{error}</p>
      ) : hint ? (
        <p className="text-[12px] text-ink-3">{hint}</p>
      ) : null}
    </div>
  );
}

export function Checkbox({ label, checked, onChange, hint }: { label: string; checked: boolean; onChange: (v: boolean) => void; hint?: string }) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <input
        id={id}
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 size-4 rounded border-line-strong accent-[var(--color-accent)]"
      />
      <label htmlFor={id} className="text-[13px]">
        <span className="text-ink">{label}</span>
        {hint && <span className="block text-[12px] text-ink-3">{hint}</span>}
      </label>
    </div>
  );
}

/* ---------------- layout ---------------- */
export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-[20px] font-semibold tracking-[-0.01em] text-ink">{title}</h1>
        {description && <p className="mt-0.5 max-w-3xl text-[13px] text-ink-3">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Panel({
  title,
  subtitle,
  actions,
  children,
  className,
  bodyClassName,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={cx("min-w-0 rounded-lg border border-line bg-surface", className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 border-b border-line px-4 py-3">
          <div className="min-w-0">
            {title && <h2 className="text-[13px] font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-[12px] text-ink-3">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={bodyClassName && /(^|\s)p-/.test(bodyClassName) ? bodyClassName : cx("p-4", bodyClassName)}>{children}</div>
    </section>
  );
}

export function Delta({ value, inverse, suffix = "%" }: { value: number | null | undefined; inverse?: boolean; suffix?: string }) {
  if (value === null || value === undefined || Number.isNaN(value)) return <span className="text-ink-3">—</span>;
  const up = value >= 0;
  const good = inverse ? !up : up;
  const Icon = up ? ArrowUp : ArrowDown;
  return (
    <span className={cx("inline-flex items-center gap-0.5 num text-[12px]", good ? "text-good-ink" : "text-crit-ink")}>
      <Icon className="size-3" aria-hidden />
      {Math.abs(value).toFixed(1)}
      {suffix}
      <span className="sr-only">{up ? "increase" : "decrease"}</span>
    </span>
  );
}

/* ---------------- status ---------------- */
const STATUS: Record<StockStatus, { label: string; cls: string; Icon: typeof CircleAlert }> = {
  critical: { label: "Critical", cls: "bg-crit-soft text-crit-ink", Icon: CircleAlert },
  low: { label: "Low stock", cls: "bg-warn-soft text-warn-ink", Icon: AlertTriangle },
  healthy: { label: "Healthy", cls: "bg-good-soft text-good-ink", Icon: CircleCheck },
  overstocked: { label: "Overstocked", cls: "bg-info-soft text-info-ink", Icon: Layers },
};

export function StatusBadge({ status }: { status: StockStatus | null | undefined }) {
  if (!status) return <span className="text-[12px] text-ink-3">No forecast</span>;
  const s = STATUS[status];
  return (
    <span className={cx("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[12px] font-medium whitespace-nowrap", s.cls)}>
      <s.Icon className="size-3.5" aria-hidden />
      {s.label}
    </span>
  );
}

export const STATUS_COLORS: Record<StockStatus, string> = {
  critical: "var(--color-crit)",
  low: "var(--color-warn)",
  healthy: "var(--color-good)",
  overstocked: "var(--color-info)",
};
export const STATUS_LABELS: Record<StockStatus, string> = {
  critical: "Critical",
  low: "Low stock",
  healthy: "Healthy",
  overstocked: "Overstocked",
};

export function Badge({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "accent" | "good" | "warn" | "crit" | "info"; className?: string }) {
  const tones = {
    neutral: "bg-sunken text-ink-2",
    accent: "bg-accent-soft text-accent",
    good: "bg-good-soft text-good-ink",
    warn: "bg-warn-soft text-warn-ink",
    crit: "bg-crit-soft text-crit-ink",
    info: "bg-info-soft text-info-ink",
  };
  return <span className={cx("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium whitespace-nowrap", tones[tone], className)}>{children}</span>;
}

/** Marks data that is simulated for the demo, so it is never mistaken for real observations. */
export function DemoTag({ origin }: { origin: string }) {
  if (origin === "demo") return <Badge tone="neutral">Demo data</Badge>;
  if (origin === "dataset") return <Badge tone="accent">Dataset</Badge>;
  return null;
}

/* ---------------- states ---------------- */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton", className)} aria-hidden />;
}

export function LoadingBlock({ rows = 5, className }: { rows?: number; className?: string }) {
  return (
    <div className={cx("space-y-2.5", className)} role="status" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-5" />
      ))}
    </div>
  );
}

export function EmptyState({ title, message, action }: { title: string; message?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      <Inbox className="mb-2 size-6 text-ink-3" aria-hidden />
      <p className="text-[13px] font-medium text-ink">{title}</p>
      {message && <p className="mt-1 max-w-sm text-[12.5px] text-ink-3">{message}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-center justify-center px-6 py-10 text-center">
      <CircleAlert className="mb-2 size-6 text-crit" aria-hidden />
      <p className="text-[13px] font-medium text-ink">Could not load this data</p>
      <p className="mt-1 max-w-md text-[12.5px] text-ink-3">{message}</p>
      {onRetry && (
        <Button className="mt-3" size="sm" icon={<RotateCw className="size-3.5" />} onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function InlineError({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-crit/30 bg-crit-soft px-3 py-2 text-[13px] text-crit-ink">
      <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>{message}</span>
    </div>
  );
}

/* ---------------- modal (native dialog) ---------------- */
export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  width = "max-w-lg",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  // close if the page is hidden by client navigation (Activity keeps it mounted)
  useLayoutEffect(() => {
    const d = ref.current;
    return () => d?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
      className={cx(
        "m-auto w-[calc(100%-2rem)] rounded-lg border border-line bg-surface p-0 text-ink shadow-[0_16px_48px_-12px_rgb(0_0_0/0.28)]",
        width,
      )}
    >
      {open && (
        <div className="flex max-h-[85vh] flex-col">
          <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
            <div>
              <h2 id={titleId} className="text-[15px] font-semibold">
                {title}
              </h2>
              {description && (
                <p id={descId} className="mt-0.5 text-[12.5px] text-ink-3">
                  {description}
                </p>
              )}
            </div>
            <IconButton label="Close" onClick={onClose} className="-mr-2 -mt-1">
              <X className="size-4" />
            </IconButton>
          </div>
          <div className="overflow-y-auto px-5 py-4">{children}</div>
          {footer && <div className="flex justify-end gap-2 border-t border-line bg-paper/60 px-5 py-3">{footer}</div>}
        </div>
      )}
    </dialog>
  );
}

/* ---------------- tables ---------------- */
export function Table({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("relative overflow-x-auto", className)}>
      <table className="w-full border-collapse text-[13px]">{children}</table>
    </div>
  );
}

export function Th({
  children,
  align = "left",
  sortKey,
  sort,
  onSort,
  className,
}: {
  children?: ReactNode;
  align?: "left" | "right" | "center";
  sortKey?: string;
  sort?: string;
  onSort?: (s: string) => void;
  className?: string;
}) {
  const active = sortKey && sort?.replace(/^-/, "") === sortKey;
  const desc = active && sort?.startsWith("-");
  const content = sortKey && onSort ? (
    <button
      type="button"
      onClick={() => onSort(active && !desc ? `-${sortKey}` : sortKey)}
      className={cx("inline-flex items-center gap-1 hover:text-ink", align === "right" && "flex-row-reverse")}
    >
      {children}
      {active ? desc ? <ArrowDown className="size-3" /> : <ArrowUp className="size-3" /> : null}
    </button>
  ) : (
    children
  );
  return (
    <th
      scope="col"
      aria-sort={active ? (desc ? "descending" : "ascending") : undefined}
      className={cx(
        "sticky top-0 border-b border-line bg-surface px-3 py-2 text-[11.5px] font-medium tracking-wide text-ink-3 uppercase whitespace-nowrap",
        align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left",
        className,
      )}
    >
      {content}
    </th>
  );
}

export function Td({ children, align = "left", className, colSpan }: { children?: ReactNode; align?: "left" | "right" | "center"; className?: string; colSpan?: number }) {
  return (
    <td
      colSpan={colSpan}
      className={cx(
        "border-b border-line/70 px-3 py-2 align-middle",
        align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left",
        className,
      )}
    >
      {children}
    </td>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total === 0) return null;
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  return (
    <div className="flex items-center justify-between gap-3 px-3 py-2.5 text-[12.5px] text-ink-3">
      <span className="num">
        {from.toLocaleString()}–{to.toLocaleString()} of {total.toLocaleString()}
      </span>
      <div className="flex items-center gap-1">
        <IconButton label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <ChevronLeft className="size-4" />
        </IconButton>
        <span className="num px-1">
          {page} / {pages}
        </span>
        <IconButton label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          <ChevronRight className="size-4" />
        </IconButton>
      </div>
    </div>
  );
}

/* ---------------- segmented control ---------------- */
export function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-md border border-line-strong bg-surface p-0.5">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          onClick={() => onChange(o.value)}
          className={cx(
            "h-7 rounded px-2.5 text-[12.5px] font-medium transition-colors",
            o.value === value ? "bg-ink text-white" : "text-ink-2 hover:bg-sunken",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ value, tabs, onChange }: { value: T; tabs: { value: T; label: string; count?: number }[]; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map((t) => (
        <button
          key={t.value}
          role="tab"
          type="button"
          aria-selected={t.value === value}
          onClick={() => onChange(t.value)}
          className={cx(
            "-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-[13px] font-medium whitespace-nowrap",
            t.value === value ? "border-ink text-ink" : "border-transparent text-ink-3 hover:text-ink",
          )}
        >
          {t.label}
          {t.count !== undefined && <span className="num rounded bg-sunken px-1 text-[11px] text-ink-2">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

/* ---------------- toasts ---------------- */
type Toast = { id: number; message: string; tone: "good" | "crit" };
const ToastCtx = createContext<(message: string, tone?: "good" | "crit") => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((message: string, tone: "good" | "crit" = "good") => {
    const id = Math.random();
    setToasts((t) => [...t, { id, message, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-50 flex flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            className="pointer-events-auto flex max-w-sm items-start gap-2 rounded-md bg-ink px-3.5 py-2.5 text-[13px] text-white shadow-lg"
          >
            {t.tone === "good" ? (
              <CircleCheck className="mt-0.5 size-4 shrink-0 text-[#5fd16f]" aria-hidden />
            ) : (
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-[#ff8a8a]" aria-hidden />
            )}
            {t.message}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}
