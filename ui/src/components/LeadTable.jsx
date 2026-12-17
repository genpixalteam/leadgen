import React, { useEffect } from "react";
import { formatCategoryLabel, formatIndustryLabel } from "../services/api";
import { LeadStatusPill, ScorePill } from "./StatusPill";

export default function LeadTable({
  leads,
  busy,
  totalCount,
  counts,
  filterMode,
  setFilterMode,
  categoryFilter,
  setCategoryFilter,
  outreachStatusFilter,
  setOutreachStatusFilter,
  availableCategories,
  search,
  setSearch,
  selectedFile,
  checkedIndices,
  setCheckedIndices,
  activeIndex,
  setActiveIndex,
  draftsByIndex,
  onSelectLead,
  onOpenGenerate,
}) {
  useEffect(() => {
    function handleKey(e) {
      if (!leads.length) return;
      const tag = document.activeElement?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const idx = leads.findIndex((l) => l.index === activeIndex);
      const nextIdx =
        e.key === "ArrowDown"
          ? Math.min(leads.length - 1, idx + 1)
          : Math.max(0, idx <= 0 ? 0 : idx - 1);
      if (leads[nextIdx]) {
        onSelectLead(leads[nextIdx].index);
      }
    }
    window.addEventListener("keydown", handleKey);
    async function downloadFiltered(kind) {
    const filterSlugMap = {
      eligible: "email_ready",
      has_email: "has_email",
      verified_email: "verified_email",
      email_and_whatsapp: "email_and_whatsapp",
      has_whatsapp: "whatsapp_available",
      no_email: "no_email",
      high_quality: "high_fit_70plus",
      needs_review: "needs_check",
      excluded: "excluded",
      sent: "already_sent",
      all: "all",
    };
    const parts = [
      selectedFile === "__all__" ? "all_leads" : (selectedFile || "leads").replace(/\.xlsx$/i, ""),
      filterSlugMap[filterMode] || filterMode || "all",
    ];
    if (categoryFilter) parts.push(categoryFilter.replace(/[^a-z0-9]+/gi, "_"));
    if (outreachStatusFilter) parts.push(outreachStatusFilter);
    if (search.trim()) parts.push("search");
    parts.push(new Date().toISOString().slice(0, 10));

    const stem = parts.filter(Boolean).join("_").toLowerCase();
    const dlName = `${stem}.${kind}`;
    const res = await fetch("/api/exports/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, name: stem, leads }),
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = dlName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  return () => window.removeEventListener("keydown", handleKey);
  }, [leads, activeIndex, onSelectLead]);

  async function downloadFiltered(kind) {
    const filterSlugMap = {
      eligible: "email_ready",
      has_email: "has_email",
      verified_email: "verified_email",
      email_and_whatsapp: "email_and_whatsapp",
      has_whatsapp: "whatsapp_available",
      no_email: "no_email",
      high_quality: "high_fit_70plus",
      needs_review: "needs_check",
      excluded: "excluded",
      sent: "already_sent",
      all: "all",
    };
    const parts = [
      selectedFile === "__all__" ? "all_leads" : (selectedFile || "leads").replace(/\.xlsx$/i, ""),
      filterSlugMap[filterMode] || filterMode || "all",
    ];
    if (categoryFilter) parts.push(categoryFilter.replace(/[^a-z0-9]+/gi, "_"));
    if (outreachStatusFilter) parts.push(outreachStatusFilter);
    if (search.trim()) parts.push("search");
    parts.push(new Date().toISOString().slice(0, 10));

    const stem = parts.filter(Boolean).join("_").toLowerCase();
    const dlName = `${stem}.${kind}`;
    const res = await fetch("/api/exports/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, name: stem, leads }),
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = dlName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  return (
    <div>
      <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 10 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <input
            type="text"
            placeholder="Search business, city, email, phone..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ flex: 1, minWidth: 160 }}
          />
          <select value={filterMode} onChange={(e) => setFilterMode(e.target.value)} style={{ minWidth: 180 }}>
            <option value="eligible">Email Ready ({counts?.eligible ?? 0})</option>
            <option value="has_email">Has Email ({counts?.has_email ?? 0})</option>
            <option value="verified_email">Verified Email ({counts?.verified_email ?? 0})</option>
            <option value="email_and_whatsapp">Email + WhatsApp ({counts?.email_and_whatsapp ?? 0})</option>
            <option value="has_whatsapp">WhatsApp Available ({counts?.has_whatsapp ?? 0})</option>
            <option value="no_email">No Email Found ({counts?.no_email ?? 0})</option>
            <option value="high_quality">High Fit 70+ ({counts?.high_quality ?? 0})</option>
            <option value="needs_review">Needs Check ({counts?.needs_review ?? 0})</option>
            <option value="excluded">Skipped / Excluded</option>
            <option value="sent">Already Sent</option>
            <option value="all">All Leads ({counts?.total ?? 0})</option>
          </select>
          <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} style={{ maxWidth: 165 }}>
            <option value="">All Categories</option>
            {availableCategories.map((c) => (
              <option key={c} value={c}>{formatIndustryLabel(c)}</option>
            ))}
          </select>
          <select value={outreachStatusFilter} onChange={(e) => setOutreachStatusFilter(e.target.value)} style={{ maxWidth: 130 }}>
            <option value="">All Status</option>
            <option value="new">New</option>
            <option value="contacted">Contacted</option>
            <option value="interested">Interested</option>
            <option value="not_interested">Not Interested</option>
          </select>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, fontSize: 12 }}>
          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
            <button
              className="btn"
              style={{ padding: "4px 10px", fontSize: 12 }}
              onClick={() => {
                const eligibleIndices = leads.filter((l) => l.eligible).map((l) => l.index);
                setCheckedIndices(new Set(eligibleIndices));
              }}
            >
              Select Ready
            </button>
            {checkedIndices.size > 0 && (
              <button className="btn ghost" style={{ padding: "4px 8px", fontSize: 12 }} onClick={() => setCheckedIndices(new Set())}>
                Clear ({checkedIndices.size})
              </button>
            )}
            {leads.length > 0 && (
              <>
                <button type="button" className="btn ghost" style={{ padding: "4px 8px", fontSize: 12 }} onClick={() => downloadFiltered("xlsx")}>
                  Download Excel
                </button>
                <button type="button" className="btn ghost" style={{ padding: "4px 8px", fontSize: 12 }} onClick={() => downloadFiltered("csv")}>
                  Download CSV
                </button>
              </>
            )}
          </div>
          <span style={{ color: "var(--muted)", whiteSpace: "nowrap" }}>
            {leads.length} of {totalCount} leads
          </span>
        </div>
      </div>

      <div className="table-wrap">
        {leads.length === 0 && busy ? (
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "14px 16px", borderBottom: "1px solid var(--border)", color: "var(--muted)", fontSize: 13 }}>
              <span className="spinner" />
              <span>Loading saved leads...</span>
            </div>
            <table>
              <tbody>
                {[1, 2, 3, 4, 5, 6].map((n) => (
                  <tr key={n}>
                    <td style={{ width: 28 }}><div className="skeleton-bar" style={{ width: 14, height: 14 }} /></td>
                    <td>
                      <div className="skeleton-bar" style={{ width: "68%", marginBottom: 6 }} />
                      <div className="skeleton-bar" style={{ width: "45%", height: 9 }} />
                    </td>
                    <td>
                      <div className="skeleton-bar" style={{ width: "55%", marginBottom: 6 }} />
                      <div className="skeleton-bar" style={{ width: "38%", height: 9 }} />
                    </td>
                    <td>
                      <div className="skeleton-bar" style={{ width: "75%", marginBottom: 6 }} />
                      <div className="skeleton-bar" style={{ width: "50%", height: 9 }} />
                    </td>
                    <td><div className="skeleton-bar" style={{ width: 54, height: 18, borderRadius: 999 }} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : leads.length === 0 ? (
          <div className="empty-state">
            <div style={{ fontSize: 15, fontWeight: 600, color: "var(--text)" }}>
              {selectedFile ? "No leads match this filter" : "No batch selected"}
            </div>
            <div style={{ fontSize: 13, maxWidth: 320 }}>
              {selectedFile
                ? "Try switching the filter to All Leads or WhatsApp Available."
                : "Select a saved batch from the left or generate a new batch of local businesses."}
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              {selectedFile && filterMode !== "all" && (
                <button className="btn" onClick={() => setFilterMode("all")}>
                  Show All Leads
                </button>
              )}
              {!selectedFile && (
                <button className="btn primary" onClick={onOpenGenerate}>
                  + New Lead Batch
                </button>
              )}
            </div>
          </div>
        ) : (
          <table>
            <thead>
              <tr>
                <th style={{ width: 28 }}></th>
                <th>Business</th>
                <th>Location</th>
                <th>Contact</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {leads.map((l) => {
                const d = draftsByIndex[l.index];
                async function downloadFiltered(kind) {
    const filterSlugMap = {
      eligible: "email_ready",
      has_email: "has_email",
      verified_email: "verified_email",
      email_and_whatsapp: "email_and_whatsapp",
      has_whatsapp: "whatsapp_available",
      no_email: "no_email",
      high_quality: "high_fit_70plus",
      needs_review: "needs_check",
      excluded: "excluded",
      sent: "already_sent",
      all: "all",
    };
    const parts = [
      selectedFile === "__all__" ? "all_leads" : (selectedFile || "leads").replace(/\.xlsx$/i, ""),
      filterSlugMap[filterMode] || filterMode || "all",
    ];
    if (categoryFilter) parts.push(categoryFilter.replace(/[^a-z0-9]+/gi, "_"));
    if (outreachStatusFilter) parts.push(outreachStatusFilter);
    if (search.trim()) parts.push("search");
    parts.push(new Date().toISOString().slice(0, 10));

    const stem = parts.filter(Boolean).join("_").toLowerCase();
    const dlName = `${stem}.${kind}`;
    const res = await fetch("/api/exports/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, name: stem, leads }),
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = dlName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  return (
                  <tr
                    key={l.index}
                    className={`lead-row ${activeIndex === l.index ? "selected-preview" : ""}`}
                    onClick={() => onSelectLead(l.index)}
                  >
                    <td onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={checkedIndices.has(l.index)}
                        onChange={() =>
                          setCheckedIndices((prev) => {
                            const next = new Set(prev);
                            if (next.has(l.index)) next.delete(l.index);
                            else next.add(l.index);
                            return next;
                          })
                        }
                      />
                    </td>
                    <td>
                      <div style={{ fontWeight: 600, display: "flex", alignItems: "center", gap: 6 }}>
                        <span>{l.short_name || l.business}</span>
                        <ScorePill score={l.quality_score} />
                      </div>
                      <div style={{ fontSize: 11, color: "var(--muted)" }}>{l.why || "Needs website check"}</div>
                    </td>
                    <td>
                      <div>{formatCategoryLabel(l.category || l.industry)}</div>
                      <div style={{ fontSize: 11, color: "var(--muted)" }}>{l.city}</div>
                    </td>
                    <td className="email-cell" title={l.email || ""}>
                      <div>{l.email || <span style={{ color: "var(--muted)" }}>No email</span>}</div>
                      {l.whatsapp_number && (
                        <div style={{ fontSize: 11, color: "#34d399" }}>
                          WA: +{l.whatsapp_number}
                        </div>
                      )}
                    </td>
                    <td>
                      <LeadStatusPill lead={l} draft={d} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
