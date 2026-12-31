import { Loader2 } from "lucide-react";

export function LoadingState({ label = "Loading data…" }: { label?: string }) {
  return (
    <div
      className="flex flex-col items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white py-12 text-sm text-slate-500"
      role="status"
      aria-live="polite"
    >
      <Loader2 className="h-5 w-5 animate-spin text-slate-600" />
      <span>{label}</span>
    </div>
  );
}
