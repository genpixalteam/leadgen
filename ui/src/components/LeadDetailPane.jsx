import React, { useEffect, useState } from "react";
import { formatCategoryLabel, scoreTone } from "../services/api";
import { EmailVerifyPill } from "./StatusPill";

export default function LeadDetailPane({
  activeLead,
  activeDraft,
  updateActiveDraft,
  previewMode,
  setPreviewMode,
  renderedPreview,
  activeWarnings,
  subjLen,
  wordCount,
  busy,
  testTo,
  setTestTo,
  onCustomizeWithGemini,
  onSendSingle,
  onSendTest,
  onEnrichLead,
  onMarkStatus,
  waDraftOverride,
  setWaDraftOverride,
  onCopyEmail,
}) {
  const [channel, setChannel] = useState("email");

  useEffect(() => {
    if (!activeLead) return;
    if (!activeLead.email && activeLead.whatsapp_number) {
      setChannel("whatsapp");
    } else {
      setChannel("email");
    }
  }, [activeLead?.index]);

  if (!activeLead) {
    return (
      <div className="preview-pane">
        <div className="empty-state">
          {busy ? (
            <>
              <span className="spinner" style={{ width: 26, height: 26 }} />
              <div style={{ fontSize: 13, color: "var(--muted)" }}>Loading lead details...</div>
            </>
          ) : (
            <>
              <div style={{ fontSize: 14, fontWeight: 600, color: "var(--text)" }}>Select a lead to view details</div>
              <div style={{ fontSize: 12 }}>
                Click any business in the table (or use ↑ / ↓ arrow keys) to review its score, customize an email, or open WhatsApp.
              </div>
            </>
          )}
        </div>
      </div>
    );
  }

  const scoreVal = activeLead.business_fit_score ?? activeLead.quality_score ?? activeLead.score ?? 0;
  const reachVal = activeLead.contactability_score ?? 0;

  return (
    <div className="preview-pane">
      {/* Header Summary Card */}
      <div className="card" style={{ padding: "12px 14px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10 }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <strong style={{ fontSize: 15 }}>{activeLead.business}</strong>
              <span className={`pill ${scoreTone(scoreVal)}`} title="How well this business fits your ideal client">
                Fit: {scoreVal}/100
              </span>
              <span className={`pill ${scoreTone(reachVal)}`} title="How reachable & verified their email/WhatsApp is">
                Reach: {reachVal}/100
              </span>
            </div>
            <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 3 }}>
              {formatCategoryLabel(activeLead.category || activeLead.industry)} • {activeLead.city}
              {activeLead.recommended_services?.length ? ` • ${activeLead.recommended_services[0]}` : ""}
            </div>
          </div>
          <select
            value={activeLead.outreach_status || "new"}
            onChange={(e) => onMarkStatus(activeLead.lead_id, e.target.value)}
            style={{ padding: "4px 8px", fontSize: 12 }}
          >
            <option value="new">Status: New</option>
            <option value="contacted">Contacted</option>
            <option value="interested">Interested</option>
            <option value="not_interested">Not Interested</option>
          </select>
        </div>

        {/* Channel Switcher */}
        <div style={{ marginTop: 12, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div className="seg-tabs">
            <button className={`seg-tab ${channel === "email" ? "active" : ""}`} onClick={() => setChannel("email")}>
              Email {activeLead.email ? "•" : ""}
            </button>
            <button className={`seg-tab ${channel === "whatsapp" ? "active" : ""}`} onClick={() => setChannel("whatsapp")}>
              WhatsApp {activeLead.whatsapp_number ? "•" : ""}
            </button>
            <button className={`seg-tab ${channel === "details" ? "active" : ""}`} onClick={() => setChannel("details")}>
              Details
            </button>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            {activeLead.website && (
              <a
                className="btn ghost"
                style={{ padding: "4px 8px", fontSize: 12 }}
                href={activeLead.website.startsWith("http") ? activeLead.website : `https://${activeLead.website}`}
                target="_blank"
                rel="noreferrer"
              >
                Visit Site ↗
              </a>
            )}
            {activeLead.website && (
              <button
                className="btn"
                style={{ padding: "4px 9px", fontSize: 12 }}
                disabled={Boolean(busy)}
                onClick={() => onEnrichLead(activeLead.lead_id)}
              >
                Find Contacts
              </button>
            )}
          </div>
        </div>
      </div>

      {/* EMAIL CHANNEL */}
      {channel === "email" && (
        <>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span>To: <strong>{activeLead.email || "No email found"}</strong></span>
              {activeLead.email && <EmailVerifyPill status={activeLead.email_status} />}
              {activeLead.email && (
                <button className="btn ghost" style={{ padding: "2px 6px", fontSize: 11 }} onClick={() => onCopyEmail(activeLead.email)}>
                  Copy
                </button>
              )}
            </div>
            <div className="pill-row">
              <span className={`pill ${subjLen >= 45 ? "bad" : "ok"}`}>{subjLen}/44 chars</span>
              <span className={`pill ${wordCount >= 80 ? "bad" : "ok"}`}>{wordCount}/79 words</span>
              <button
                type="button"
                className="btn"
                style={{
                  padding: "3px 9px",
                  fontSize: 11,
                  borderColor: "rgba(79, 140, 255, 0.65)",
                  background: "rgba(79, 140, 255, 0.14)",
                  color: "#bfdbfe",
                }}
                disabled={activeLead.needs_review || Boolean(busy)}
                title={activeLead.needs_review ? activeLead.review_reason : "Rewrite draft using Gemini AI"}
                onClick={onCustomizeWithGemini}
              >
                ✨ AI Rewrite
              </button>
            </div>
          </div>

          <div className="seg-tabs" style={{ width: "100%" }}>
            {[
              { id: "edit", label: "Edit" },
              { id: "desktop", label: "Desktop" },
              { id: "mobile", label: "Mobile" },
              { id: "plain", label: "Plain Text" },
            ].map((m) => (
              <button
                key={m.id}
                className={`seg-tab ${previewMode === m.id ? "active" : ""}`}
                style={{ flex: 1 }}
                onClick={() => setPreviewMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>

          {activeLead.needs_review && (
            <div className="banner error" style={{ fontSize: 12 }}>
              <strong>Needs check:</strong> {activeLead.review_reason}.
            </div>
          )}

          {activeWarnings.length > 0 && (
            <div className="banner" style={{ fontSize: 12, borderColor: "rgba(245, 158, 11, 0.5)", background: "rgba(245, 158, 11, 0.1)" }}>
              <strong>Copy check:</strong> {activeWarnings.join(" • ")}
            </div>
          )}

          {previewMode === "edit" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <input
                type="text"
                value={activeDraft.subject}
                onChange={(e) => updateActiveDraft({ subject: e.target.value })}
                placeholder="Email subject"
              />
              <textarea
                rows={8}
                value={activeDraft.body}
                onChange={(e) => updateActiveDraft({ body: e.target.value })}
                placeholder="Email body"
              />
            </div>
          )}

          {(previewMode === "desktop" || previewMode === "mobile") && (
            <iframe
              title="Email preview"
              sandbox=""
              className={`preview-frame ${previewMode === "mobile" ? "mobile" : ""}`}
              srcDoc={renderedPreview.html || "<p style='font-family:sans-serif;padding:16px'>Loading preview...</p>"}
            />
          )}

          {previewMode === "plain" && (
            <pre className="plain-preview">{renderedPreview.plain || ""}</pre>
          )}

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, cursor: "pointer" }}>
              <input
                type="checkbox"
                disabled={activeLead.needs_review}
                checked={Boolean(activeDraft.approved)}
                onChange={(e) => updateActiveDraft({ approved: e.target.checked }, { resetApproval: false })}
              />
              {activeDraft.approved ? "Approved & Ready" : "Approve this draft"}
            </label>
            <button
              type="button"
              className="btn primary"
              disabled={Boolean(busy) || activeLead.needs_review || !activeLead.email}
              onClick={onSendSingle}
            >
              Send This Email
            </button>
          </div>

          <div style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
            <input
              type="email"
              placeholder="Send test email to..."
              value={testTo}
              onChange={(e) => setTestTo(e.target.value)}
              style={{ flex: 1 }}
            />
            <button type="button" className="btn" disabled={Boolean(busy)} onClick={onSendTest}>
              Send Test
            </button>
          </div>
        </>
      )}

      {/* WHATSAPP CHANNEL */}
      {channel === "whatsapp" && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {activeLead.whatsapp_number ? (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 13 }}>
                <span>
                  WhatsApp: <strong>+{activeLead.whatsapp_number}</strong>
                </span>
                <span className="pill ok">
                  {activeLead.whatsapp_status === "verified_link" ? "Verified WA Link" : "Mobile Number"}
                </span>
              </div>
              <textarea
                rows={5}
                value={waDraftOverride || activeLead.whatsapp_draft || ""}
                onChange={(e) => setWaDraftOverride(e.target.value)}
                placeholder="Write a short personalized WhatsApp message..."
              />
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                {(activeLead.phone_e164 || activeLead.phone) && (
                  <a className="btn" href={`tel:${activeLead.phone_e164 || activeLead.phone}`}>
                    Call {activeLead.phone_e164 || activeLead.phone}
                  </a>
                )}
                <a
                  className="btn primary"
                  style={{ marginLeft: "auto" }}
                  href={`https://wa.me/${activeLead.whatsapp_number}?text=${encodeURIComponent(waDraftOverride || activeLead.whatsapp_draft || "")}`}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => onMarkStatus(activeLead.lead_id, "contacted", "whatsapp")}
                >
                  Open in WhatsApp ↗
                </a>
              </div>
            </>
          ) : (
            <div className="empty-state" style={{ padding: 20 }}>
              <div style={{ fontWeight: 600, color: "var(--text)" }}>No WhatsApp number available</div>
              <div style={{ fontSize: 12 }}>
                {activeLead.phone_e164 || activeLead.phone
                  ? `Landline / phone listed: ${activeLead.phone_e164 || activeLead.phone}`
                  : "No phone or WhatsApp link was found for this business."}
              </div>
              {(activeLead.phone_e164 || activeLead.phone) && (
                <a className="btn" href={`tel:${activeLead.phone_e164 || activeLead.phone}`}>
                  Call {activeLead.phone_e164 || activeLead.phone}
                </a>
              )}
            </div>
          )}
        </div>
      )}

      {/* DETAILS CHANNEL */}
      {channel === "details" && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 12 }}>
          <div>
            <strong>Observation:</strong> {activeLead.why || "None"}
          </div>
          <div>
            <strong>Recommended Services:</strong>{" "}
            {(activeLead.recommended_services || []).join(", ") || "Website Design & Development"}
          </div>
          <div>
            <strong>Phone:</strong> {activeLead.phone_e164 || activeLead.phone || "Unavailable"}
          </div>
          <div>
            <strong>Source:</strong> {activeLead.source || "Unknown"} •{" "}
            <strong>Priority:</strong> {activeLead.outreach_priority || "Normal"}
          </div>
          {activeLead.emails?.length > 0 && (
            <div>
              <strong>Discovered Emails ({activeLead.emails.length}):</strong>
              <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
                {activeLead.emails.map((em, i) => (
                  <li key={i}>
                    {em.email} ({em.verification_status}) {em.source_url ? `— ${em.source_url}` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
