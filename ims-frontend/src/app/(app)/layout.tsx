import { Suspense } from "react";
import { AppProvider } from "@/components/app-context";
import { Shell } from "@/components/shell";

function ShellFallback() {
  return (
    <div className="flex min-h-screen" role="status" aria-label="Loading Ledgerline">
      <div className="hidden w-[228px] shrink-0 bg-nav lg:block" />
      <div className="flex-1">
        <div className="h-14 border-b border-line" />
        <div className="space-y-3 p-6">
          <div className="skeleton h-6 w-48" />
          <div className="skeleton h-24 w-full" />
          <div className="skeleton h-64 w-full" />
        </div>
      </div>
    </div>
  );
}

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <Suspense fallback={<ShellFallback />}>
      <AppProvider>
        <Shell>{children}</Shell>
      </AppProvider>
    </Suspense>
  );
}
