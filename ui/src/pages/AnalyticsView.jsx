import React from "react";
import { formatSourceLabel } from "../services/api";

export default function AnalyticsView({ analytics, onRefresh }) {
  return (
    <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h3 style={{ margin: 0 }}>Outreach Summary</h3>
        <button className="btn" onClick={onRefresh}>Refresh</button>
      </div>
      {analytics && (analytics.funnel?.total ?? 0) > 0 ? (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
            {[
              ["Total Leads", analytics.funnel?.total ?? 0],
              ["With Email", analytics.funnel?.with_email ?? 0],
              ["With WhatsApp", analytics.funnel?.with_whatsapp ?? 0],
              ["Contacted", `${analytics.funnel?.contacted ?? 0} (${analytics.funnel?.interested ?? 0} interested)`],
            ].map(([label, val]) => (
              <div key={label} className="card" style={{ padding: 12 }}>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>{label}</div>
                <div style={{ fontSize: 20, fontWeight: 700, marginTop: 2 }}>{val}</div>
              </div>
            ))}
          </div>
          {(analytics.by_source || []).length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Source</th><th>Leads</th><th>Emails</th><th>WhatsApp</th></tr>
                </thead>
                <tbody>
                  {(analytics.by_source || []).map((s) => (
                    <tr key={s.source}>
                      <td>{formatSourceLabel(s.source)}</td>
                      <td>{s.total}</td>
                      <td>{s.with_email}</td>
                      <td>{s.with_whatsapp}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : (
        <div className="empty-state">
          <div style={{ fontWeight: 600, color: "var(--text)" }}>No analytics data yet</div>
          <div style={{ fontSize: 12 }}>Generate or open a lead batch to populate your funnel metrics.</div>
        </div>
      )}
    </div>
  );
}
