import React from "react";
import { EmailVerifyPill } from "./StatusPill";

export default function BulkReviewModal({
  open,
  mode, // "send" | "queue"
  onClose,
  selectedLeads,
  draftsByIndex,
  liveSendingEnabled,
  delaySec,
  setDelaySec,
  busy,
  onExcludeLead,
  onConfirm,
}) {
  if (!open) return null;

  const readyLeads = selectedLeads.filter(
    (l) => l.email && !l.needs_review && (draftsByIndex[l.index]?.subject || l.default_subject) && (draftsByIndex[l.index]?.body || l.default_body)
  );
  const skippedLeads = selectedLeads.filter((l) => !readyLeads.some((r) => r.index === l.index));
  const isSend = mode === "send";

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 620 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0, fontSize: 16 }}>
            {isSend ? `Review & Send ${readyLeads.length} Email(s)` : `Review & Schedule ${readyLeads.length} Email(s)`}
          </h3>
          <button className="btn ghost" style={{ padding: "4px 8px" }} onClick={onClose}>
            ×
          </button>
        </div>

        <div className={`banner ${liveSendingEnabled ? "error" : ""}`} style={{ fontSize: 12, margin: 0 }}>
          {liveSendingEnabled ? (
            <>
              <strong>Live Sending Active:</strong> Real emails will be dispatched via Gmail.
            </>
          ) : (
            <>
              <strong>Test Mode (Safe):</strong> No real emails will be sent. This simulates the {isSend ? "send" : "schedule"} safely.
            </>
          )}
        </div>

        <div style={{ display: "flex", gap: 10, fontSize: 12, color: "var(--muted)" }}>
          <span>
            Ready: <strong style={{ color: "#86efac" }}>{readyLeads.length}</strong>
          </span>
          {skippedLeads.length > 0 && (
            <span>
              Skipped (Needs Check / No Email): <strong style={{ color: "#fde68a" }}>{skippedLeads.length}</strong>
            </span>
          )}
        </div>

        <div
          style={{
            maxHeight: 280,
            overflowY: "auto",
            border: "1px solid var(--border)",
            borderRadius: 8,
            background: "var(--bg)",
          }}
        >
          {readyLeads.length === 0 ? (
            <div style={{ padding: 18, textAlign: "center", fontSize: 13, color: "var(--muted)" }}>
              None of the selected leads have a ready email draft. Select leads marked <strong>Ready</strong>.
            </div>
          ) : (
            readyLeads.map((l) => {
              const d = draftsByIndex[l.index] || {};
              const subj = d.subject || l.default_subject;
              return (
                <div
                  key={l.index}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 10,
                    padding: "9px 12px",
                    borderBottom: "1px solid var(--border)",
                    fontSize: 12,
                  }}
                >
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <strong>{l.short_name || l.business}</strong>
                      <span style={{ color: "var(--muted)" }}>→ {l.email}</span>
                      <EmailVerifyPill status={l.email_status} />
                    </div>
                    <div
                      style={{
                        color: "var(--muted)",
                        fontSize: 11,
                        marginTop: 2,
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                      }}
                    >
                      Subject: {subj}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn ghost"
                    style={{ padding: "2px 7px", fontSize: 11 }}
                    title="Remove from this batch"
                    onClick={() => onExcludeLead(l.index)}
                  >
                    Remove
                  </button>
                </div>
              );
            })
          )}
        </div>

        {isSend && readyLeads.length > 1 && (
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
            <span style={{ color: "var(--muted)" }}>Delay between sends:</span>
            <input
              type="number"
              min={0}
              max={120}
              value={delaySec}
              onChange={(e) => setDelaySec(Number(e.target.value))}
              style={{ width: 70 }}
            />
            <span style={{ color: "var(--muted)" }}>seconds</span>
          </div>
        )}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn primary"
            disabled={Boolean(busy) || readyLeads.length === 0}
            onClick={() => onConfirm(readyLeads)}
          >
            {isSend
              ? `Confirm & Send ${readyLeads.length} Email(s)`
              : `Confirm & Schedule ${readyLeads.length} Email(s)`}
          </button>
        </div>
      </div>
    </div>
  );
}
