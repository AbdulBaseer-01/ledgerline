"use client";

import { useRouter } from "next/navigation";
import { createContext, use, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { browser } from "react-dom";
import { api, ApiError, getToken, setToken } from "@/lib/api";
import { setCurrency } from "@/lib/format";
import type { Settings, User } from "@/lib/types";

interface AppState {
  user: User;
  settings: Settings;
  reloadSettings: () => Promise<void>;
  logout: () => void;
}

type Session = { user: User; settings: Settings } | { error: string } | null;

const Ctx = createContext<AppState | null>(null);

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp must be used inside AppProvider");
  return v;
}

// One session request per page load, shared by every render (React `use` needs a stable promise).
let sessionPromise: Promise<Session> | null = null;
function loadSession(): Promise<Session> {
  if (!sessionPromise) {
    sessionPromise = !getToken()
      ? Promise.resolve(null)
      : Promise.all([api<User>("/auth/me"), api<Settings>("/settings")])
          .then(([user, settings]) => ({ user, settings }))
          .catch((e: Error) => (e instanceof ApiError && e.status === 401 ? null : { error: e.message }));
  }
  return sessionPromise;
}
export function resetSession() {
  sessionPromise = null;
}

/**
 * Loads the signed-in user and business settings in the browser (the token lives in
 * localStorage). It suspends instead of returning a placeholder, so the surrounding
 * <Suspense> boundary renders the fallback and the page segment stays in the tree.
 */
export function AppProvider({ children }: { children: ReactNode }) {
  use(browser("The session token is stored in the browser."));
  const session = use(loadSession());
  const router = useRouter();
  // Settings come from the session; a reload overrides them for that same session only. (Deriving
  // instead of seeding state matters: this provider survives sign-out/sign-in while its route is hidden.)
  const [reloaded, setReloaded] = useState<{ session: Session; settings: Settings } | null>(null);
  const settings = session && "settings" in session ? (reloaded?.session === session ? reloaded.settings : session.settings) : null;

  const reloadSettings = useCallback(async () => {
    const s = await api<Settings>("/settings");
    setCurrency(s.currency);
    setReloaded({ session, settings: s });
  }, [session]);

  const logout = useCallback(() => {
    setToken(null);
    resetSession();
    router.replace("/login");
  }, [router]);

  useEffect(() => {
    if (session === null) {
      resetSession();
      router.replace("/login");
    }
    const onUnauthorized = () => {
      resetSession();
      router.replace("/login");
    };
    window.addEventListener("ledgerline:unauthorized", onUnauthorized);
    return () => window.removeEventListener("ledgerline:unauthorized", onUnauthorized);
  }, [session, router]);

  if (session && "error" in session) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div role="alert" className="max-w-md rounded-lg border border-line bg-surface p-6 text-center">
          <p className="text-[14px] font-semibold">Cannot connect to Ledgerline</p>
          <p className="mt-1 text-[13px] text-ink-3">{session.error}</p>
          <button
            className="mt-4 text-[13px] font-medium text-accent hover:underline"
            onClick={() => {
              resetSession();
              window.location.reload();
            }}
          >
            Reload
          </button>
        </div>
      </div>
    );
  }
  if (!session || !settings) return null; // redirecting to /login
  setCurrency(settings.currency);
  return <Ctx.Provider value={{ user: session.user, settings, reloadSettings, logout }}>{children}</Ctx.Provider>;
}
