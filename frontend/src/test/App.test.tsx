import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "../App";

describe("App M1 Foundation", () => {
  it("renders SignalPilot heading and backend connection status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          status: "ok",
          service: "signalpilot-backend",
          env: "development",
          ai_provider: "mock",
        }),
      })
    );
    render(<App />);
    expect(screen.getByText("SignalPilot")).toBeInTheDocument();
    expect(await screen.findByText("Backend Connected")).toBeInTheDocument();
  });
});
