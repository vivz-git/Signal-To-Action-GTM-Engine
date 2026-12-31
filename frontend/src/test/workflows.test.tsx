import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createAppQueryClient, AppRoutes } from "../App";
import { downloadFile, requestJson, ApiError } from "../api/client";
import type { RoutingActionOut } from "../api/types";
import { ToastProvider } from "../components/ui/ToastProvider";
import { ActionDetailDrawer } from "../features/routing/ActionDetailDrawer";

function mockJsonResponse(data: unknown, ok = true, status = 200) {
  return Promise.resolve({
    ok,
    status,
    statusText: ok ? "OK" : "Bad Request",
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => data,
  } as Response);
}

describe("API client and GTM workflow safeguards", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("parses FastAPI validation errors into ApiError messages", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 422,
        statusText: "Unprocessable Entity",
        headers: new Headers({ "content-type": "application/json" }),
        json: async () => ({
          detail: [{ loc: ["body", "domain"], msg: "Invalid domain format" }],
        }),
      })
    );

    await expect(requestJson("/api/accounts", { method: "POST", body: {} })).rejects.toThrow(
      ApiError
    );
    await expect(requestJson("/api/accounts", { method: "POST", body: {} })).rejects.toThrow(
      "domain: Invalid domain format"
    );
  });

  it("downloads CSV blobs using Content-Disposition filename", async () => {
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    const createObjectUrlMock = vi.fn().mockReturnValue("blob:mock-url");
    const revokeObjectUrlMock = vi.fn();
    URL.createObjectURL = createObjectUrlMock;
    URL.revokeObjectURL = revokeObjectUrlMock;

    try {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue({
          ok: true,
          status: 200,
          headers: new Headers({
            "content-type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="accounts-export.csv"',
          }),
          blob: async () =>
            new Blob(["account_id,company_name\n1,Acme\n"], { type: "text/csv" }),
        })
      );

      const filename = await downloadFile("/api/exports/accounts.csv", "fallback.csv", {
        country: "US",
      });

      expect(filename).toBe("accounts-export.csv");
      expect(createObjectUrlMock).toHaveBeenCalledTimes(1);
      expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:mock-url");
    } finally {
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });

  it("never exposes deterministic routing controls on pending_review actions", () => {
    const pendingAction: RoutingActionOut = {
      id: "act-1",
      account_id: "acc-1",
      research_report_id: "rep-1",
      recommended_owner: "pending-routing",
      recommended_action: "ae_discovery_prep",
      priority: "high",
      routing_queue: null,
      routing_explanation: {},
      rationale: "Strong recent funding and leadership signals.",
      review_status: "pending_review",
      reviewed_by: null,
      review_notes: null,
      reviewed_at: null,
      dispatch_status: "not_dispatched",
      dispatched_at: null,
      idempotency_key: "report:rep-1:idx:0",
      created_at: "2026-12-30T10:00:00Z",
    };

    render(
      <QueryClientProvider client={createAppQueryClient()}>
        <ToastProvider>
          <MemoryRouter>
            <ActionDetailDrawer
              action={pendingAction}
              companyName="Acme Cloud Systems"
              onClose={() => undefined}
            />
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );

    expect(screen.getByText("Human Review Required Before Routing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve Action/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Dismiss Action/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Run Deterministic Routing/i })
    ).not.toBeInTheDocument();
  });

  it("validates manual override reason on approved actions before calling route API", () => {
    const approvedAction: RoutingActionOut = {
      id: "act-2",
      account_id: "acc-1",
      research_report_id: "rep-1",
      recommended_owner: "pending-routing",
      recommended_action: "ae_discovery_prep",
      priority: "high",
      routing_queue: null,
      routing_explanation: {},
      rationale: "Approved for AE discovery.",
      review_status: "approved",
      reviewed_by: "operator",
      review_notes: "Looks good",
      reviewed_at: "2026-12-30T11:00:00Z",
      dispatch_status: "not_dispatched",
      dispatched_at: null,
      idempotency_key: "report:rep-1:idx:0",
      created_at: "2026-12-30T10:00:00Z",
    };

    render(
      <QueryClientProvider client={createAppQueryClient()}>
        <ToastProvider>
          <MemoryRouter>
            <ActionDetailDrawer
              action={approvedAction}
              companyName="Acme Cloud Systems"
              onClose={() => undefined}
            />
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );

    const checkbox = screen.getByRole("checkbox");
    fireEvent.click(checkbox);
    fireEvent.change(screen.getByLabelText(/Override Owner/i), {
      target: { value: "ae-strategic" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Run Deterministic Routing/i }));

    expect(
      screen.getByText(/Override reason is required when manual override is enabled/i)
    ).toBeInTheDocument();
  });

  it("validates scoring weight sum in Settings page before submitting", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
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
        if (url.endsWith("/api/settings/icp")) {
          return mockJsonResponse({
            config: {
              target_industries: ["b2b saas"],
              min_employees: 100,
              max_employees: 2000,
              target_countries: ["US"],
            },
            updated_at: null,
          });
        }
        if (url.endsWith("/api/settings/scoring")) {
          return mockJsonResponse({
            config: {
              formula_version: "v1",
              weights: { icp_fit: 0.4, signal_strength: 0.4, recency: 0.2 },
              signal_type_weights: {
                funding_event: 20,
                leadership_change: 16,
                expansion: 15,
                job_posting: 14,
                tech_stack_change: 13,
                compliance_initiative: 10,
                product_launch: 7,
                partnership: 5,
              },
              lookback_days: 180,
              stale_after_days: 90,
              freshness_dampening: {
                fresh_days: 30,
                aging_days: 90,
                fresh_multiplier: 1.0,
                aging_multiplier: 0.7,
                older_in_window_multiplier: 0.35,
              },
              tier_thresholds: { high: 75, medium: 45 },
            },
            updated_at: null,
          });
        }
        if (url.endsWith("/api/settings/routing")) {
          return mockJsonResponse({
            config: {
              rule_version: "v1",
              enterprise_employee_threshold: 500,
              enterprise_ae_owner: "ae-enterprise",
              enterprise_ae_queue: "enterprise_ae_queue",
              midmarket_ae_owner: "ae-midmarket",
              midmarket_ae_queue: "midmarket_ae_queue",
              sdr_owner: "sdr-outbound",
              sdr_queue: "sdr_queue",
              nurture_owner: "growth-nurture",
              nurture_queue: "nurture_queue",
              evidence_review_owner: "evidence-review-queue",
              evidence_review_queue: "evidence_review_queue",
            },
            updated_at: null,
          });
        }
        return mockJsonResponse({});
      })
    );

    render(
      <QueryClientProvider client={createAppQueryClient()}>
        <ToastProvider>
          <MemoryRouter initialEntries={["/settings"]}>
            <AppRoutes />
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );

    expect(await screen.findByText("Platform Settings")).toBeInTheDocument();
    const icpFitInput = await screen.findByLabelText("Icp Fit");
    fireEvent.change(icpFitInput, { target: { value: "0.7" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Scoring Config/i }));

    expect(
      await screen.findByText(/Top-level scoring weights must sum to 1.00/i)
    ).toBeInTheDocument();
  });
});
