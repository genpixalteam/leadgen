import React from "react";
import { formatCategoryLabel } from "../services/api";

export default function Sidebar({
  settings,
  config,
  queueData,
  quotaData,
  categoryCounts,
  categoryFilter,
  totalLeadsCount,
  busy,
  onOpenGenerate,
  onSelectCategory,
}) {
  return (
    <aside className="sidebar">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div className="brand">Leadgen Studio</div>
      </div>

      <button
        className="btn primary"
        style={{ width: "100%", padding: "9px 12px", fontWeight: 600 }}
        disabled={Boolean(busy)}
        onClick={onOpenGenerate}
      >
        + Find New Leads
      </button>

      <div className="card" style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}>
        <h3 style={{ margin: "0 0 8px" }}>Categories</h3>
        <div className="export-list" style={{ flex: 1, maxHeight: "none" }}>
          <div
            className={`export-item ${!categoryFilter ? "active" : ""}`}
            onClick={() => onSelectCategory("")}
          >
            <div className="export-info">
              <div className="export-name">All Leads</div>
              <div className="export-meta">{totalLeadsCount} businesses (newest first)</div>
            </div>
          </div>
          {(categoryCounts || []).map((c) => (
            <div
              key={c.slug}
              className={`export-item ${categoryFilter === c.slug ? "active" : ""}`}
              onClick={() => onSelectCategory(c.slug)}
            >
              <div className="export-info">
                <div className="export-name">{formatCategoryLabel(c.slug)} Leads</div>
                <div className="export-meta">{c.count} businesses</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {(quotaData?.accounts || []).map((acc) => {
        const barColor =
          acc.status === "EXHAUSTED"
            ? "#ef4444"
            : acc.status === "CRITICAL"
            ? "#f97316"
            : acc.status === "APPROACHING"
            ? "#f59e0b"
            : "#22c55e";
        const pillClass =
          acc.status === "EXHAUSTED"
            ? "bad"
            : acc.status === "NORMAL"
            ? "ok"
            : "warn";
        const statusLabel =
          acc.status === "EXHAUSTED"
            ? "Exhausted"
            : acc.status === "CRITICAL"
            ? "Critical (90%+)"
            : acc.status === "APPROACHING"
            ? "Approaching (70%+)"
            : "Normal";
        return (
          <div key={acc.email} className="card" style={{ padding: 10, fontSize: 11 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, marginBottom: 4 }}>
              <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={acc.email}>
                {acc.email}
              </strong>
              <span className={`pill ${pillClass}`} style={{ fontSize: 10 }}>{statusLabel}</span>
            </div>
            <div style={{ height: 5, background: "rgba(255,255,255,0.08)", borderRadius: 999, overflow: "hidden", marginBottom: 6 }}>
              <div style={{ width: `${Math.min(100, acc.usage_pct || 0)}%`, height: "100%", background: barColor }} />
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "2px 8px", color: "var(--muted)" }}>
              <span>Sent (24h): <strong style={{ color: "var(--text)" }}>{acc.total_sent}</strong></span>
              <span>Limit: <strong style={{ color: "var(--text)" }}>{acc.daily_limit}</strong></span>
              <span>Remaining: <strong style={{ color: "var(--text)" }}>{acc.remaining}</strong></span>
              <span>Usage: <strong style={{ color: "var(--text)" }}>{acc.usage_pct}%</strong></span>
            </div>
          </div>
        );
      })}

      <div className="card" style={{ padding: 10 }}>
        <div className="pill-row">
          <span className={`pill ${settings?.live_sending_enabled ? "bad" : "ok"}`}>
            {settings?.live_sending_enabled ? "Live Sending Active" : "Test Mode (Safe)"}
          </span>
          <span className={`pill ${config?.gmail_configured ? "ok" : "warn"}`}>
            Gmail: {config?.gmail_configured ? "Connected" : "Not Set"}
          </span>
          <span className="pill">
            Today: {queueData.sent_today ?? 0}/{queueData.daily_cap ?? 20}
          </span>
        </div>
      </div>
    </aside>
  );
}
