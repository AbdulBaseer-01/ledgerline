import DashboardView from "./view";

// Authenticated, browser-fetched data: navigation shows a loading state rather than instant UI.
export const instant = false;

export default function Page() {
  return <DashboardView />;
}
