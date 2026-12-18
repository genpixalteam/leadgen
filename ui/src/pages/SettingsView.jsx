import React, { useState } from "react";

const WEEKDAYS = [
  { id: 0, label: "Mon" },
  { id: 1, label: "Tue" },
  { id: 2, label: "Wed" },
  { id: 3, label: "Thu" },
  { id: 4, label: "Fri" },
  { id: 5, label: "Sat" },
  { id: 6, label: "Sun" },
];

export default function SettingsView({
  settings,
  setSettings,
  config,
  busy,
  onSaveSettings,
  quotaData,
  onSaveQuotaAccount,
  suppressionList,
  newSuppressEmail,
  setNewSuppressEmail,
  newSuppressReason,
  setNewSuppressReason,
  onQueueAction,
}) {
  const [section, setSection] = useState("general");
  const primaryAcc = quotaData?.accounts?.[0] || null;
  const [accEmail, setAccEmail] = useState(primaryAcc?.email || config?.gmail_user || "");
  const [accType, setAccType] = useState(primaryAcc?.account_type || "gmail_free");
  const [accHost, setAccHost] = useState(primaryAcc?.smtp_host || "smtp.gmail.com");

  if (!settings) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="seg-tabs" style={{ alignSelf: "flex-start" }}>
        <button className={`seg-tab ${section === "general" ? "active" : ""}`} onClick={() => setSection("general")}>
          Studio & Sending
        </button>
        <button className={`seg-tab ${section === "quota" ? "active" : ""}`} onClick={() => setSection("quota")}>
          Gmail Quota ({(quotaData?.accounts || []).length})
        </button>
        <button className={`seg-tab ${section === "blocked" ? "active" : ""}`} onClick={() => setSection("blocked")}>
          Blocked Emails ({suppressionList.length})
        </button>
      </div>

      {section === "general" ? (
        <form className="card" onSubmit={onSaveSettings} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <h3>Studio, Design & Sending Settings</h3>
          {Boolean(config?.gmail_user?.trim()) &&
            (settings.sender_email || "").trim().toLowerCase() !== config.gmail_user.trim().toLowerCase() && (
              <div className="banner" style={{ borderColor: "rgba(245, 158, 11, 0.6)", background: "rgba(245, 158, 11, 0.12)", color: "#fde68a" }}>
                <strong>Sender mismatch:</strong> Reply-To email (<code>{settings.sender_email || "empty"}</code>) differs from Gmail user (<code>{config.gmail_user}</code>).
              </div>
            )}
          {Number(settings.daily_cap) > 30 && (
            <div className="banner" style={{ borderColor: "rgba(245, 158, 11, 0.6)", background: "rgba(245, 158, 11, 0.12)", color: "#fde68a" }}>
              <strong>High daily cap:</strong> {settings.daily_cap}/day exceeds 30 cold emails/day from one inbox.
            </div>
          )}
          <div className="settings-grid">
            <label className="field-group">
              Sender Name
              <input type="text" value={settings.sender_name || ""} onChange={(e) => setSettings({ ...settings, sender_name: e.target.value })} />
            </label>
            <label className="field-group">
              Company
              <input type="text" value={settings.company || ""} onChange={(e) => setSettings({ ...settings, company: e.target.value })} />
            </label>
            <label className="field-group">
              Sender / Reply-To Email
              <input type="email" value={settings.sender_email || ""} onChange={(e) => setSettings({ ...settings, sender_email: e.target.value })} />
            </label>
            <label className="field-group">
              WhatsApp Number
              <input type="text" value={settings.whatsapp_number || ""} onChange={(e) => setSettings({ ...settings, whatsapp_number: e.target.value })} />
            </label>
            <label className="field-group">
              Portfolio Link
              <input type="text" value={settings.portfolio_link || ""} onChange={(e) => setSettings({ ...settings, portfolio_link: e.target.value })} />
            </label>
            <label className="field-group">
              Service Offered (1 phrase)
              <input type="text" value={settings.service_offered || ""} onChange={(e) => setSettings({ ...settings, service_offered: e.target.value })} />
            </label>
            <label className="field-group">
              Timezone
              <input type="text" value={settings.timezone || "Asia/Kolkata"} onChange={(e) => setSettings({ ...settings, timezone: e.target.value })} />
            </label>
            <label className="field-group">
              Daily Send Cap
              <input type="number" min={1} max={500} value={settings.daily_cap ?? 20} onChange={(e) => setSettings({ ...settings, daily_cap: Number(e.target.value) })} />
            </label>
            <label className="field-group">
              Send Start Hour (0–23)
              <input type="number" min={0} max={23} value={settings.send_start_hour ?? 10} onChange={(e) => setSettings({ ...settings, send_start_hour: Number(e.target.value) })} />
            </label>
            <label className="field-group">
              Send End Hour (1–24)
              <input type="number" min={1} max={24} value={settings.send_end_hour ?? 18} onChange={(e) => setSettings({ ...settings, send_end_hour: Number(e.target.value) })} />
            </label>
          </div>

          <div className="field-group">
            Send Days
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 4 }}>
              {WEEKDAYS.map((d) => (
                <label key={d.id} style={{ display: "flex", alignItems: "center", gap: 4, color: "var(--text)" }}>
                  <input
                    type="checkbox"
                    checked={(settings.send_days || []).includes(d.id)}
                    onChange={(e) => {
                      const cur = new Set(settings.send_days || []);
                      if (e.target.checked) cur.add(d.id);
                      else cur.delete(d.id);
                      setSettings({ ...settings, send_days: Array.from(cur).sort() });
                    }}
                  />
                  {d.label}
                </label>
              ))}
            </div>
          </div>

          <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <input type="checkbox" checked={Boolean(settings.show_logo)} onChange={(e) => setSettings({ ...settings, show_logo: e.target.checked })} />
            Include logo image in signature
          </label>

          <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <input type="checkbox" checked={settings.include_links_in_signature !== false} onChange={(e) => setSettings({ ...settings, include_links_in_signature: e.target.checked })} />
            Include WhatsApp &amp; Portfolio links in signature
          </label>

          <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <input type="checkbox" checked={settings.include_opt_out_line !== false} onChange={(e) => setSettings({ ...settings, include_opt_out_line: e.target.checked })} />
            Include opt-out line (&quot;Not for you? Reply &apos;no&apos;...&quot;)
          </label>

          <label style={{ display: "flex", alignItems: "center", gap: 8, color: settings.live_sending_enabled ? "#fca5a5" : "#86efac", fontWeight: 600 }}>
            <input type="checkbox" checked={Boolean(settings.live_sending_enabled)} onChange={(e) => setSettings({ ...settings, live_sending_enabled: e.target.checked })} />
            Enable Live Sending via Gmail SMTP (uncheck for Safe Test Mode)
          </label>

          <div>
            <button type="submit" className="btn primary" disabled={Boolean(busy)}>Save Settings</button>
          </div>
        </form>
      ) : section === "quota" ? (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <h3 style={{ margin: 0 }}>Gmail Account Type & Rolling 24h Quota</h3>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            Google calculates limits over a rolling 24-hour window (not midnight reset). Choose your exact Google account type so the dashboard tracks accurate limits.
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10 }}>
            <label className="field-group">
              Gmail / Workspace Email
              <input type="email" value={accEmail} onChange={(e) => setAccEmail(e.target.value)} placeholder="your.name@gmail.com" />
            </label>
            <label className="field-group">
              Account Type
              <select value={accType} onChange={(e) => setAccType(e.target.value)}>
                {Object.entries(quotaData?.presets || {}).map(([k, p]) => (
                  <option key={k} value={k}>{p.label} ({p.daily_message_limit}/24h)</option>
                ))}
              </select>
            </label>
            <label className="field-group">
              SMTP Host
              <input type="text" value={accHost} onChange={(e) => setAccHost(e.target.value)} />
            </label>
          </div>
          <div>
            <button
              type="button"
              className="btn primary"
              disabled={Boolean(busy) || !accEmail.trim()}
              onClick={() => onSaveQuotaAccount({ email: accEmail.trim(), account_type: accType, smtp_host: accHost.trim() })}
            >
              Save Account Quota Profile
            </button>
          </div>
        </div>
      ) : (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <h3 style={{ margin: 0 }}>Blocked Emails (Do-Not-Email)</h3>
          <div className="toolbar" style={{ marginBottom: 0 }}>
            <input type="email" placeholder="Exact email to block..." value={newSuppressEmail} onChange={(e) => setNewSuppressEmail(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
            <input type="text" placeholder="Reason" value={newSuppressReason} onChange={(e) => setNewSuppressReason(e.target.value)} />
            <button
              className="btn primary"
              onClick={async () => {
                await onQueueAction("/api/suppression", { email: newSuppressEmail, reason: newSuppressReason });
                setNewSuppressEmail("");
              }}
            >
              Block Email
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Email</th><th>Reason</th><th>Source</th><th>Added</th><th></th></tr>
              </thead>
              <tbody>
                {suppressionList.map((s) => (
                  <tr key={s.email}>
                    <td>{s.email}</td>
                    <td>{s.reason}</td>
                    <td>{s.source}</td>
                    <td>{(s.added_at || "").slice(0, 19)}</td>
                    <td>
                      <button className="btn" style={{ padding: "3px 8px", fontSize: 11 }} onClick={() => onQueueAction("/api/suppression/remove", { email: s.email })}>
                        Unblock
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
