import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App, { AppRoutes, createAppQueryClient } from "../App";
import { ToastProvider } from "../components/ui/ToastProvider";

function mockJsonResponse(data: unknown, ok = true, status = 200) {
  return Promise.resolve({
    ok,
    status,
    statusText: ok ? "OK" : "Error",
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => data,
  } as Response);
}

describe("SignalPilot App Shell & Dashboard", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders sidebar navigation, health status, and live dashboard metrics", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return mockJsonResponse({
          status: "ok",
          service: "signalpilot-backend",
          env: "development",
          ai_provider: "mock",
        });
      }
      if (url.endsWith("/health/db")) {
        return mockJsonResponse({ status: "ok", database: "connected" });
      }
      if (url.includes("/api/accounts?")) {
        return mockJsonResponse({
          items: [
            {
              id: "acc-1",
              company_name: "Acme Cloud Systems",
              raw_domain: "acme-cloud.example",
              normalized_domain: "acme-cloud.example",
              industry: "B2B SaaS",
              employee_count: 420,
              country: "US",
              website_url: "https://acme-cloud.example",
              account_status: "active",
              metadata_json: {},
              created_at: "2026-12-30T10:00:00Z",
              updated_at: "2026-12-30T10:00:00Z",
              signal_count: 2,
              contact_count: 1,
            },
          ],
          total: 1,
          page: 1,
          page_size: 100,
          total_pages: 1,
        });
      }
      if (url.endsWith("/api/accounts/acc-1")) {
        return mockJsonResponse({
          id: "acc-1",
          company_name: "Acme Cloud Systems",
          raw_domain: "acme-cloud.example",
          normalized_domain: "acme-cloud.example",
          industry: "B2B SaaS",
          employee_count: 420,
          country: "US",
          website_url: "https://acme-cloud.example",
          account_status: "active",
          metadata_json: {},
          created_at: "2026-12-30T10:00:00Z",
          updated_at: "2026-12-30T10:00:00Z",
          contacts: [],
          recent_signals: [],
          signal_count: 2,
          current_score: {
            id: "score-1",
            account_id: "acc-1",
            total_score: 84.5,
            icp_fit_score: 90,
            signal_strength_score: 75,
            recency_score: 95,
            priority_tier: "high",
            weights_used: { icp_fit: 0.4, signal_strength: 0.4, recency: 0.2 },
            reasons: ["Industry matches ICP"],
            formula_version: "v1",
            config_snapshot: {},
            input_snapshot: {},
            is_current: true,
            scored_at: "2026-12-30T12:00:00Z",
          },
          latest_report: null,
        });
      }
      if (url.includes("/api/accounts/acc-1/reports")) {
        return mockJsonResponse({
          items: [],
          total: 0,
          page: 1,
          page_size: 100,
          total_pages: 1,
        });
      }
      if (url.includes("/api/signals?")) {
        return mockJsonResponse({
          items: [],
          total: 2,
          page: 1,
          page_size: 5,
          total_pages: 1,
        });
      }
      if (url.includes("/api/routing-actions?")) {
        return mockJsonResponse({
          items: [],
          total: 3,
          page: 1,
          page_size: 1,
          total_pages: 1,
        });
      }
      if (url.includes("/api/audit-logs?")) {
        return mockJsonResponse({
          items: [],
          total: 0,
          page: 1,
          page_size: 8,
          total_pages: 1,
        });
      }
      return mockJsonResponse({});
    });

    vi.stubGlobal("fetch", fetchMock);

    const client = createAppQueryClient();
    render(
      <QueryClientProvider client={client}>
        <ToastProvider>
          <MemoryRouter initialEntries={["/"]}>
            <AppRoutes />
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );

    expect(screen.getByText("SignalPilot")).toBeInTheDocument();
    expect(await screen.findByText("GTM Intelligence Overview")).toBeInTheDocument();
    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(await screen.findByText("Acme Cloud Systems")).toBeInTheDocument();
    expect(screen.getByText("84.5")).toBeInTheDocument();
    expect(screen.getByText("Total Accounts")).toBeInTheDocument();
    expect(screen.getByText("Pending GTM Actions")).toBeInTheDocument();
  });

  it("renders App root without crashing", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        headers: new Headers({ "content-type": "application/json" }),
        json: async () => ({
          items: [],
          total: 0,
          page: 1,
          page_size: 1,
          total_pages: 1,
          status: "ok",
          service: "signalpilot-backend",
          env: "development",
          ai_provider: "mock",
          database: "connected",
        }),
      })
    );

    render(<App queryClient={createAppQueryClient()} />);
    expect(screen.getByText("SignalPilot")).toBeInTheDocument();
  });
});
