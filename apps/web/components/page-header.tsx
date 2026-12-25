import type { ReactNode } from "react";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        <span className="page-eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {actions ? <div className="page-header-actions">{actions}</div> : null}
    </header>
  );
}

export function PageLoading({ label = "正在加载数据..." }: { label?: string }) {
  return (
    <div className="page-state-card">
      <span className="loading-spinner" />
      <strong>{label}</strong>
      <small>正在从语义层读取已授权数据</small>
    </div>
  );
}

export function InlineError({ message }: { message: string }) {
  return (
    <div className="error-banner" role="alert">
      {message}
    </div>
  );
}
