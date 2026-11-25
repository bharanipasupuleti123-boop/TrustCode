import type { ReactNode } from "react";
import {
  AlertCircle,
  CheckCircle2,
  CircleHelp,
  Clock3,
  FileWarning,
  MinusCircle,
  ShieldAlert,
} from "lucide-react";
import type { RequirementStatus } from "./types";

export function StatusBadge({
  status,
  small = false,
}: {
  status: string;
  small?: boolean;
}) {
  const normalized = status.toUpperCase();
  const appearance: Record<
    string,
    { label: string; className: string; icon: typeof CheckCircle2 }
  > = {
    SATISFIED: {
      label: "Satisfied",
      className: "badge-success",
      icon: CheckCircle2,
    },
    PASSED: { label: "Passed", className: "badge-success", icon: CheckCircle2 },
    PARTIALLY_SATISFIED: {
      label: "Partial",
      className: "badge-warning",
      icon: Clock3,
    },
    NOT_SATISFIED: {
      label: "Not satisfied",
      className: "badge-danger",
      icon: AlertCircle,
    },
    FAILED: { label: "Failed", className: "badge-danger", icon: AlertCircle },
    TIMEOUT: { label: "Timeout", className: "badge-warning", icon: Clock3 },
    ERROR: { label: "Error", className: "badge-danger", icon: AlertCircle },
    NOT_RUN: {
      label: "Not run",
      className: "badge-muted",
      icon: MinusCircle,
    },
    UNKNOWN: {
      label: "Unknown",
      className: "badge-muted",
      icon: CircleHelp,
    },
    INSUFFICIENT: {
      label: "Insufficient",
      className: "badge-muted",
      icon: FileWarning,
    },
  };
  const item = appearance[normalized] ?? {
    label: status.replaceAll("_", " "),
    className: "badge-muted",
    icon: ShieldAlert,
  };
  const Icon = item.icon;
  return (
    <span className={`status-badge ${item.className} ${small ? "badge-small" : ""}`}>
      <Icon aria-hidden="true" size={small ? 12 : 14} />
      {item.label}
    </span>
  );
}

export function Panel({
  title,
  description,
  action,
  children,
  className = "",
}: {
  title?: string;
  description?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {(title || action) && (
        <div className="panel-heading">
          <div>
            {title && <h2 className="panel-title">{title}</h2>}
            {description && <p className="panel-description">{description}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHeading({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {description && <p className="page-description">{description}</p>}
      </div>
      {action && <div className="page-heading-action">{action}</div>}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <h3>{title}</h3>
      <p>{description}</p>
      {action}
    </div>
  );
}

export function ErrorBanner({ message }: { message: string }) {
  return (
    <div className="error-banner" role="alert">
      <AlertCircle size={18} aria-hidden="true" />
      <span>{message}</span>
    </div>
  );
}

export function statusCounts(statuses: RequirementStatus[]) {
  return {
    satisfied: statuses.filter((status) => status === "SATISFIED").length,
    partial: statuses.filter((status) => status === "PARTIALLY_SATISFIED").length,
    notSatisfied: statuses.filter((status) => status === "NOT_SATISFIED").length,
    unknown: statuses.filter((status) => status === "UNKNOWN").length,
  };
}
