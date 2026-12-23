import React, { useState } from "react";
import { formatSourceLabel } from "../services/api";

export default function GenerateModal({
  open,
  onClose,
  rotation,
  busy,
  genCategory,
  setGenCategory,
  genCustomCategory,
  setGenCustomCategory,
  genCity,
  setGenCity,
  genCustomCity,
  setGenCustomCity,
  genSource,
  setGenSource,
  genVertical,
  setGenVertical,
  genLimit,
  setGenLimit,
  genEnrichCap,
  setGenEnrichCap,
  genExcludeSeen,
  setGenExcludeSeen,
  genEmailOnly,
  setGenEmailOnly,
  genNoQualify,
  setGenNoQualify,
  onGenerate,
}) {
  const [showAdvanced, setShowAdvanced] = useState(false);

  if (!open) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0, fontSize: 16 }}>Find New Business Leads</h3>
          <button className="btn ghost" style={{ padding: "4px 8px" }} onClick={onClose}>
            ×
          </button>
        </div>

        {rotation ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ color: "var(--muted)", fontSize: 12 }}>Business Type</span>
              <select value={genCategory} onChange={(e) => setGenCategory(e.target.value)}>
                <option value="">Auto ({rotation.planned.category})</option>
                <option value="startup">Startups &amp; Tech Companies</option>
                <option value="marketing agency">Independent Agencies</option>
                <option value="ecommerce">Emerging Brands / Online Stores</option>
                <option value="consulting">B2B / Consulting Firms</option>
                {(rotation.categories || []).map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
                <option value="__custom__">Other business type...</option>
              </select>
            </label>
            {genCategory === "__custom__" && (
              <input
                type="text"
                placeholder="e.g. dentist, interior designer, clinic"
                value={genCustomCategory}
                onChange={(e) => setGenCustomCategory(e.target.value)}
              />
            )}

            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ color: "var(--muted)", fontSize: 12 }}>City / Market</span>
              <select value={genCity} onChange={(e) => setGenCity(e.target.value)}>
                <option value="">Auto ({rotation.planned.city})</option>
                {(rotation.config?.cities || []).map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
                <option value="__custom__">Custom city...</option>
              </select>
            </label>
            {genCity === "__custom__" && (
              <input
                type="text"
                placeholder="e.g. Ahmedabad, Gujarat, India"
                value={genCustomCity}
                onChange={(e) => setGenCustomCity(e.target.value)}
              />
            )}

            <button
              type="button"
              className="btn ghost"
              style={{ alignSelf: "flex-start", padding: "4px 8px", fontSize: 12 }}
              onClick={() => setShowAdvanced((v) => !v)}
            >
              {showAdvanced ? "▾ Hide Advanced Options" : "▸ Advanced Options"}
            </button>

            {showAdvanced && (
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 8, padding: 10 }}>
                <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <span style={{ color: "var(--muted)", fontSize: 12 }}>Search Sources</span>
                  <select value={genSource} onChange={(e) => setGenSource(e.target.value)}>
                    <option value="">Auto ({formatSourceLabel(rotation.planned.source)})</option>
                    <option value="multi">All Sources Combined (Most Leads)</option>
                    <option value="overture">Deep Places Search (Overture)</option>
                    <option value="osm">Fast Map Search (OSM ~45s)</option>
                  </select>
                </label>
                <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <span style={{ color: "var(--muted)", fontSize: 12 }}>Service Focus</span>
                  <select value={genVertical} onChange={(e) => setGenVertical(e.target.value)}>
                    <option value="">Auto ({rotation.planned.vertical})</option>
                    {(rotation.verticals || []).map((v) => (
                      <option key={v} value={v}>{v.replace(/_/g, " ")}</option>
                    ))}
                  </select>
                </label>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: 12 }}>Max Leads</span>
                    <input type="number" min={1} max={500} value={genLimit} onChange={(e) => setGenLimit(e.target.value)} />
                  </label>
                  <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: 12 }}>Website Checks</span>
                    <input type="number" min={1} max={300} value={genEnrichCap} onChange={(e) => setGenEnrichCap(e.target.value)} />
                  </label>
                </div>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
                  <input type="checkbox" checked={Boolean(genNoQualify)} onChange={(e) => setGenNoQualify(e.target.checked)} />
                  Include all genuine businesses (even if they already have a decent website)
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
                  <input type="checkbox" checked={genExcludeSeen} onChange={(e) => setGenExcludeSeen(e.target.checked)} />
                  Skip businesses already saved in previous searches
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
                  <input type="checkbox" checked={!genEmailOnly} onChange={(e) => setGenEmailOnly(!e.target.checked)} />
                  Keep businesses without an email in &quot;Needs Email Found&quot; list
                </label>
              </div>
            )}
          </div>
        ) : (
          <div style={{ color: "var(--muted)", fontSize: 13 }}>Loading configuration...</div>
        )}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button
            className="btn primary"
            disabled={Boolean(busy) || !rotation}
            onClick={() => {
              onClose();
              onGenerate();
            }}
          >
            Start Lead Search
          </button>
        </div>
      </div>
    </div>
  );
}
