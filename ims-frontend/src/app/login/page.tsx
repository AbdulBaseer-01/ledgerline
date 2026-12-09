"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button, Field, InlineError, Input } from "@/components/ui";
import { resetSession } from "@/components/app-context";
import { api, setToken } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("admin@demo.local");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ access_token: string }>("/auth/login", { method: "POST", body: { email, password } });
      setToken(r.access_token);
      resetSession();
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_520px]">
      <div className="hidden flex-col justify-between bg-nav p-10 text-nav-ink lg:flex">
        <div className="flex items-center gap-2.5">
          <svg viewBox="0 0 24 24" className="size-7" aria-hidden>
            <rect x="2" y="2" width="20" height="20" rx="4" fill="#257de0" />
            <path d="M7 16.5h10M7 12.5h6M7 8.5h3" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
          </svg>
          <span className="text-[17px] font-semibold text-white">Ledgerline</span>
        </div>
        <div className="max-w-md">
          <p className="text-[26px] leading-tight font-semibold tracking-[-0.01em] text-white">
            Know what will sell, and order it before it runs out.
          </p>
          <p className="mt-3 text-[14px] leading-relaxed">
            Demand forecasts from a model trained on real sales history, turned into reorder points, order quantities and
            stockout dates for every product at every location.
          </p>
        </div>
        <p className="text-[12px] text-[#7d818b]">Inventory intelligence platform</p>
      </div>
      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-4" noValidate>
          <div>
            <h1 className="text-[20px] font-semibold">Sign in</h1>
            <p className="mt-1 text-[13px] text-ink-3">
              Demo account: <span className="num">admin@demo.local</span> / <span className="num">demo1234</span>
            </p>
          </div>
          <InlineError message={error} />
          <Field label="Email">
            {(id) => <Input id={id} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />}
          </Field>
          <Field label="Password">
            {(id) => (
              <Input id={id} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            )}
          </Field>
          <Button type="submit" variant="primary" busy={busy} className="w-full" disabled={!email || !password}>
            Sign in
          </Button>
        </form>
      </div>
    </div>
  );
}
