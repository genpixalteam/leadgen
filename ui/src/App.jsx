import React, { useEffect, useMemo, useState } from "react";

async function apiJson(url, options) {
  const res = await fetch(url, options);
  const rawText = await res.text();
  let data = null;
  if (rawText && rawText.trim()) {
    try {
      data = JSON.parse(rawText);
    } catch {
      if (!res.ok) {
        console.error(`[API Error] ${options?.method || "GET"} ${url} -> ${res.status}:`, rawText);
        throw new Error(`HTTP ${res.status}: ${rawText.slice(0, 200)}`);
      }
      throw new Error(`HTTP ${res.status}: ${rawText.slice(0, 200)}`);
    }
  }
  if (!res.ok) {
    const msg = (data && (data.error || data.detail)) || `HTTP ${res.status}`;
    console.error(`[API Error] ${options?.method || "GET"} ${url} -> ${res.status}:`, data);
    throw new Error(msg);
  }
  if (!data) {
    throw new Error(`Empty response from server (HTTP ${res.status})`);
  }
  return data;
}

const WEEKDAYS = [
  { id: 0, label: "Mon" },
  { id: 1, label: "Tue" },
  { id: 2, label: "Wed" },
  { id: 3, label: "Thu" },
  { id: 4, label: "Fri" },
  { id: 5, label: "Sat" },
  { id: 6, label: "Sun" },
];

