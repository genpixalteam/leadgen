import React from "react";
import { formatBatchName } from "../services/api";

export default function Sidebar({
  settings,
  config,
  queueData,
  exportsList,
  selectedFile,
  busy,
  onOpenGenerate,
  onSelectExport,
  onDeleteExport,
  onDeleteAllExports,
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
        + New Lead Batch
      </button>

      <div className="card" style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h3 style={{ margin: 0 }}>Saved Batches ({exportsList.length})</h3>
          {exportsList.length > 0 && (
            <button
              className="btn ghost"
              style={{ padding: "2px 6px", fontSize: 11, color: "#fca5a5" }}
              disabled={Boolean(busy)}
              onClick={onDeleteAllExports}
            >
              Clear All
            </button>
          )}
        </div>
        <div className="export-list" style={{ flex: 1, maxHeight: "none" }}>
          <div
            className={`export-item ${selectedFile === "__all__" ? "active" : ""}`}
            onClick={() => onSelectExport("__all__")}
          >
            <div className="export-info">
              <div className="export-name">All Leads</div>
              <div className="export-meta">All saved businesses</div>
            </div>
          </div>
          {exportsList.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--muted)", padding: "12px 4px" }}>
              No saved Excel batches yet.
            </div>
          ) : (
            exportsList.map((f) => (
              <div
                key={f.name}
                className={`export-item ${selectedFile === f.name ? "active" : ""}`}
                onClick={() => onSelectExport(f.name)}
              >
                <div className="export-info" title={f.name}>
                  <div className="export-name">{formatBatchName(f.name)}</div>
                  <div className="export-meta">
                    {f.size_kb} KB • {f.has_crm_csv ? "Ready" : "Spreadsheet"}
                  </div>
                </div>
                <button
                  type="button"
                  className="export-delete-btn"
                  title={`Delete ${f.name}`}
                  disabled={Boolean(busy)}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteExport(f.name);
                  }}
                >
                  ×
                </button>
              </div>
            ))
          )}
        </div>
      </div>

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
