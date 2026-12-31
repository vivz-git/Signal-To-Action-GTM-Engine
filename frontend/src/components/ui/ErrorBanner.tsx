import { AlertCircle } from "lucide-react";
import type { ReactNode } from "react";

export function ErrorBanner({
  title = "Unable to load data",
  message,
  action,
}: {
  title?: string;
  message: string;
  action?: ReactNode;
}) {
  return (
    <div
      className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
      role="alert"
    >
      <div className="flex items-start gap-2.5">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
        <div>
          <p className="font-medium">{title}</p>
          <p className="mt-0.5 text-xs text-rose-700">{message}</p>
        </div>
      </div>
      {action}
    </div>
  );
}