export default function App() {
  const [tab, setTab] = useState("outreach");
  const [config, setConfig] = useState(null);
  const [settings, setSettings] = useState(null);
  const [exportsList, setExportsList] = useState([]);
  const [selectedFile, setSelectedFile] = useState("");
  const [leadsData, setLeadsData] = useState({ counts: {}, leads: [] });
  const [rotation, setRotation] = useState(null);
  const [sentLog, setSentLog] = useState([]);
  const [queueData, setQueueData] = useState({ items: [], sent_today: 0, daily_cap: 20, overdue_count: 0 });
  const [suppressionList, setSuppressionList] = useState([]);

  const [filterMode, setFilterMode] = useState("eligible");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [outreachStatusFilter, setOutreachStatusFilter] = useState("");
  const [analytics, setAnalytics] = useState(null);
  const [waDraftOverride, setWaDraftOverride] = useState("");
  const [search, setSearch] = useState("");
  const [checkedIndices, setCheckedIndices] = useState(new Set());
  const [activeIndex, setActiveIndex] = useState(null);

  const [previewMode, setPreviewMode] = useState("edit"); // "edit" | "desktop" | "mobile" | "plain"
  const [renderedPreview, setRenderedPreview] = useState({ html: "", plain: "", warnings: [], leadIndex: null });
  const [draftsByIndex, setDraftsByIndex] = useState({});

  const [delaySec, setDelaySec] = useState(60);
  const [testTo, setTestTo] = useState("");
  const [newSuppressEmail, setNewSuppressEmail] = useState("");
  const [newSuppressReason, setNewSuppressReason] = useState("manual");

  const [editingQueueId, setEditingQueueId] = useState(null);
  const [editingQueueSubject, setEditingQueueSubject] = useState("");
  const [editingQueueBody, setEditingQueueBody] = useState("");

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
  const [genProgress, setGenProgress] = useState(null);
  const [notice, setNotice] = useState(null);

  async function refreshAll(preferFile) {
    const [cfg, setRes, exp, rot, log, qRes, supRes] = await Promise.all([
      apiJson("/api/config"),
      apiJson("/api/settings"),
      apiJson("/api/exports"),
      apiJson("/api/rotation"),
      apiJson("/api/sent-log"),
      apiJson("/api/queue"),
      apiJson("/api/suppression"),
    ]);
    setConfig(cfg);
    setSettings(setRes.settings);
    setExportsList(exp.files || []);
    setRotation(rot);
    setSentLog(log.rows || []);
    setQueueData(qRes);
    setSuppressionList(supRes.items || []);

    const target = "__all__";
    setSelectedFile(target);
    await loadFileLeads(target);
  }

  async function loadFileLeads(filename) {
    setBusy("Loading leads...");
    try {
      const data = await apiJson(`/api/leads?file=${encodeURIComponent(filename)}`);
      setLeadsData(data);
      setCheckedIndices(new Set());
      const first = (data.leads || []).find((l) => l.eligible) || data.leads?.[0] || null;
      setActiveIndex(first ? first.index : null);
      const initialDrafts = {};
      for (const l of data.leads || []) {
        initialDrafts[l.index] = {
          subject: l.default_subject,
          body: l.default_body,
          gemini: false,
          approved: false,
        };
      }
      setDraftsByIndex(initialDrafts);
    } finally {
      setBusy("");
    }
  }

  async function loadAnalytics() {
    try {
      const data = await apiJson("/api/crm/analytics");
      setAnalytics(data);
    } catch {
      // ignore if DB empty
    }
  }

  async function enrichSingleLead(leadId) {
    if (!leadId) return;
    setBusy("Enriching contact pages & emails...");
    setNotice(null);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_id: leadId }),
      });
      const updated = res.enriched?.[0];
      setNotice({
        type: "success",
        text: updated?.primary_email
          ? `Found email: ${updated.primary_email} (${updated.contact_status})`
          : `Enrichment complete (${updated?.contact_status || "EMAIL_NOT_FOUND"}).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function markLeadStatus(leadId, status, channel = "manual") {
    if (!leadId) return;
    setBusy(`Marking lead as ${status}...`);
    try {
      await apiJson("/api/crm/status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_id: leadId, status, channel }),
      });
      setNotice({ type: "success", text: `Lead marked as ${status.replace("_", " ")}.` });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function deleteExportFile(filename, deleteAll = false) {
    const msg = deleteAll
      ? "Delete ALL export files (.xlsx, .csv, .json) from data/exports?"
      : `Delete ${filename} and its paired CSV/JSON files?`;
    if (!window.confirm(msg)) return;
    setBusy(deleteAll ? "Deleting all exports..." : `Deleting ${filename}...`);
    setNotice(null);
    try {
      const res = await apiJson("/api/exports/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(deleteAll ? { all: true } : { file: filename }),
      });
      if (deleteAll || selectedFile === filename) {
        setSelectedFile("");
        setLeadsData({ counts: {}, leads: [] });
        setActiveIndex(null);
      }
      setNotice({ type: "success", text: `Deleted ${res.deleted?.length || 0} file(s).` });
      await refreshAll(deleteAll || selectedFile === filename ? "" : selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function deleteSentLogEntry(entry, deleteAll = false) {
    const msg = deleteAll
      ? "Clear ALL entries from Sent Log?"
      : `Remove ${entry.email} (${entry.business}) from Sent Log?`;
    if (!window.confirm(msg)) return;
    setBusy(deleteAll ? "Clearing sent log..." : "Removing sent entry...");
    setNotice(null);
    try {
      const res = await apiJson("/api/sent-log/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          deleteAll ? { all: true } : { timestamp: entry.timestamp, email: entry.email }
        ),
      });
      setNotice({ type: "success", text: `Removed ${res.removed || 0} sent log entry(ies).` });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    refreshAll().catch((err) => setNotice({ type: "error", text: err.message }));
    loadAnalytics();
  }, []);

  const availableCategories = useMemo(() => {
    const s = new Set();
    for (const l of leadsData.leads || []) {
      if (l.category) s.add(l.category);
    }
    return Array.from(s).sort();
  }, [leadsData.leads]);

  const filteredLeads = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (leadsData.leads || []).filter((l) => {
      if (filterMode === "eligible" && !l.eligible) return false;
      if (filterMode === "needs_review" && l.excluded_reason !== "needs_review") return false;
      if (filterMode === "excluded" && l.eligible) return false;
      if (filterMode === "sent" && l.excluded_reason !== "already_sent") return false;
      if (filterMode === "has_email" && !l.email) return false;
      if (filterMode === "no_email" && l.email) return false;
      if (filterMode === "has_whatsapp" && !l.whatsapp_number) return false;
      if (filterMode === "high_quality" && Number(l.quality_score || 0) < 70) return false;
      if (filterMode === "no_contact" && l.contact_status !== "NO_CONTACT_INFO") return false;
      if (categoryFilter && l.category !== categoryFilter) return false;
      if (outreachStatusFilter && (l.outreach_status || "new") !== outreachStatusFilter) return false;
      if (!q) return true;
      return [l.business, l.short_name, l.category, l.city, l.email, l.phone, l.why]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [leadsData.leads, filterMode, categoryFilter, outreachStatusFilter, search]);

  const activeLead = useMemo(
    () => (leadsData.leads || []).find((l) => l.index === activeIndex) || null,
    [leadsData.leads, activeIndex]
  );

  const activeDraft = activeLead
    ? draftsByIndex[activeLead.index] || {
        subject: activeLead.default_subject,
        body: activeLead.default_body,
        gemini: false,
        approved: false,
      }
    : { subject: "", body: "", gemini: false, approved: false };

  function updateActiveDraft(patch, { resetApproval = true } = {}) {
    if (!activeLead) return;
    setDraftsByIndex((prev) => {
      const cur = prev[activeLead.index] || activeDraft;
      const nextApproved = resetApproval && ("subject" in patch || "body" in patch) ? false : cur.approved;
      return {
        ...prev,
        [activeLead.index]: { ...cur, ...patch, approved: "approved" in patch ? patch.approved : nextApproved },
      };
    });
  }

  async function deleteExportFile(filename, deleteAll = false) {
    const msg = deleteAll
      ? "Delete ALL export files (.xlsx, .csv, .json) from data/exports?"
      : `Delete ${filename} and its paired CSV/JSON files?`;
    if (!window.confirm(msg)) return;
    setBusy(deleteAll ? "Deleting all exports..." : `Deleting ${filename}...`);
    setNotice(null);
    try {
      const res = await apiJson("/api/exports/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(deleteAll ? { all: true } : { file: filename }),
      });
      if (deleteAll || selectedFile === filename) {
        setSelectedFile("");
        setLeadsData({ counts: {}, leads: [] });
        setActiveIndex(null);
      }
      setNotice({ type: "success", text: `Deleted ${res.deleted?.length || 0} file(s).` });
      await refreshAll(deleteAll || selectedFile === filename ? "" : selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function deleteSentLogEntry(entry, deleteAll = false) {
    const msg = deleteAll
      ? "Clear ALL entries from Sent Log?"
      : `Remove ${entry.email} (${entry.business}) from Sent Log?`;
    if (!window.confirm(msg)) return;
    setBusy(deleteAll ? "Clearing sent log..." : "Removing sent entry...");
    setNotice(null);
    try {
      const res = await apiJson("/api/sent-log/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          deleteAll ? { all: true } : { timestamp: entry.timestamp, email: entry.email }
        ),
      });
      setNotice({ type: "success", text: `Removed ${res.removed || 0} sent log entry(ies).` });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    if (!activeLead) {
      setRenderedPreview({ html: "", plain: "", warnings: [], leadIndex: null });
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    const delayMs = renderedPreview.leadIndex === activeLead.index ? 150 : 0;
    const timer = setTimeout(() => {
      apiJson("/api/render-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({
          subject: activeDraft.subject,
          body: activeDraft.body,
          business: activeLead.business,
          short_name: activeLead.short_name,
        }),
      })
        .then((res) => {
          if (!cancelled) {
            setRenderedPreview({ ...res, leadIndex: activeLead.index });
          }
        })
        .catch(() => {});
    }, delayMs);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      controller.abort();
    };
  }, [activeLead?.index, activeDraft.subject, activeDraft.body, previewMode]);

  async function customizeActiveWithGemini() {
    if (!activeLead) return;
    setBusy("Asking Gemini to rewrite (strict validator)...");
    setNotice(null);
    try {
      const res = await apiJson("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ raw: activeLead.raw, use_gemini: true }),
      });
      updateActiveDraft({ subject: res.subject, body: res.body, gemini: res.used_gemini, approved: false });
      setNotice({
        type: res.used_gemini ? "success" : "error",
        text: res.used_gemini
          ? `Gemini rewrote draft for ${activeLead.short_name}. Please review & approve.`
          : `Kept deterministic template (${res.error}).`,
      });
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function queueApprovedLeads() {
    const selected = (leadsData.leads || []).filter((l) => checkedIndices.has(l.index));
    const approvedList = selected.filter((l) => draftsByIndex[l.index]?.approved && !l.needs_review);
    if (approvedList.length === 0) {
      setNotice({ type: "error", text: "No approved eligible leads selected. Approve each email's final text first." });
      return;
    }
    setBusy(`Queueing ${approvedList.length} approved email(s)...`);
    setNotice(null);
    try {
      const res = await apiJson("/api/queue/enqueue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          leads: approvedList.map((l) => {
            const d = draftsByIndex[l.index];
            return {
              business: l.business,
              short_name: l.short_name,
              category: l.category,
              industry: l.industry,
              city: l.city,
              tier: l.tier,
              email: l.email,
              owner_name: l.owner_name,
              needs_review: l.needs_review,
              subject: d.subject,
              body: d.body,
              approved: d.approved,
            };
          }),
        }),
      });
      const qCount = res.queued?.length || 0;
      const errCount = res.errors?.length || 0;
      setNotice({
        type: errCount > 0 && qCount === 0 ? "error" : "success",
        text: `Queued ${qCount} email(s).${errCount ? ` Skipped ${errCount}: ${res.errors[0].error}` : ""}`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  const wordCount = activeDraft.body ? activeDraft.body.trim().split(/\s+/).filter(Boolean).length : 0;
  const subjLen = (activeDraft.subject || "").trim().length;
  const activeWarnings = !activeLead
    ? []
    : renderedPreview.leadIndex === activeLead.index
      ? renderedPreview.warnings || []
      : activeLead.warnings || [];
  const hasEmptySubjectOrBody = !activeDraft.subject?.trim() || !activeDraft.body?.trim();
  const hasLengthError = subjLen >= 45 || wordCount >= 80;
  const hasCopyWarnings = activeWarnings.length > 0;
  const cannotApproveActive =
    !activeLead ||
    activeLead.needs_review ||
    hasEmptySubjectOrBody ||
    hasLengthError ||
    hasCopyWarnings;
  const cannotSendTestActive =
    !activeLead ||
    hasEmptySubjectOrBody ||
    hasLengthError ||
    hasCopyWarnings;

  function approveActive(approvedValue) {
    if (!activeLead) return;
    if (approvedValue && cannotApproveActive) {
      setNotice({
        type: "error",
        text: "Cannot approve: ensure subject and body are non-empty, within limits (<45 chars, <80 words), and have no copy warnings.",
      });
      return;
    }
    updateActiveDraft({ approved: Boolean(approvedValue) }, { resetApproval: false });
  }

  function approveAndNext() {
    if (cannotApproveActive) {
      setNotice({
        type: "error",
        text: "Cannot approve: ensure subject and body are non-empty, within limits (<45 chars, <80 words), and have no copy warnings.",
      });
      return;
    }
    const nextDrafts = {
      ...draftsByIndex,
      [activeLead.index]: { ...activeDraft, approved: true },
    };
    setDraftsByIndex(nextDrafts);
    const nextLead = filteredLeads.find(
      (l) => l.index !== activeLead.index && checkedIndices.has(l.index) && !l.needs_review && !nextDrafts[l.index]?.approved
    );
    if (nextLead) {
      setActiveIndex(nextLead.index);
    }
  }

  function approveAllChecked() {
    const updates = {};
    let count = 0;
    let skipped = 0;
    for (const l of leadsData.leads || []) {
      if (checkedIndices.has(l.index) && !l.needs_review && l.eligible) {
        const cur = draftsByIndex[l.index] || {
          subject: l.default_subject,
          body: l.default_body,
          gemini: false,
        };
        const subjTrim = (cur.subject || "").trim();
        const bodyTrim = (cur.body || "").trim();
        const wc = bodyTrim ? bodyTrim.split(/\s+/).filter(Boolean).length : 0;
        const rowWarnings =
          activeLead?.index === l.index
            ? activeWarnings
            : cur.subject === l.default_subject && cur.body === l.default_body
              ? l.warnings || []
              : [];
        if (subjTrim && bodyTrim && subjTrim.length < 45 && wc < 80 && rowWarnings.length === 0) {
          updates[l.index] = { ...cur, approved: true };
          count += 1;
        } else {
          skipped += 1;
        }
      }
    }
    setDraftsByIndex((prev) => ({ ...prev, ...updates }));
    setNotice({
      type: count === 0 && skipped > 0 ? "error" : "success",
      text: `Approved ${count} checked lead(s).${skipped ? ` Skipped ${skipped} with empty/invalid copy or warnings.` : ""}`,
    });
  }

  async function sendApprovedNow() {
    const selected = (leadsData.leads || []).filter((l) => checkedIndices.has(l.index));
    const approvedList = selected.filter((l) => draftsByIndex[l.index]?.approved && !l.needs_review);
    if (approvedList.length === 0) {
      setNotice({ type: "error", text: "No approved leads selected. Approve emails first." });
      return;
    }
    const warnBurst =
      approvedList.length > 5
        ? `\n\nNote: Sending ${approvedList.length} emails immediately can trigger Gmail's bulk spam block (5.7.1). "Schedule Approved" spaces sends across business hours.`
        : "";
    if (
      settings?.live_sending_enabled &&
      !window.confirm(`Send ${approvedList.length} approved email(s) right now via Gmail?${warnBurst}`)
    ) {
      return;
    }
    setBusy(`Sending ${approvedList.length} approved email(s)...`);
    setNotice(null);
    try {
      const res = await apiJson("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          delay: Number(delaySec) || 0,
          test_to: "",
          leads: approvedList.map((l) => {
            const d = draftsByIndex[l.index];
            return {
              business: l.business,
              category: l.category,
              city: l.city,
              tier: l.tier,
              email: l.email,
              subject: d.subject,
              body: d.body,
              approved: true,
            };
          }),
        }),
      });
      const okCount = (res.results || []).filter((r) => r.status !== "failed").length;
      const failCount = (res.results || []).length - okCount;
      const firstErr = (res.results || []).find((r) => r.status === "failed" && r.error)?.error || "";
      setNotice({
        type: failCount > 0 ? "error" : "success",
        text: res.dry_run
          ? `Dry-run simulated ${okCount} email(s) (enable Live Sending in Settings to send real emails).`
          : `Sent ${okCount} email(s), failed ${failCount}.${firstErr ? ` (${firstErr})` : ""}`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function sendTestEmail() {
    if (!activeLead) return;
    if (hasEmptySubjectOrBody || hasLengthError || hasCopyWarnings) {
      setNotice({
        type: "error",
        text: "Fix empty subject/body, length limits (<45 chars, <80 words), or copy warnings before sending a test email.",
      });
      return;
    }
    if (!testTo.trim()) {
      setNotice({ type: "error", text: "Enter a Test To email address first." });
      return;
    }
    setBusy("Sending test email...");
    setNotice(null);
    try {
      const res = await apiJson("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          delay: 0,
          test_to: testTo.trim(),
          leads: [
            {
              business: activeLead.business,
              category: activeLead.category,
              city: activeLead.city,
              tier: activeLead.tier,
              email: activeLead.email,
              subject: activeDraft.subject,
              body: activeDraft.body,
              approved: true,
            },
          ],
        }),
      });
      const first = res.results?.[0];
      setNotice({
        type: first?.status === "failed" ? "error" : "success",
        text: res.dry_run
          ? `Dry-run simulated test for ${testTo.trim()} (enable Live Sending in Settings to dispatch SMTP).`
          : `Test email ${first?.status} to ${testTo.trim()}.`,
      });
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function saveSettingsForm(e) {
    e.preventDefault();
    setBusy("Saving settings...");
    setNotice(null);
    try {
      const res = await apiJson("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings),
      });
      setSettings(res.settings);
      setNotice({ type: "success", text: "Settings saved." });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function checkRepliesNow() {
    setBusy("Checking Gmail IMAP for replies...");
    setNotice(null);
    try {
      const res = await apiJson("/api/check-replies", { method: "POST", body: "{}" });
      setNotice({
        type: "success",
        text: `Checked ${res.events_checked} inbox messages (opt-outs: ${res.summary.opt_out}, replies: ${res.summary.replied}, ambiguous: ${res.summary.ambiguous}).`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function saveQueueEdit(itemId) {
    if (!editingQueueSubject.trim() || !editingQueueBody.trim()) {
      setNotice({ type: "error", text: "Subject and body cannot be empty." });
      return;
    }
    setBusy("Saving edit (resets approval)...");
    setNotice(null);
    try {
      await apiJson("/api/queue/edit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: itemId, subject: editingQueueSubject, body: editingQueueBody }),
      });
      setEditingQueueId(null);
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function queueAction(endpoint, payload) {
    setBusy("Updating queue...");
    try {
      await apiJson(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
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
    setBusy("Generating leads...");
    setGenProgress({ percent: 2, stage: "Starting lead generation...", detail: "" });
    setNotice(null);
    try {
      const startRes = await apiJson("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          async: true,
          category: resolvedCategory,
          city: resolvedCity,
          vertical: genVertical,
          source: genSource,
          limit: Number(genLimit) || 200,
          enrich_cap: Number(genEnrichCap) || 100,
          exclude_seen: genExcludeSeen,
        }),
      });
      let res = startRes;
      if (startRes.running || startRes.started) {
        while (true) {
          await new Promise((r) => setTimeout(r, 1000));
          const st = await apiJson("/api/generate/status");
          setGenProgress({
            percent: st.percent || 0,
            stage: st.stage || st.progress || "Running...",
            detail: st.detail || "",
          });
          if (!st.running) {
            if (st.error) {
              throw new Error(st.error);
            }
            res = st.result || {};
            if (!res.ok) {
              throw new Error(res.error || "Lead generation returned 0 leads.");
            }
            break;
          }
        }
      }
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
      setGenProgress(null);
    }
  }

  const overdueItems = (queueData.items || []).filter((it) => it.status === "overdue");

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">Leadgen Studio</div>

        <div className="card">
          <h3>Safety & Status</h3>
          <div className="pill-row">
            <span className={`pill ${settings?.live_sending_enabled ? "bad" : "ok"}`}>
              {settings?.live_sending_enabled ? "LIVE SENDING ON" : "DRY-RUN SAFE MODE"}
            </span>
            <span className={`pill ${config?.gmail_configured ? "ok" : "warn"}`}>
              Gmail: {config?.gmail_configured ? "Connected" : "Not configured"}
            </span>
            <span className="pill">
              Today: {queueData.sent_today ?? 0} / {queueData.daily_cap ?? 20}
            </span>
          </div>
        </div>

        <div className="card">
          <h3>Generate Leads</h3>
          {rotation?.planned ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12 }}>
              <label style={{ color: "var(--muted)" }}>
                Category
                <select value={genCategory} onChange={(e) => setGenCategory(e.target.value)} style={{ width: "100%", marginTop: 2 }}>
                  <option value="">Today's Rotation ({rotation.planned.category})</option>
                  <option value="all">All Categories</option>
                  {(rotation.categories || []).map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                  <option value="__custom__">Custom...</option>
                </select>
              </label>
              {genCategory === "__custom__" && (
                <input placeholder="e.g. bakery, jeweler" value={genCustomCategory} onChange={(e) => setGenCustomCategory(e.target.value)} />
              )}
              <label style={{ color: "var(--muted)" }}>
                City
                <select value={genCity} onChange={(e) => setGenCity(e.target.value)} style={{ width: "100%", marginTop: 2 }}>
                  <option value="">Auto ({rotation.planned.city})</option>
                  {(rotation.config?.cities || []).map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                  <option value="__custom__">Custom city...</option>
                </select>
              </label>
              {genCity === "__custom__" && (
                <input placeholder="e.g. Navsari, Gujarat, India" value={genCustomCity} onChange={(e) => setGenCustomCity(e.target.value)} />
              )}
              <label style={{ color: "var(--muted)" }}>
                Source
                <select value={genSource} onChange={(e) => setGenSource(e.target.value)} style={{ width: "100%", marginTop: 2 }}>
                  <option value="">Auto ({rotation.planned.source})</option>
                  <option value="osm">osm (fast ~45s)</option>
                  <option value="overture">overture</option>
                </select>
              </label>
            </div>
          ) : (
            <div style={{ fontSize: 12, color: "var(--muted)" }}>Loading...</div>
          )}
          <button className="btn primary" style={{ width: "100%", marginTop: 10 }} disabled={Boolean(busy)} onClick={generateDailyBatch}>
            Generate Leads
          </button>
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <div className="tabs">
            <button className={`btn ${tab === "outreach" ? "active" : ""}`} onClick={() => setTab("outreach")}>
              Leads
            </button>
            <button className={`btn ${tab === "queue" ? "active" : ""}`} onClick={() => setTab("queue")}>
              Queue ({(queueData.items || []).filter((i) => ["queued", "overdue", "ambiguous_review", "ooo_review", "interrupted"].includes(i.status)).length})
            </button>
            <button className={`btn ${tab === "suppression" ? "active" : ""}`} onClick={() => setTab("suppression")}>
              Blocked ({suppressionList.length})
            </button>
            <button className={`btn ${tab === "sent" ? "active" : ""}`} onClick={() => setTab("sent")}>
              Sent ({sentLog.length})
            </button>
            <button className={`btn ${tab === "analytics" ? "active" : ""}`} onClick={() => { setTab("analytics"); loadAnalytics(); }}>
              Summary
            </button>
            <button className={`btn ${tab === "settings" ? "active" : ""}`} onClick={() => setTab("settings")}>
              Settings
            </button>
          </div>
          <div className="stats" style={{ fontSize: 12 }}>
            <span>Total: <strong>{leadsData.counts?.total ?? 0}</strong></span>
            <span>Eligible: <strong>{leadsData.counts?.eligible ?? 0}</strong></span>
            <span>WhatsApp: <strong>{leadsData.counts?.has_whatsapp ?? 0}</strong></span>
            <span>Needs review: <strong>{leadsData.counts?.needs_review ?? 0}</strong></span>
          </div>
        </div>

        {overdueItems.length > 0 && (
          <div className="banner error">
            <strong>{overdueItems.length} overdue email(s)</strong> were paused on startup (no catch-up bursts).{" "}
            <button className="btn" style={{ marginLeft: 8, padding: "3px 8px" }} onClick={() => setTab("queue")}>
              Review Overdue
            </button>
          </div>
        )}
        {busy && (
          <div className="banner">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <span>{genProgress ? `${genProgress.stage} (${genProgress.percent}%)` : busy}</span>
              {genProgress && <strong>{genProgress.percent}%</strong>}
            </div>
            {genProgress && (
              <div style={{ marginTop: 6, height: 6, background: "rgba(255,255,255,0.1)", borderRadius: 999, overflow: "hidden" }}>
                <div
                  style={{
                    width: `${Math.max(2, Math.min(100, genProgress.percent))}%`,
                    height: "100%",
                    background: "var(--accent)",
                    transition: "width 0.3s ease",
                  }}
                />
              </div>
            )}
          </div>
        )}
        {notice && <div className={`banner ${notice.type}`}>{notice.text}</div>}

        {tab === "outreach" && (
          <div className="workspace">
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
                  <select value={filterMode} onChange={(e) => setFilterMode(e.target.value)} style={{ minWidth: 150 }}>
                    <option value="eligible">Ready to Email ({leadsData.counts?.eligible ?? 0})</option>
                    <option value="has_whatsapp">Has WhatsApp ({leadsData.counts?.has_whatsapp ?? 0})</option>
                    <option value="high_quality">High Quality (70+)</option>
                    <option value="needs_review">Needs Review ({leadsData.counts?.needs_review ?? 0})</option>
                    <option value="all">All Leads ({leadsData.counts?.total ?? 0})</option>
                  </select>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
                  <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                    <button
                      className="btn"
                      style={{ padding: "4px 10px", fontSize: 12 }}
                      onClick={() => {
                        const eligibleIndices = (leadsData.leads || []).filter((l) => l.eligible).map((l) => l.index);
                        setCheckedIndices(new Set(eligibleIndices));
                      }}
                    >
                      Select Eligible
                    </button>
                    {checkedIndices.size > 0 && (
                      <button className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => setCheckedIndices(new Set())}>
                        Clear ({checkedIndices.size})
                      </button>
                    )}
                    {(leadsData.leads || []).length > 0 && (
                      <>
                        <a
                          className="btn"
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          href="/api/leads/export.xlsx"
                          download="genpixel_leads.xlsx"
                        >
                          Excel
                        </a>
                        <a
                          className="btn"
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          href="/api/leads/export.csv"
                          download="genpixel_leads.csv"
                        >
                          CSV
                        </a>
                        <button
                          className="btn"
                          style={{ padding: "4px 10px", fontSize: 12, color: "#f87171" }}
                          disabled={Boolean(busy)}
                          onClick={() => deleteExportFile("", true)}
                        >
                          Delete All
                        </button>
                      </>
                    )}
                  </div>
                  <span style={{ color: "var(--muted)", whiteSpace: "nowrap" }}>
                    {filteredLeads.length} / {(leadsData.leads || []).length} leads
                  </span>
                </div>
              </div>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th style={{ width: 28 }}></th>
                      <th>Business</th>
                      <th>Industry / City</th>
                      <th>Email</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredLeads.map((l) => {
                      const d = draftsByIndex[l.index];
                      return (
                        <tr key={l.index} className={`lead-row ${activeIndex === l.index ? "selected-preview" : ""}`} onClick={() => { setActiveIndex(l.index); setWaDraftOverride(""); }}>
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
                              {l.quality_score !== undefined && (
                                <span className={`pill ${Number(l.quality_score) >= 75 ? "ok" : Number(l.quality_score) >= 55 ? "warn" : ""}`} style={{ fontSize: 10 }}>
                                  {l.quality_score}
                                </span>
                              )}
                            </div>
                            <div style={{ fontSize: 11, color: "var(--muted)" }}>{l.why || "No verified observation"}</div>
                          </td>
                          <td>
                            <div>{l.industry}</div>
                            <div style={{ fontSize: 11, color: "var(--muted)" }}>{l.city}</div>
                          </td>
                          <td className="email-cell" title={l.email || ""}>
                            <div>{l.email || "EMAIL_NOT_FOUND"}</div>
                            {l.whatsapp_number && (
                              <div style={{ fontSize: 10, color: "#10b981" }}>
                                WA: +{l.whatsapp_number} ({l.whatsapp_status === "verified_link" ? "verified" : "mobile"})
                              </div>
                            )}
                          </td>
                          <td>
                            {l.outreach_status && l.outreach_status !== "new" ? (
                              <span className={`pill ${l.outreach_status === "interested" ? "ok" : l.outreach_status === "not_interested" ? "bad" : "warn"}`}>
                                {l.outreach_status.replace("_", " ")}
                              </span>
                            ) : l.needs_review ? (
                              <span className="pill warn">Needs review</span>
                            ) : d?.approved ? (
                              <span className="pill ok">Approved</span>
                            ) : l.eligible ? (
                              <span className="pill">Draft</span>
                            ) : (
                              <span className="pill bad">{l.excluded_reason}</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="preview-pane">
              {activeLead ? (
                <>
                  <div className="card" style={{ padding: "10px 12px", fontSize: 12 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                        <strong style={{ fontSize: 14, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {activeLead.business}
                        </strong>
                        <span className={`pill ${Number(activeLead.quality_score ?? activeLead.score) >= 75 ? "ok" : "warn"}`}>
                          {activeLead.quality_score ?? activeLead.score}/100
                        </span>
                      </div>
                      <select
                        value={activeLead.outreach_status || "new"}
                        onChange={(e) => markLeadStatus(activeLead.lead_id, e.target.value)}
                        style={{ padding: "3px 8px", fontSize: 11 }}
                        title="Outreach status"
                      >
                        <option value="new">Status: New</option>
                        <option value="contacted">Status: Contacted</option>
                        <option value="interested">Status: Interested</option>
                        <option value="not_interested">Status: Not Interested</option>
                      </select>
                    </div>

                    <div style={{ marginTop: 6, color: "var(--muted)", fontSize: 11 }}>
                      {(activeLead.recommended_services || []).slice(0, 2).join(" • ") || "Website Design"}
                      {activeLead.emails?.length > 1 && ` • ${activeLead.emails.length} emails`}
                    </div>

                    <div style={{ marginTop: 8, display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      {activeLead.website && (
                        <a className="btn" href={activeLead.website.startsWith("http") ? activeLead.website : `https://${activeLead.website}`} target="_blank" rel="noreferrer" style={{ padding: "4px 9px", fontSize: 11 }}>
                          Visit Site
                        </a>
                      )}
                      {activeLead.whatsapp_number && (
                        <a
                          className="btn primary"
                          style={{ padding: "4px 9px", fontSize: 11 }}
                          href={`https://wa.me/${activeLead.whatsapp_number}?text=${encodeURIComponent(waDraftOverride || activeLead.whatsapp_draft || "")}`}
                          target="_blank"
                          rel="noreferrer"
                          onClick={() => markLeadStatus(activeLead.lead_id, "contacted", "whatsapp")}
                        >
                          WhatsApp
                        </a>
                      )}
                      {(activeLead.phone_e164 || activeLead.phone) && (
                        <a className="btn" href={`tel:${activeLead.phone_e164 || activeLead.phone}`} style={{ padding: "4px 9px", fontSize: 11 }}>
                          Call
                        </a>
                      )}
                      {activeLead.website && (
                        <button
                          className="btn"
                          style={{ padding: "4px 9px", fontSize: 11 }}
                          disabled={Boolean(busy)}
                          title="Crawl website (/contact, /about, footer) for emails, WhatsApp links, and audit signals"
                          onClick={() => enrichSingleLead(activeLead.lead_id)}
                        >
                          {activeLead.email ? "Re-scan Site" : "Find Email"}
                        </button>
                      )}
                    </div>

                    {activeLead.whatsapp_number && (
                      <details style={{ marginTop: 8 }}>
                        <summary style={{ cursor: "pointer", color: "var(--muted)", fontSize: 11 }}>
                          Edit WhatsApp message
                        </summary>
                        <textarea
                          rows={2}
                          style={{ width: "100%", fontSize: 11, marginTop: 6 }}
                          value={waDraftOverride || activeLead.whatsapp_draft || ""}
                          onChange={(e) => setWaDraftOverride(e.target.value)}
                          placeholder="WhatsApp intro message..."
                        />
                      </details>
                    )}
                  </div>

                  <div className="tabs" style={{ width: "100%", display: "flex", gap: 6 }}>
                    {[
                      { id: "edit", label: "Edit Text" },
                      { id: "desktop", label: "Desktop" },
                      { id: "mobile", label: "Mobile" },
                      { id: "plain", label: "Plain Text" },
                    ].map((m) => (
                      <button key={m.id} className={`btn ${previewMode === m.id ? "active" : ""}`} style={{ flex: 1, fontSize: 12, padding: "5px 8px" }} onClick={() => setPreviewMode(m.id)}>
                        {m.label}
                      </button>
                    ))}
                  </div>

                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
                    <span>
                      To: <strong>{activeLead.email || "No email"}</strong>
                    </span>
                    <div className="pill-row">
                      <span className={`pill ${subjLen >= 45 ? "bad" : "ok"}`}>{subjLen}/44 chars</span>
                      <span className={`pill ${wordCount >= 80 ? "bad" : "ok"}`}>{wordCount}/79 words</span>
                      <button className="btn" style={{ padding: "3px 8px", fontSize: 11 }} disabled={activeLead.needs_review || Boolean(busy)} onClick={customizeActiveWithGemini}>
                        Gemini Rewrite
                      </button>
                    </div>
                  </div>

                  {activeLead.needs_review && (
                    <div className="banner error" style={{ fontSize: 12 }}>
                      <strong>Needs review:</strong> {activeLead.review_reason}. Cannot be queued without a verified observation.
                    </div>
                  )}

                  {activeWarnings.length > 0 && (
                    <div
                      className="banner"
                      style={{
                        fontSize: 12,
                        borderColor: "rgba(245, 158, 11, 0.6)",
                        background: "rgba(245, 158, 11, 0.12)",
                        color: "#fde68a",
                      }}
                    >
                      <strong>Copy warnings:</strong>
                      <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
                        {activeWarnings.map((w, idx) => (
                          <li key={idx}>{w}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {previewMode === "edit" && (
                    <>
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
                        <div className="field-label">Body (editing resets approval)</div>
                        <textarea
                          rows={9}
                          value={activeDraft.body}
                          onChange={(e) => updateActiveDraft({ body: e.target.value })}
                        />
                      </div>
                    </>
                  )}

                  {(previewMode === "desktop" || previewMode === "mobile") && (
                    <div className="preview-frame-wrap">
                      <div
                        className="preview-card"
                        style={{
                          width: previewMode === "mobile" ? 360 : "100%",
                          maxWidth: previewMode === "mobile" ? "100%" : 560,
                        }}
                      >
                        <div className="preview-subject-bar">
                          {activeDraft.subject || "(No subject)"}
                        </div>
                        <iframe
                          title="Email Preview"
                          className="preview-iframe"
                          srcDoc={renderedPreview.html || ""}
                          onLoad={(e) => {
                            try {
                              const doc = e.currentTarget.contentWindow?.document;
                              if (doc?.documentElement) {
                                e.currentTarget.style.height = `${doc.documentElement.scrollHeight + 4}px`;
                              }
                            } catch {
                              // Ignore cross-origin
                            }
                          }}
                        />
                      </div>
                    </div>
                  )}

                  {previewMode === "plain" && (
                    <pre style={{ background: "var(--bg)", padding: 12, borderRadius: 8, border: "1px solid var(--border)", whiteSpace: "pre-wrap", fontSize: 12.5, margin: 0 }}>
                      {renderedPreview.plain || activeDraft.body}
                    </pre>
                  )}

                  <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, fontWeight: 600 }}>
                        <input
                          type="checkbox"
                          checked={Boolean(activeDraft.approved)}
                          disabled={cannotApproveActive && !activeDraft.approved}
                          onChange={(e) => approveActive(e.target.checked)}
                        />
                        Approve this email
                      </label>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          className="btn"
                          style={{ padding: "5px 10px", fontSize: 12 }}
                          disabled={cannotApproveActive || Boolean(busy)}
                          onClick={approveAndNext}
                        >
                          Approve &amp; Next
                        </button>
                        <button
                          className="btn"
                          style={{ padding: "5px 10px", fontSize: 12 }}
                          disabled={checkedIndices.size === 0 || Boolean(busy)}
                          onClick={approveAllChecked}
                        >
                          Approve All ({checkedIndices.size})
                        </button>
                      </div>
                    </div>

                    {(() => {
                      const approvedCount = (leadsData.leads || []).filter(
                        (l) => checkedIndices.has(l.index) && draftsByIndex[l.index]?.approved && !l.needs_review
                      ).length;
                      return (
                        <div style={{ display: "flex", gap: 8 }}>
                          <button
                            className="btn primary"
                            style={{ flex: 1 }}
                            disabled={Boolean(busy) || approvedCount === 0}
                            onClick={queueApprovedLeads}
                            title="Schedule approved emails during Mon-Sat 10:00-18:00 avoiding busy hours"
                          >
                            Schedule Approved ({approvedCount})
                          </button>
                          <button
                            className="btn"
                            style={{ flex: 1 }}
                            disabled={Boolean(busy) || approvedCount === 0}
                            onClick={sendApprovedNow}
                            title="Send approved emails immediately (respects Dry-Run Safe Mode)"
                          >
                            Send Now ({approvedCount})
                          </button>
                        </div>
                      );
                    })()}

                    <div className="toolbar" style={{ marginBottom: 0 }}>
                      <input type="email" placeholder="Test email address..." value={testTo} onChange={(e) => setTestTo(e.target.value)} style={{ flex: 1 }} />
                      <button className="btn" disabled={cannotSendTestActive || Boolean(busy)} onClick={sendTestEmail}>
                        Send Test
                      </button>
                    </div>
                  </div>
                </>
              ) : (
                <div style={{ color: "var(--muted)" }}>Select a lead row to preview.</div>
              )}
            </div>
          </div>
        )}

        {tab === "queue" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="toolbar">
              <button className="btn" disabled={Boolean(busy)} onClick={checkRepliesNow}>
                Check Replies (IMAP)
              </button>
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                Every queued initial & follow-up email requires approval. Edits reset approval.
              </span>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Stage</th>
                    <th>Business / Email</th>
                    <th>Subject & Body</th>
                    <th>Scheduled</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {(queueData.items || []).map((it) => (
                    <tr key={it.id}>
                      <td><span className="pill">{it.stage}</span></td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{it.short_name || it.business}</div>
                        <div style={{ fontSize: 11, color: "var(--muted)" }}>{it.email}</div>
                      </td>
                      <td style={{ maxWidth: 340 }}>
                        {editingQueueId === it.id ? (
                          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                            <input type="text" value={editingQueueSubject} onChange={(e) => setEditingQueueSubject(e.target.value)} />
                            <textarea rows={4} value={editingQueueBody} onChange={(e) => setEditingQueueBody(e.target.value)} />
                            <div style={{ display: "flex", gap: 6 }}>
                              <button
                                className="btn primary"
                                disabled={!editingQueueSubject.trim() || !editingQueueBody.trim() || Boolean(busy)}
                                onClick={() => saveQueueEdit(it.id)}
                              >
                                Save (Resets Approval)
                              </button>
                              <button className="btn" onClick={() => setEditingQueueId(null)}>Cancel</button>
                            </div>
                          </div>
                        ) : (
                          <>
                            <div style={{ fontWeight: 600 }}>{it.subject}</div>
                            <div style={{ fontSize: 11, color: "var(--muted)", whiteSpace: "pre-wrap" }}>{it.body}</div>
                            {it.error && <div style={{ fontSize: 11, color: "#fca5a5", marginTop: 4 }}>{it.error}</div>}
                          </>
                        )}
                      </td>
                      <td style={{ fontSize: 11, whiteSpace: "nowrap" }}>{(it.scheduled_at || "").slice(0, 16).replace("T", " ")}</td>
                      <td>
                        <span className={`pill ${it.status === "sent" ? "ok" : it.status === "overdue" || it.status.includes("review") ? "warn" : ""}`}>
                          {it.status} {it.approved ? "• approved" : "• unapproved"}
                        </span>
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                          {["queued", "overdue"].includes(it.status) && (
                            <>
                              <button
                                className="btn"
                                style={{ padding: "3px 7px", fontSize: 11 }}
                                onClick={() => {
                                  setEditingQueueId(it.id);
                                  setEditingQueueSubject(it.subject);
                                  setEditingQueueBody(it.body);
                                }}
                              >
                                Edit
                              </button>
                              <button
                                className="btn primary"
                                style={{ padding: "3px 7px", fontSize: 11 }}
                                onClick={() => queueAction("/api/queue/approve", { id: it.id, approved: !it.approved })}
                              >
                                {it.approved ? "Unapprove" : "Approve"}
                              </button>
                            </>
                          )}
                          {it.status === "overdue" && (
                            <button className="btn" style={{ padding: "3px 7px", fontSize: 11 }} onClick={() => queueAction("/api/queue/reschedule", { id: it.id })}>
                              Reschedule
                            </button>
                          )}
                          {["queued", "overdue", "ambiguous_review", "ooo_review"].includes(it.status) && (
                            <>
                              <button className="btn" style={{ padding: "3px 7px", fontSize: 11 }} onClick={() => queueAction("/api/queue/mark-replied", { email: it.email })}>
                                Mark Replied
                              </button>
                              <button className="btn" style={{ padding: "3px 7px", fontSize: 11 }} onClick={() => queueAction("/api/queue/cancel", { id: it.id })}>
                                Cancel
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "suppression" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="toolbar">
              <input type="email" placeholder="Exact email to suppress..." value={newSuppressEmail} onChange={(e) => setNewSuppressEmail(e.target.value)} style={{ minWidth: 240 }} />
              <input type="text" placeholder="Reason" value={newSuppressReason} onChange={(e) => setNewSuppressReason(e.target.value)} />
              <button
                className="btn primary"
                onClick={async () => {
                  await queueAction("/api/suppression", { email: newSuppressEmail, reason: newSuppressReason });
                  setNewSuppressEmail("");
                }}
              >
                Add to Do-Not-Email
              </button>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Email (Exact)</th>
                    <th>Reason</th>
                    <th>Source</th>
                    <th>Added</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {suppressionList.map((s) => (
                    <tr key={s.email}>
                      <td>{s.email}</td>
                      <td>{s.reason}</td>
                      <td>{s.source}</td>
                      <td>{(s.added_at || "").slice(0, 19)}</td>
                      <td>
                        <button className="btn" style={{ padding: "3px 8px", fontSize: 11 }} onClick={() => queueAction("/api/suppression/remove", { email: s.email })}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "sent" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: 13, color: "var(--muted)" }}>
                {sentLog.length} recorded send(s) in data/sent_log.csv
              </span>
              {sentLog.length > 0 && (
                <button
                  className="btn"
                  style={{ color: "#f87171" }}
                  disabled={Boolean(busy)}
                  onClick={() => deleteSentLogEntry({}, true)}
                >
                  Delete All Sent
                </button>
              )}
            </div>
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
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {sentLog.map((r, i) => (
                    <tr key={i}>
                      <td style={{ whiteSpace: "nowrap" }}>{(r.timestamp || "").slice(0, 19)}</td>
                      <td>{r.business}</td>
                      <td>{r.email}</td>
                      <td>{r.subject}</td>
                      <td><span className={`pill ${r.status === "sent" ? "ok" : "bad"}`}>{r.status}</span></td>
                      <td>{r.source_file}</td>
                      <td>
                        <button
                          className="btn"
                          style={{ padding: "2px 7px", fontSize: 11, color: "#f87171" }}
                          disabled={Boolean(busy)}
                          onClick={() => deleteSentLogEntry(r, false)}
                        >
                          Delete
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "analytics" && (
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3>Outreach Summary</h3>
              <button className="btn" onClick={loadAnalytics}>Refresh</button>
            </div>
            {analytics ? (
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
                            <td>{s.source}</td>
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
              <div style={{ color: "var(--muted)" }}>Open an export file first to view your outreach summary.</div>
            )}
          </div>
        )}

        {tab === "settings" && settings && (
          <form className="card" onSubmit={saveSettingsForm} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <h3>Studio, Design & Sending Settings</h3>
            {Boolean(config?.gmail_user?.trim()) &&
              (settings.sender_email || "").trim().toLowerCase() !== config.gmail_user.trim().toLowerCase() && (
                <div
                  className="banner"
                  style={{
                    borderColor: "rgba(245, 158, 11, 0.6)",
                    background: "rgba(245, 158, 11, 0.12)",
                    color: "#fde68a",
                  }}
                >
                  <strong>Sender mismatch warning:</strong> Sender / Reply-To email (
                  <code>{settings.sender_email || "empty"}</code>) does not match configured Gmail user (
                  <code>{config.gmail_user}</code>). Mismatched From and Reply-To addresses can hurt deliverability.
                </div>
              )}
            {Number(settings.daily_cap) > 30 && (
              <div
                className="banner"
                style={{
                  borderColor: "rgba(245, 158, 11, 0.6)",
                  background: "rgba(245, 158, 11, 0.12)",
                  color: "#fde68a",
                }}
              >
                <strong>High daily cap warning:</strong> Daily Send Cap is set to {settings.daily_cap} (above 30/day).
                Sending more than 30 cold emails/day from a single inbox increases spam-filter and account risk.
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
                Optional Seasonal Line
                <input type="text" value={settings.seasonal_line || ""} onChange={(e) => setSettings({ ...settings, seasonal_line: e.target.value })} />
              </label>
              <label className="field-group">
                Timezone
                <input type="text" value={settings.timezone || "Asia/Kolkata"} onChange={(e) => setSettings({ ...settings, timezone: e.target.value })} />
              </label>
              <label className="field-group">
                Send Start Hour (0–23)
                <input type="number" min={0} max={23} value={settings.send_start_hour ?? 10} onChange={(e) => setSettings({ ...settings, send_start_hour: Number(e.target.value) })} />
              </label>
              <label className="field-group">
                Send End Hour (1–24)
                <input type="number" min={1} max={24} value={settings.send_end_hour ?? 18} onChange={(e) => setSettings({ ...settings, send_end_hour: Number(e.target.value) })} />
              </label>
              <label className="field-group">
                Daily Send Cap
                <input type="number" min={1} max={500} value={settings.daily_cap ?? 20} onChange={(e) => setSettings({ ...settings, daily_cap: Number(e.target.value) })} />
              </label>
              <label className="field-group">
                Follow-up Delay (Days)
                <input type="number" min={1} max={14} value={settings.followup_days ?? 3} onChange={(e) => setSettings({ ...settings, followup_days: Number(e.target.value) })} />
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

            <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
              {[
                { key: "text", label: "Text Color" },
                { key: "secondary", label: "Secondary Color" },
                { key: "link", label: "Link Color" },
                { key: "background", label: "Background" },
              ].map((c) => (
                <label key={c.key} className="field-group">
                  {c.label}
                  <input
                    type="color"
                    value={settings.colors?.[c.key] || "#1F2937"}
                    onChange={(e) => setSettings({ ...settings, colors: { ...settings.colors, [c.key]: e.target.value } })}
                  />
                </label>
              ))}
            </div>

            <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <input type="checkbox" checked={Boolean(settings.show_logo)} onChange={(e) => setSettings({ ...settings, show_logo: e.target.checked })} />
              Include logo in signature
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <input
                type="checkbox"
                checked={settings.include_links_in_signature !== false}
                onChange={(e) => setSettings({ ...settings, include_links_in_signature: e.target.checked })}
              />
              Include WhatsApp &amp; Portfolio links in signature
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <input
                type="checkbox"
                checked={settings.include_opt_out_line !== false}
                onChange={(e) => setSettings({ ...settings, include_opt_out_line: e.target.checked })}
              />
              Include opt-out line (&quot;Not for you? Reply &apos;no&apos;...&quot;)
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8, color: settings.live_sending_enabled ? "#fca5a5" : "#86efac", fontWeight: 600 }}>
              <input
                type="checkbox"
                checked={Boolean(settings.live_sending_enabled)}
                onChange={(e) => setSettings({ ...settings, live_sending_enabled: e.target.checked })}
              />
              Enable Live Sending via Gmail SMTP (uncheck for Dry-Run Safe Mode)
            </label>

            <div>
              <button type="submit" className="btn primary" disabled={Boolean(busy)}>
                Save All Settings
              </button>
            </div>
          </form>
        )}
      </main>
    </div>
  );
}
