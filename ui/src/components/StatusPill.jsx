import React from "react";
import { formatExcludedReason, formatOutreachStatus, scoreTone } from "../services/api";

export function ScorePill({ score }) {
  if (score === undefined || score === null || score === "") return null;
  return (
    <span className={`pill ${scoreTone(score)}`} style={{ fontSize: 10 }} title="Opportunity Score (0-100)">
      {score}
    </span>
  );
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
