import React from "react";
import { formatExcludedReason, formatOutreachStatus, scoreTone } from "../services/api";

export function ScorePill({ score, label = "Fit", title = "Business Fit Score (0-100)" }) {
  if (score === undefined || score === null || score === "") return null;
  return (
    <span className={`pill ${scoreTone(score)}`} style={{ fontSize: 10 }} title={title}>
      {label} {score}
    </span>
  );
}

export function EmailVerifyPill({ status }) {
  const s = String(status || "").toLowerCase();
  if (!s) return null;
  if (s === "verified" || s === "deliverable") {
    return <span className="pill ok" style={{ fontSize: 10 }} title="Mailbox verified">Verified</span>;
  }
  if (s === "likely_valid" || s === "likely valid") {
    return <span className="pill ok" style={{ fontSize: 10 }} title="Business domain mail server verified">Likely Valid</span>;
  }
  if (s === "invalid" || s === "undeliverable") {
    return <span className="pill bad" style={{ fontSize: 10 }} title="Invalid or undeliverable email">Invalid</span>;
  }
  return <span className="pill warn" style={{ fontSize: 10 }} title="Mail server reachable, mailbox unconfirmed">Unverified</span>;
}

export function LeadStatusPill({ lead, draft }) {
  if (lead.outreach_status && lead.outreach_status !== "new") {
    const tone =
      lead.outreach_status === "interested"
        ? "ok"
        : lead.outreach_status === "not_interested"
        ? "bad"
        : "warn";
    return <span className={`pill ${tone}`}>{formatOutreachStatus(lead.outreach_status)}</span>;
  }
  if (lead.needs_review) {
    return <span className="pill warn">Needs check</span>;
  }
  if (draft?.approved) {
    return <span className="pill ok">Approved</span>;
  }
  if (lead.eligible) {
    return <span className="pill">Ready</span>;
  }
  return <span className="pill bad">{formatExcludedReason(lead.excluded_reason)}</span>;
}
