import { useEffect, useState } from "react";

interface HealthResponse {
  status: string;
  service: string;
  env: string;
  ai_provider: string;
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/health`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<HealthResponse>;
      })
      .then(setHealth)
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Failed to reach API");
      });
  }, []);

  return (
    <div className="min-h-screen bg-slate-50 p-8">
      <div className="mx-auto max-w-2xl rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-semibold text-slate-900">SignalPilot</h1>
          <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
            Milestone 1 Foundation
          </span>
        </div>
        <p className="mt-2 text-sm text-slate-600">
          AI-powered B2B GTM Intelligence Platform (Local Single-User MVP)
        </p>
        <div className="mt-6 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm">
          {health ? (
            <div className="space-y-1 text-emerald-700">
              <p className="font-medium">Backend Connected</p>
              <p>
                Service: {health.service} · Env: {health.env} · AI Provider: {health.ai_provider}
              </p>
            </div>
          ) : error ? (
            <p className="text-amber-700">API status unavailable: {error}</p>
          ) : (
            <p className="text-slate-500">Checking backend health…</p>
          )}
        </div>
      </div>
    </div>
  );
}

export default App;
