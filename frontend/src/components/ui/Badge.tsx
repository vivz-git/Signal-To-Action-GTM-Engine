import type { ReactNode } from "react";

type BadgeVariant =
  | "neutral"
  | "info"
  | "success"
  | "warning"
  | "danger"
  | "navy";

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: "bg-slate-100 text-slate-700 border-slate-200",
  info: "bg-blue-50 text-blue-700 border-blue-200",
  success: "bg-emerald-50 text-emerald-700 border-emerald-200",
  warning: "bg-amber-50 text-amber-800 border-amber-200",
  danger: "bg-rose-50 text-rose-700 border-rose-200",
  navy: "bg-slate-800 text-slate-100 border-slate-700",
};

export function Badge({
  children,
  variant = "neutral",
  className = "",
}: {
  children: ReactNode;
  variant?: BadgeVariant;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium leading-5 ${VARIANT_CLASSES[variant]} ${className}`}
    >
      {children}
    </span>
  );
}

export function PriorityBadge({ priority }: { priority: string }) {
  const norm = priority.toLowerCase();
  const variant: BadgeVariant =
    norm === "high" ? "danger" : norm === "medium" ? "warning" : "neutral";
  return <Badge variant={variant}>{norm.toUpperCase()}</Badge>;
}

export function AccountStatusBadge({ status }: { status: string }) {
  const norm = status.toLowerCase();
  const variant: BadgeVariant =
    norm === "active" ? "success" : norm === "paused" ? "warning" : "neutral";
  return <Badge variant={variant}>{norm}</Badge>;
}

export function ActionStateBadge({
  reviewStatus,
  routingQueue,
}: {
  reviewStatus: string;
  routingQueue: string | null;
}) {
  if (reviewStatus === "pending_review") {
    return <Badge variant="warning">Pending Review</Badge>;
  }
  if (reviewStatus === "dismissed") {
    return <Badge variant="neutral">Dismissed</Badge>;
  }
  if (reviewStatus === "approved" && routingQueue) {
    return <Badge variant="success">Routed</Badge>;
  }
  if (reviewStatus === "approved") {
    return <Badge variant="info">Approved · Ready to Route</Badge>;
  }
  return <Badge variant="neutral">{reviewStatus}</Badge>;
}

export function JobStatusBadge({ status }: { status: string }) {
  const norm = status.toLowerCase();
  const variant: BadgeVariant =
    norm === "completed"
      ? "success"
      : norm === "failed"
        ? "danger"
        : norm === "running"
          ? "info"
          : "warning";
  return <Badge variant={variant}>{norm}</Badge>;
}
