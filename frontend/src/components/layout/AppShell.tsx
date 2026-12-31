import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Building2,
  ClipboardList,
  Database,
  Download,
  GitBranch,
  LayoutDashboard,
  Menu,
  Radio,
  ScrollText,
  Settings,
  Sparkles,
  Webhook,
  X,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { formatApiError } from "../../api/client";
import { getDbHealth, getHealth, seedDemoData } from "../../api/endpoints";
import { queryKeys } from "../../api/queryKeys";
import { useToast } from "../ui/ToastProvider";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  end?: boolean;
}

const PRIMARY_NAV: NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/accounts", label: "Accounts", icon: Building2 },
  { to: "/signals", label: "Signals", icon: Radio },
  { to: "/research", label: "AI Research", icon: Sparkles },
  { to: "/actions", label: "GTM Actions", icon: GitBranch },
];

const OPERATIONS_NAV: NavItem[] = [
  { to: "/exports", label: "Exports", icon: Download },
  { to: "/webhook-events", label: "Webhook Events", icon: Webhook },
  { to: "/audit-log", label: "Audit Log", icon: ScrollText },
  { to: "/settings", label: "Settings", icon: Settings },
];

function getSectionLabel(pathname: string): string {
  if (pathname === "/") return "Overview";
  if (pathname.startsWith("/accounts/")) return "Account Detail";
  if (pathname.startsWith("/accounts")) return "Target Accounts";
  if (pathname.startsWith("/signals")) return "Buying Signals";
  if (pathname.startsWith("/research")) return "AI Research";
  if (pathname.startsWith("/actions")) return "GTM Actions Queue";
  if (pathname.startsWith("/exports")) return "CSV Exports";
  if (pathname.startsWith("/webhook-events")) return "Webhook Events";
  if (pathname.startsWith("/audit-log")) return "Audit Log";
  if (pathname.startsWith("/settings")) return "Platform Settings";
  return "SignalPilot";
}

export function AppShell({ children }: { children: ReactNode }) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const location = useLocation();
  const queryClient = useQueryClient();
  const { notify } = useToast();

  const healthQuery = useQuery({
    queryKey: queryKeys.health,
    queryFn: getHealth,
    refetchInterval: 30_000,
    retry: 1,
  });

  const dbHealthQuery = useQuery({
    queryKey: queryKeys.healthDb,
    queryFn: getDbHealth,
    refetchInterval: 30_000,
    retry: 1,
  });

  const seedMutation = useMutation({
    mutationFn: seedDemoData,
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.dashboard });
      void queryClient.invalidateQueries({ queryKey: queryKeys.accounts.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.signals.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.auditLogs.all });
      notify({
        type: "success",
        title: "Demo dataset synchronized",
        description: `Accounts created: ${res.accounts_created} (existing: ${res.accounts_existing}), signals created: ${res.signals_created}.`,
      });
    },
    onError: (err) => {
      notify({
        type: "error",
        title: "Failed to seed demo data",
        description: formatApiError(err),
      });
    },
  });

  const apiConnected = healthQuery.data?.status === "ok";
  const dbConnected = dbHealthQuery.data?.status === "ok";

  const renderNavLinks = (items: NavItem[]) =>
    items.map((item) => {
      const Icon = item.icon;
      return (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          onClick={() => setMobileNavOpen(false)}
          className={({ isActive }) =>
            `flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
              isActive
                ? "bg-slate-800 text-white"
                : "text-slate-300 hover:bg-slate-800/60 hover:text-white"
            }`
          }
        >
          <Icon className="h-4 w-4 shrink-0" />
          <span>{item.label}</span>
        </NavLink>
      );
    });

  const sidebarContent = (
    <div className="flex h-full flex-col bg-slate-900 text-slate-100">
      <div className="flex h-14 items-center justify-between border-b border-slate-800 px-4">
        <NavLink
          to="/"
          onClick={() => setMobileNavOpen(false)}
          className="flex items-center gap-2.5"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-blue-600 text-white">
            <Activity className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold leading-none tracking-tight text-white">
              SignalPilot
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">GTM Intelligence</p>
          </div>
        </NavLink>
        <button
          type="button"
          onClick={() => setMobileNavOpen(false)}
          className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white lg:hidden"
          aria-label="Close navigation menu"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <nav className="flex-1 space-y-6 overflow-y-auto px-3 py-4" aria-label="Primary">
        <div>
          <p className="mb-1.5 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            GTM Workspace
          </p>
          <div className="space-y-0.5">{renderNavLinks(PRIMARY_NAV)}</div>
        </div>
        <div>
          <p className="mb-1.5 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Governance &amp; Ops
          </p>
          <div className="space-y-0.5">{renderNavLinks(OPERATIONS_NAV)}</div>
        </div>
      </nav>

      <div className="border-t border-slate-800 p-3">
        <div className="rounded-md border border-slate-800 bg-slate-950/60 p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-300">System Status</span>
            <span
              className={`inline-flex items-center gap-1.5 font-medium ${
                apiConnected && dbConnected
                  ? "text-emerald-400"
                  : healthQuery.isLoading
                    ? "text-slate-400"
                    : "text-amber-400"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  apiConnected && dbConnected
                    ? "bg-emerald-400"
                    : healthQuery.isLoading
                      ? "bg-slate-500"
                      : "bg-amber-400"
                }`}
              />
              {apiConnected && dbConnected
                ? "Healthy"
                : healthQuery.isLoading
                  ? "Checking"
                  : "Degraded"}
            </span>
          </div>
          <div className="mt-2 space-y-1 text-[11px] text-slate-400">
            <div className="flex items-center justify-between">
              <span>API</span>
              <span className="text-slate-200">
                {apiConnected ? "Connected" : healthQuery.isError ? "Offline" : "…"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>Database</span>
              <span className="text-slate-200">
                {dbConnected ? "PostgreSQL" : dbHealthQuery.isError ? "Unavailable" : "…"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>AI Provider</span>
              <span className="uppercase text-slate-200">
                {healthQuery.data?.ai_provider ?? "—"}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Desktop sidebar */}
      <aside className="hidden w-60 shrink-0 lg:block">{sidebarContent}</aside>

      {/* Mobile drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/50"
            onClick={() => setMobileNavOpen(false)}
          />
          <aside className="relative z-10 w-64 max-w-[80vw]">{sidebarContent}</aside>
        </div>
      )}

      {/* Main content column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 lg:hidden"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="text-sm font-medium text-slate-700">
              {getSectionLabel(location.pathname)}
            </span>
          </div>

          <div className="flex items-center gap-2.5">
            <span className="hidden items-center gap-1.5 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600 sm:inline-flex">
              <Database className="h-3.5 w-3.5 text-slate-400" />
              Single-User Local MVP
            </span>
            <button
              type="button"
              onClick={() => seedMutation.mutate()}
              disabled={seedMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              title="Idempotently seed synthetic .example demo accounts and signals"
            >
              <ClipboardList className="h-3.5 w-3.5 text-slate-500" />
              {seedMutation.isPending ? "Seeding…" : "Seed Demo Data"}
            </button>
          </div>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <div className="mx-auto max-w-7xl">{children}</div>
        </main>
      </div>
    </div>
  );
}
