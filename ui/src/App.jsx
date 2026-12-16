import React, { useEffect, useMemo, useState } from "react";

async function apiJson(url, options) {
  const res = await fetch(url, options);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

export default function App() {
  const [tab, setTab] = useState("outreach");
  const [config, setConfig] = useState(null);
  const [exportsList, setExportsList] = useState([]);
  const [selectedFile, setSelectedFile] = useState("");
  const [leadsData, setLeadsData] = useState({ counts: {}, leads: [] });
  const [rotation, setRotation] = useState(null);
  const [sentLog, setSentLog] = useState([]);

  const [filterMode, setFilterMode] = useState("eligible");
  const [search, setSearch] = useState("");
  const [checkedIndices, setCheckedIndices] = useState(new Set());
  const [activeIndex, setActiveIndex] = useState(null);

  const [editMode, setEditMode] = useState("draft"); // "draft" | "template"
  const [subjectTemplate, setSubjectTemplate] = useState("");
  const [bodyTemplate, setBodyTemplate] = useState("");
  const [draftsByIndex, setDraftsByIndex] = useState({});

  const [delaySec, setDelaySec] = useState(15);
  const [testTo, setTestTo] = useState("");
  const [autoGeminiOnSend, setAutoGeminiOnSend] = useState(false);
  const [genCategory, setGenCategory] = useState("");
  const [genCustomCategory, setGenCustomCategory] = useState("");
  const [genCity, setGenCity] = useState("");
  const [genCustomCity, setGenCustomCity] = useState("");
  const [genVertical, setGenVertical] = useState("");
  const [genSource, setGenSource] = useState("");
  const [genLimit, setGenLimit] = useState(200);
  const [genEnrichCap, setGenEnrichCap] = useState(50);
  const [genExcludeSeen, setGenExcludeSeen] = useState(true);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState(null);

  async function refreshAll(preferFile) {
    const [cfg, exp, rot, log] = await Promise.all([
      apiJson("/api/config"),
      apiJson("/api/exports"),
      apiJson("/api/rotation"),
      apiJson("/api/sent-log"),
    ]);
    setConfig(cfg);
    setExportsList(exp.files || []);
    setRotation(rot);
    setSentLog(log.rows || []);
    if (!subjectTemplate) setSubjectTemplate(cfg.default_no_site_subject || "");
    if (!bodyTemplate) setBodyTemplate(cfg.default_no_site_body || "");

    const target = preferFile || selectedFile || exp.files?.[0]?.name || "";
    if (target) {
      setSelectedFile(target);
      await loadFileLeads(target);
    }
  }

  async function loadFileLeads(filename) {
    setBusy("Loading leads...");
    try {
      const data = await apiJson(`/api/leads?file=${encodeURIComponent(filename)}`);
      setLeadsData(data);
      const nextChecked = new Set(
        (data.leads || []).filter((l) => l.eligible).map((l) => l.index)
      );
      setCheckedIndices(nextChecked);
      const first = (data.leads || []).find((l) => l.eligible) || data.leads?.[0] || null;
      setActiveIndex(first ? first.index : null);
      const initialDrafts = {};
      for (const l of data.leads || []) {
        initialDrafts[l.index] = {
          subject: l.default_subject,
          body: l.default_body,
          gemini: false,
        };
      }
      setDraftsByIndex(initialDrafts);
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    refreshAll().catch((err) => setNotice({ type: "error", text: err.message }));
  }, []);

  const filteredLeads = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (leadsData.leads || []).filter((l) => {
      if (filterMode === "eligible" && !l.eligible) return false;
      if (filterMode === "excluded" && l.eligible) return false;
      if (filterMode === "sent" && l.excluded_reason !== "already_sent") return false;
      if (!q) return true;
      return [l.business, l.category, l.city, l.email, l.why]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [leadsData.leads, filterMode, search]);

  const activeLead = useMemo(
    () => (leadsData.leads || []).find((l) => l.index === activeIndex) || null,
    [leadsData.leads, activeIndex]
  );

  const activeDraft = activeLead
    ? draftsByIndex[activeLead.index] || {
        subject: activeLead.default_subject,
        body: activeLead.default_body,
        gemini: false,
      }
    : { subject: "", body: "", gemini: false };

  function updateActiveDraft(patch) {
    if (!activeLead) return;
    setDraftsByIndex((prev) => ({
      ...prev,
      [activeLead.index]: { ...activeDraft, ...patch },
    }));
  }

  async function applyTemplateToSelected() {
    if (!activeLead) return;
    setBusy("Applying template...");
    setNotice(null);
    try {
      const targets = (leadsData.leads || []).filter(
        (l) => checkedIndices.has(l.index) || l.index === activeLead.index
      );
      const updates = {};
      for (const l of targets) {
        const res = await apiJson("/api/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            raw: l.raw,
            subject_template: subjectTemplate,
            body_template: bodyTemplate,
            use_gemini: false,
          }),
        });
        updates[l.index] = { subject: res.subject, body: res.body, gemini: false };
      }
      setDraftsByIndex((prev) => ({ ...prev, ...updates }));
      setEditMode("draft");
      setNotice({ type: "success", text: `Applied template to ${targets.length} lead(s).` });
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function customizeActiveWithGemini() {
    if (!activeLead) return;
    setBusy("Asking Gemini to customize email...");
    setNotice(null);
    try {
      const res = await apiJson("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ raw: activeLead.raw, use_gemini: true }),
      });
      updateActiveDraft({ subject: res.subject, body: res.body, gemini: res.used_gemini });
      setEditMode("draft");
      setNotice({
        type: res.used_gemini ? "success" : "error",
        text: res.used_gemini
          ? `Gemini customized draft for ${activeLead.business}.`
          : `Fallback to template (${res.error}).`,
      });
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function customizeAllSelectedWithGemini() {
    const targets = (leadsData.leads || []).filter((l) => checkedIndices.has(l.index));
    if (targets.length === 0) return;
    setBusy(`Asking Gemini to customize ${targets.length} selected lead(s)...`);
    setNotice(null);
    try {
      const updates = {};
      let okCount = 0;
      let lastErr = "";
      for (let i = 0; i < targets.length; i++) {
        const l = targets[i];
        setBusy(`Gemini customizing ${i + 1}/${targets.length}: ${l.business}...`);
        const res = await apiJson("/api/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ raw: l.raw, use_gemini: true }),
        });
        updates[l.index] = { subject: res.subject, body: res.body, gemini: res.used_gemini };
        if (res.used_gemini) okCount += 1;
        else if (res.error) lastErr = res.error;
      }
      setDraftsByIndex((prev) => ({ ...prev, ...updates }));
      setEditMode("draft");
      setNotice({
        type: okCount > 0 ? "success" : "error",
        text:
          okCount === targets.length
            ? `Gemini customized all ${okCount} selected lead(s).`
            : `Gemini customized ${okCount}/${targets.length} lead(s).${lastErr ? ` (${lastErr})` : ""}`,
      });
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function sendLeads({ isTest }) {
    const selected = (leadsData.leads || []).filter((l) => checkedIndices.has(l.index));
    const list = isTest ? (activeLead ? [activeLead] : selected.slice(0, 1)) : selected;
    if (list.length === 0) {
      setNotice({ type: "error", text: "No leads selected." });
      return;
    }
    if (isTest && !testTo.trim()) {
      setNotice({ type: "error", text: "Enter a Test To email address first." });
      return;
    }
    if (!isTest && !window.confirm(`Send ${list.length} email(s) via Gmail (${delaySec}s delay)?`)) {
      return;
    }

    setBusy(isTest ? "Sending test email..." : `Sending ${list.length} email(s)...`);
    setNotice(null);
    try {
      const latestDrafts = { ...draftsByIndex };
      if (!isTest && autoGeminiOnSend) {
        for (let i = 0; i < list.length; i++) {
          const l = list[i];
          if (!latestDrafts[l.index]?.gemini) {
            setBusy(`Gemini customizing ${i + 1}/${list.length}: ${l.business}...`);
            const gRes = await apiJson("/api/preview", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ raw: l.raw, use_gemini: true }),
            });
            latestDrafts[l.index] = {
              subject: gRes.subject,
              body: gRes.body,
              gemini: gRes.used_gemini,
            };
          }
        }
        setDraftsByIndex(latestDrafts);
        setBusy(`Sending ${list.length} email(s)...`);
      }

      const payload = {
        source_file: selectedFile,
        delay: Number(delaySec) || 0,
        test_to: isTest ? testTo.trim() : "",
        leads: list.map((l) => {
          const d = latestDrafts[l.index] || {};
          return {
            business: l.business,
            category: l.category,
            city: l.city,
            tier: l.tier,
            email: l.email,
            subject: d.subject || l.default_subject,
            body: d.body || l.default_body,
          };
        }),
      };
      const res = await apiJson("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const sentCount = (res.results || []).filter((r) => r.status === "sent").length;
      const failCount = (res.results || []).length - sentCount;
      const firstErr = (res.results || []).find((r) => r.error)?.error || "";
      setNotice({
        type: failCount > 0 ? "error" : "success",
        text: isTest
          ? `Test email ${sentCount ? "sent" : `failed: ${firstErr}`} (${testTo.trim()}).`
          : `Sent ${sentCount} email(s), failed ${failCount}.${firstErr ? ` First error: ${firstErr}` : ""}`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function generateDailyBatch() {
    const resolvedCategory = genCategory === "__custom__" ? genCustomCategory.trim() : genCategory;
    const resolvedCity = genCity === "__custom__" ? genCustomCity.trim() : genCity;
    setBusy("Generating leads (OSM ~45s, Overture ~2-6 min)...");
    setNotice(null);
    try {
      const res = await apiJson("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          category: resolvedCategory,
          city: resolvedCity,
          vertical: genVertical,
          source: genSource,
          limit: Number(genLimit) || 200,
          enrich_cap: Number(genEnrichCap) || 50,
          exclude_seen: genExcludeSeen,
        }),
      });
      const fileName = res.xlsx ? res.xlsx.split(/[\\/]/).pop() : "";
      setNotice({
        type: "success",
        text: `Generated ${res.lead_count} leads (${res.category} in ${res.city} via ${res.source}).`,
      });
      await refreshAll(fileName);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  function toggleRow(index) {
    setCheckedIndices((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">Leadgen Outreach UI</div>

        <div className="card">
          <h3>Environment</h3>
          <div className="pill-row">
            <span className={`pill ${config?.gmail_configured ? "ok" : "warn"}`}>
              Gmail: {config?.gmail_configured ? config.gmail_user : "Not configured"}
            </span>
            <span className={`pill ${config?.gemini_configured ? "ok" : "warn"}`}>
              Gemini: {config?.gemini_configured ? "Ready" : "Optional"}
            </span>
          </div>
        </div>

        <div className="card">
          <h3>Generate Leads</h3>
          {rotation?.planned ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12 }}>
              <label style={{ color: "var(--muted)" }}>
                Category
                <select
                  value={genCategory}
                  onChange={(e) => setGenCategory(e.target.value)}
                  style={{ width: "100%", marginTop: 2 }}
                >
                  <option value="">Today's Rotation ({rotation.planned.category})</option>
                  <option value="all">All Categories</option>
                  {(rotation.categories || []).map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                  <option value="__custom__">Custom...</option>
                </select>
              </label>
              {genCategory === "__custom__" && (
                <input
                  placeholder="e.g. bakery, jeweler"
                  value={genCustomCategory}
                  onChange={(e) => setGenCustomCategory(e.target.value)}
                />
              )}

              <label style={{ color: "var(--muted)" }}>
                City
                <select
                  value={genCity}
                  onChange={(e) => setGenCity(e.target.value)}
                  style={{ width: "100%", marginTop: 2 }}
                >
                  <option value="">Auto ({rotation.planned.city})</option>
                  {(rotation.config?.cities || []).map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                  <option value="__custom__">Custom city...</option>
                </select>
              </label>
              {genCity === "__custom__" && (
                <input
                  placeholder="e.g. Navsari, Gujarat, India"
                  value={genCustomCity}
                  onChange={(e) => setGenCustomCity(e.target.value)}
                />
              )}

              <label style={{ color: "var(--muted)" }}>
                Vertical
                <select
                  value={genVertical}
                  onChange={(e) => setGenVertical(e.target.value)}
                  style={{ width: "100%", marginTop: 2 }}
                >
                  <option value="">Auto ({rotation.planned.vertical})</option>
                  {(rotation.verticals || []).map((v) => (
                    <option key={v} value={v}>{v}</option>
                  ))}
                </select>
              </label>

              <label style={{ color: "var(--muted)" }}>
                Source
                <select
                  value={genSource}
                  onChange={(e) => setGenSource(e.target.value)}
                  style={{ width: "100%", marginTop: 2 }}
                >
                  <option value="">Auto ({rotation.planned.source})</option>
                  <option value="osm">osm (fast ~45s)</option>
                  <option value="overture">overture</option>
                </select>
              </label>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
                <label style={{ color: "var(--muted)" }}>
                  Total Limit
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={genLimit}
                    onChange={(e) => setGenLimit(e.target.value)}
                    style={{ width: "100%", marginTop: 2 }}
                  />
                </label>
                <label style={{ color: "var(--muted)" }}>
                  Enrich Cap
                  <input
                    type="number"
                    min={1}
                    max={500}
                    value={genEnrichCap}
                    onChange={(e) => setGenEnrichCap(e.target.value)}
                    style={{ width: "100%", marginTop: 2 }}
                  />
                </label>
              </div>

              <label style={{ display: "flex", alignItems: "center", gap: 6, color: "var(--muted)", marginTop: 2 }}>
                <input
                  type="checkbox"
                  checked={genExcludeSeen}
                  onChange={(e) => setGenExcludeSeen(e.target.checked)}
                />
                Skip already-seen leads
              </label>
            </div>
          ) : (
            <div style={{ fontSize: 12, color: "var(--muted)" }}>Loading...</div>
          )}
          <button
            className="btn primary"
            style={{ width: "100%", marginTop: 10 }}
            disabled={Boolean(busy)}
            onClick={generateDailyBatch}
          >
            Generate Leads
          </button>
        </div>

        <div className="card" style={{ flex: 1 }}>
          <h3>Excel Exports ({exportsList.length})</h3>
          <div className="export-list">
            {exportsList.map((f) => (
              <button
                key={f.name}
                className={`export-item ${selectedFile === f.name ? "active" : ""}`}
                onClick={() => {
                  setSelectedFile(f.name);
                  loadFileLeads(f.name).catch((e) => setNotice({ type: "error", text: e.message }));
                }}
              >
                <div className="export-name">{f.name}</div>
                <div className="export-meta">
                  {f.size_kb} KB {f.has_crm_csv ? "• CRM paired" : "• XLSX only"}
                </div>
              </button>
            ))}
          </div>
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <div className="tabs">
            <button
              className={`btn ${tab === "outreach" ? "active" : ""}`}
              onClick={() => setTab("outreach")}
            >
              Outreach & Preview
            </button>
            <button
              className={`btn ${tab === "sent" ? "active" : ""}`}
              onClick={() => setTab("sent")}
            >
              Sent Log ({sentLog.length})
            </button>
          </div>
          <div className="stats">
            <span>File: <strong>{selectedFile || "—"}</strong></span>
            <span>Total: {leadsData.counts?.total ?? 0}</span>
            <span>Eligible: {leadsData.counts?.eligible ?? 0}</span>
            <span>Selected: {checkedIndices.size}</span>
          </div>
        </div>

        {busy && <div className="banner">{busy}</div>}
        {notice && <div className={`banner ${notice.type}`}>{notice.text}</div>}

        {tab === "outreach" ? (
          <div className="workspace">
            <div>
              <div className="toolbar">
                {["eligible", "excluded", "sent", "all"].map((m) => (
                  <button
                    key={m}
                    className={`btn ${filterMode === m ? "active" : ""}`}
                    onClick={() => setFilterMode(m)}
                  >
                    {m.charAt(0).toUpperCase() + m.slice(1)}
                  </button>
                ))}
                <input
                  type="text"
                  placeholder="Search business, city, email..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  style={{ flex: 1, minWidth: 160 }}
                />
                <button
                  className="btn"
                  onClick={() =>
                    setCheckedIndices(
                      new Set(filteredLeads.filter((l) => l.eligible).map((l) => l.index))
                    )
                  }
                >
                  Select Eligible
                </button>
                <button className="btn" onClick={() => setCheckedIndices(new Set())}>
                  Clear
                </button>
              </div>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th style={{ width: 28 }}></th>
                      <th>Tier</th>
                      <th>Business</th>
                      <th>Category / City</th>
                      <th>Email</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredLeads.map((l) => (
                      <tr
                        key={l.index}
                        className={`lead-row ${activeIndex === l.index ? "selected-preview" : ""}`}
                        onClick={() => setActiveIndex(l.index)}
                      >
                        <td onClick={(e) => e.stopPropagation()}>
                          <input
                            type="checkbox"
                            checked={checkedIndices.has(l.index)}
                            onChange={() => toggleRow(l.index)}
                          />
                        </td>
                        <td>
                          <span className={`tier-badge tier-${l.tier}`}>{l.tier || "—"}</span>
                        </td>
                        <td>
                          <div style={{ fontWeight: 600 }}>{l.business}</div>
                          <div style={{ fontSize: 11, color: "var(--muted)" }}>{l.why}</div>
                        </td>
                        <td>
                          <div>{l.category}</div>
                          <div style={{ fontSize: 11, color: "var(--muted)" }}>{l.city}</div>
                        </td>
                        <td style={{ wordBreak: "break-all" }}>{l.email || "—"}</td>
                        <td>
                          {l.eligible ? (
                            <span className="pill ok">eligible</span>
                          ) : (
                            <span className="pill bad">{l.excluded_reason}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="preview-pane">
              <div className="tabs" style={{ width: "100%", display: "flex", gap: 6 }}>
                <button
                  className={`btn ${editMode === "draft" ? "active" : ""}`}
                  style={{ flex: 1 }}
                  onClick={() => setEditMode("draft")}
                >
                  This Lead&apos;s Email
                </button>
                <button
                  className={`btn ${editMode === "template" ? "active" : ""}`}
                  style={{ flex: 1 }}
                  onClick={() => setEditMode("template")}
                >
                  Bulk Template (All Leads)
                </button>
              </div>

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 6,
                  padding: "6px 8px",
                  borderRadius: 8,
                  background: "rgba(16, 185, 129, 0.08)",
                  border: "1px solid rgba(16, 185, 129, 0.25)",
                  flexWrap: "wrap",
                }}
              >
                <span style={{ fontSize: 11, fontWeight: 600, color: "#34d399" }}>
                  Gemini AI
                </span>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    className="btn"
                    style={{ padding: "4px 9px", fontSize: 12 }}
                    disabled={!activeLead || Boolean(busy)}
                    onClick={customizeActiveWithGemini}
                    title="Rewrite only the currently previewed lead with Gemini"
                  >
                    Rewrite This Lead
                  </button>
                  <button
                    className="btn"
                    style={{ padding: "4px 9px", fontSize: 12 }}
                    disabled={checkedIndices.size === 0 || Boolean(busy)}
                    onClick={customizeAllSelectedWithGemini}
                    title="Rewrite every checked lead with Gemini"
                  >
                    Rewrite All Selected ({checkedIndices.size})
                  </button>
                </div>
              </div>

              {editMode === "draft" ? (
                activeLead ? (
                  <>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        fontSize: 12,
                        color: "var(--muted)",
                        flexWrap: "wrap",
                      }}
                    >
                      <span>
                        To: <strong style={{ color: "var(--text)" }}>{activeLead.email || "No email"}</strong>{" "}
                        ({activeLead.business})
                      </span>
                      <span
                        className={`pill ${
                          activeDraft.gemini ? "ok" : draftsByIndex[activeLead.index] ? "warn" : ""
                        }`}
                      >
                        {activeDraft.gemini
                          ? "Gemini AI"
                          : draftsByIndex[activeLead.index]
                          ? "Custom Edited"
                          : "Standard Template"}
                      </span>
                    </div>
                    <div>
                      <div className="field-label">Subject</div>
                      <input
                        type="text"
                        style={{ width: "100%" }}
                        value={activeDraft.subject}
                        onChange={(e) => updateActiveDraft({ subject: e.target.value })}
                      />
                    </div>
                    <div>
                      <div className="field-label">Body</div>
                      <textarea
                        rows={11}
                        value={activeDraft.body}
                        onChange={(e) => updateActiveDraft({ body: e.target.value })}
                      />
                    </div>
                  </>
                ) : (
                  <div style={{ color: "var(--muted)" }}>Select a lead row to preview.</div>
                )
              ) : (
                <>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>
                    Tokens: {"{name}"}, {"{category_label}"}, {"{city}"}, {"{website}"}, {"{issue_plain}"}, {"{sender}"}
                  </div>
                  <div>
                    <div className="field-label">Subject Template</div>
                    <input
                      type="text"
                      style={{ width: "100%" }}
                      value={subjectTemplate}
                      onChange={(e) => setSubjectTemplate(e.target.value)}
                    />
                  </div>
                  <div>
                    <div className="field-label">Body Template</div>
                    <textarea
                      rows={10}
                      value={bodyTemplate}
                      onChange={(e) => setBodyTemplate(e.target.value)}
                    />
                  </div>
                  <button className="btn" disabled={Boolean(busy)} onClick={applyTemplateToSelected}>
                    Apply Template to Selected Leads
                  </button>
                </>
              )}

              <div className="card" style={{ marginTop: 4 }}>
                <h3>Manual Send Controls</h3>
                <div className="toolbar" style={{ marginBottom: 8 }}>
                  <label style={{ fontSize: 12, color: "var(--muted)" }}>
                    Delay (s):{" "}
                    <input
                      type="number"
                      min={0}
                      max={120}
                      value={delaySec}
                      onChange={(e) => setDelaySec(e.target.value)}
                      style={{ width: 64 }}
                    />
                  </label>
                  <input
                    type="email"
                    placeholder="Test recipient email (optional)"
                    value={testTo}
                    onChange={(e) => setTestTo(e.target.value)}
                    style={{ flex: 1 }}
                  />
                  <button
                    className="btn"
                    disabled={Boolean(busy) || !config?.gmail_configured}
                    onClick={() => sendLeads({ isTest: true })}
                  >
                    Send Test
                  </button>
                </div>
                <label
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 12,
                    color: "var(--muted)",
                    marginBottom: 8,
                  }}
                >
                  <input
                    type="checkbox"
                    checked={autoGeminiOnSend}
                    onChange={(e) => setAutoGeminiOnSend(e.target.checked)}
                  />
                  Auto-customize all selected with Gemini before sending
                </label>
                <button
                  className="btn primary"
                  style={{ width: "100%" }}
                  disabled={Boolean(busy) || checkedIndices.size === 0 || !config?.gmail_configured}
                  onClick={() => sendLeads({ isTest: false })}
                >
                  {config?.gmail_configured
                    ? `Send Selected via Gmail (${checkedIndices.size})`
                    : "Configure D:\\leadgen\\.env to Enable Sending"}
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Business</th>
                  <th>Email</th>
                  <th>Subject</th>
                  <th>Status</th>
                  <th>Source File</th>
                </tr>
              </thead>
              <tbody>
                {sentLog.map((r, i) => (
                  <tr key={i}>
                    <td style={{ whiteSpace: "nowrap" }}>{(r.timestamp || "").slice(0, 19)}</td>
                    <td>{r.business}</td>
                    <td>{r.email}</td>
                    <td>{r.subject}</td>
                    <td>
                      <span className={`pill ${r.status === "sent" ? "ok" : "bad"}`}>
                        {r.status}
                      </span>
                    </td>
                    <td>{r.source_file}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
