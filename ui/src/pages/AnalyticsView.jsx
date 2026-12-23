import React from "react";
import { formatCategoryLabel, formatSourceLabel } from "../services/api";

function pct(part, total) {
  if (!total) return 0;
  return Math.round((Number(part || 0) / Number(total)) * 100);
}

export default function AnalyticsView({ analytics, onRefresh }) {
  const funnel = analytics?.funnel || {};
  const delivery = analytics?.delivery || {};
  const total = funnel.total ?? 0;
  const withEmail = funnel.with_email ?? 0;
  const verifiedEmails = funnel.verified_emails ?? 0;
  const withWhatsapp = funnel.with_whatsapp ?? 0;
  const contacted = funnel.contacted ?? 0;
  const interested = funnel.interested ?? 0;

  const funnelSteps = [
    { label: "Businesses Found", value: total, color: "#4f8cff" },
    { label: "Have a Website", value: funnel.with_website ?? 0, color: "#38bdf8" },
    { label: "Emails Found", value: withEmail, color: "#22c55e" },
    { label: "Verified / Likely Valid", value: verifiedEmails, color: "#10b981" },
    { label: "Contacted", value: contacted, color: "#a855f7" },
    { label: "Interested", value: interested, color: "#f59e0b" },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0 }}>Outreach Overview</h3>
          <button className="btn" onClick={onRefresh}>Refresh</button>
        </div>

        {total > 0 ? (
          <>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10 }}>
              <div className="card" style={{ padding: 12 }}>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>Total Businesses</div>
                <div style={{ fontSize: 22, fontWeight: 700, marginTop: 2 }}>{total}</div>
                <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
                  {funnel.with_website ?? 0} have websites ({pct(funnel.with_website, total)}%)
                </div>
              </div>
              <div className="card" style={{ padding: 12 }}>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>Usable Emails</div>
                <div style={{ fontSize: 22, fontWeight: 700, marginTop: 2 }}>{withEmail}</div>
                <div style={{ fontSize: 11, color: "#86efac", marginTop: 2 }}>
                  {pct(withEmail, total)}% of leads • {verifiedEmails} verified/likely
                </div>
              </div>
              <div className="card" style={{ padding: 12 }}>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>WhatsApp Ready</div>
                <div style={{ fontSize: 22, fontWeight: 700, marginTop: 2 }}>{withWhatsapp}</div>
                <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
                  {pct(withWhatsapp, total)}% reachable on WhatsApp
                </div>
              </div>
              <div className="card" style={{ padding: 12 }}>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>Contacted</div>
                <div style={{ fontSize: 22, fontWeight: 700, marginTop: 2 }}>{contacted}</div>
                <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
                  {interested} interested • {pct(interested, contacted)}% positive
                </div>
              </div>
            </div>

            <div className="card" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <h3 style={{ margin: 0 }}>Lead Conversion Funnel</h3>
              {funnelSteps.map((step) => {
                const p = pct(step.value, total);
                return (
                  <div key={step.label} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
                      <span>{step.label}</span>
                      <span>
                        <strong>{step.value}</strong>{" "}
                        <span style={{ color: "var(--muted)" }}>({p}%)</span>
                      </span>
                    </div>
                    <div style={{ height: 8, background: "rgba(255,255,255,0.06)", borderRadius: 999, overflow: "hidden" }}>
                      <div
                        style={{
                          width: `${Math.max(step.value > 0 ? 2 : 0, p)}%`,
                          height: "100%",
                          background: step.color,
                          borderRadius: 999,
                          transition: "width 0.3s ease",
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        ) : (
          <div className="empty-state">
            <div style={{ fontWeight: 600, color: "var(--text)" }}>No analytics data yet</div>
            <div style={{ fontSize: 12 }}>Click + Find New Leads to populate your funnel metrics.</div>
          </div>
        )}
      </div>

      {total > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
          {(analytics.by_category || []).length > 0 && (
            <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <h3 style={{ margin: 0 }}>Performance by Category</h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Category</th>
                      <th>Leads</th>
                      <th>Emails</th>
                      <th>Contacted</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(analytics.by_category || []).map((c) => (
                      <tr key={c.category}>
                        <td>{formatCategoryLabel(c.category)}</td>
                        <td>{c.total}</td>
                        <td>
                          {c.with_email}{" "}
                          <span style={{ fontSize: 11, color: "var(--muted)" }}>
                            ({pct(c.with_email, c.total)}%)
                          </span>
                        </td>
                        <td>{c.contacted}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <h3 style={{ margin: 0 }}>Email Delivery Health</h3>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
                <div className="card" style={{ padding: 10 }}>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>Sent OK</div>
                  <div style={{ fontSize: 18, fontWeight: 700, color: "#86efac" }}>{delivery.sent ?? 0}</div>
                </div>
                <div className="card" style={{ padding: 10 }}>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>Failed</div>
                  <div style={{ fontSize: 18, fontWeight: 700, color: "#fca5a5" }}>{delivery.failed ?? 0}</div>
                </div>
                <div className="card" style={{ padding: 10 }}>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>Blocked</div>
                  <div style={{ fontSize: 18, fontWeight: 700, color: "#fde68a" }}>{delivery.suppressed ?? 0}</div>
                </div>
              </div>
            </div>

            {(analytics.by_source || []).length > 0 && (
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <h3 style={{ margin: 0 }}>Discovery Sources</h3>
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
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
