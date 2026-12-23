import React, { useEffect, useMemo, useState } from "react";
import { apiJson, formatBatchName, getCategoryBucket, setAuthToken } from "./services/api";
import Sidebar from "./components/Sidebar";
import LoginScreen from "./components/LoginScreen";
import GenerateModal from "./components/GenerateModal";
import BulkReviewModal from "./components/BulkReviewModal";
import LeadTable from "./components/LeadTable";
import LeadDetailPane from "./components/LeadDetailPane";
import OutreachHistory from "./pages/OutreachHistory";
import AnalyticsView from "./pages/AnalyticsView";
import SettingsView from "./pages/SettingsView";

export default function App() {
  const [authState, setAuthState] = useState({ checked: false, authenticated: false, user: null, needsSeed: false });
  const [tab, setTab] = useState("leads");
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [bulkModalMode, setBulkModalMode] = useState(null);

  const [config, setConfig] = useState(null);
  const [settings, setSettings] = useState(null);
  const [exportsList, setExportsList] = useState([]);
  const [selectedFile, setSelectedFile] = useState("");
  const [leadsData, setLeadsData] = useState({ counts: {}, leads: [] });
  const [rotation, setRotation] = useState(null);
  const [sentLog, setSentLog] = useState([]);
  const [queueData, setQueueData] = useState({ items: [], sent_today: 0, daily_cap: 20, overdue_count: 0 });
  const [suppressionList, setSuppressionList] = useState([]);
  const [quotaData, setQuotaData] = useState({ accounts: [], presets: {} });
  const [analytics, setAnalytics] = useState(null);

  const [filterMode, setFilterMode] = useState("eligible");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [outreachStatusFilter, setOutreachStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [checkedIndices, setCheckedIndices] = useState(new Set());
  const [activeIndex, setActiveIndex] = useState(null);

  const [previewMode, setPreviewMode] = useState("edit");
  const [renderedPreview, setRenderedPreview] = useState({ html: "", plain: "", warnings: [], leadIndex: null });
  const [draftsByIndex, setDraftsByIndex] = useState({});
  const [waDraftOverride, setWaDraftOverride] = useState("");

  const [delaySec, setDelaySec] = useState(15);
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
  const [genEnrichCap, setGenEnrichCap] = useState(100);
  const [genExcludeSeen, setGenExcludeSeen] = useState(true);
  const [genEmailOnly, setGenEmailOnly] = useState(false);
  const [genNoQualify, setGenNoQualify] = useState(true);

  const [busy, setBusy] = useState("");
  const [genProgress, setGenProgress] = useState(null);
  const [notice, setNotice] = useState(null);

  async function loadAnalytics() {
    try {
      setAnalytics(await apiJson("/api/crm/analytics"));
    } catch {
      // ignore if empty
    }
  }

  async function loadFileLeads(filename) {
    setBusy("Loading leads...");
    try {
      const data = await apiJson(`/api/leads?file=${encodeURIComponent(filename)}&include_no_email=1`);
      setLeadsData(data);
      setCheckedIndices(new Set());
      const first = (data.leads || []).find((l) => l.eligible) || data.leads?.[0] || null;
      setActiveIndex(first ? first.index : null);
      const initialDrafts = {};
      for (const l of data.leads || []) {
        const isCleanDefault = !l.needs_review && (!l.warnings || l.warnings.length === 0);
        initialDrafts[l.index] = {
          subject: l.default_subject,
          body: l.default_body,
          gemini: false,
          approved: isCleanDefault,
        };
      }
      setDraftsByIndex(initialDrafts);
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function refreshAll(preferFile) {
    const target = "__all__";
    setSelectedFile(target);
    const leadsPromise = loadFileLeads(target);

    const [cfg, setRes, exp, rot, log, qRes, supRes, quotaRes] = await Promise.all([
      apiJson("/api/config"),
      apiJson("/api/settings"),
      apiJson("/api/exports"),
      apiJson("/api/rotation"),
      apiJson("/api/sent-log"),
      apiJson("/api/queue"),
      apiJson("/api/suppression"),
      apiJson("/api/quota"),
      leadsPromise,
    ]);
    setConfig(cfg);
    setSettings(setRes.settings);
    setExportsList(exp.files || []);
    setRotation(rot);
    setSentLog(log.rows || []);
    setQueueData(qRes);
    setSuppressionList(supRes.items || []);
    setQuotaData(quotaRes || { accounts: [], presets: {} });
  }

  useEffect(() => {
    apiJson("/api/auth/me")
      .then((res) => {
        const authed = Boolean(res.authenticated);
        setAuthState({
          checked: true,
          authenticated: authed,
          user: res.user || null,
          needsSeed: Boolean(res.needsSeed ?? res.needs_seed),
        });
        if (authed) {
          refreshAll().catch((err) => setNotice({ type: "error", text: err.message }));
          loadAnalytics();
        }
      })
      .catch((err) => {
        setAuthState({ checked: true, authenticated: false, user: null, needsSeed: false });
        setNotice({ type: "error", text: err.message });
      });
  }, []);

  async function handleLogout() {
    try {
      await apiJson("/api/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    setAuthToken("");
    setAuthState({ checked: true, authenticated: false, user: null, needsSeed: false });
  }

  const categoryCounts = useMemo(() => {
    const countsMap = {};
    for (const l of leadsData.leads || []) {
      const slug = getCategoryBucket(l);
      countsMap[slug] = (countsMap[slug] || 0) + 1;
    }
    return Object.entries(countsMap)
      .map(([slug, count]) => ({ slug, count }))
      .sort((a, b) => b.count - a.count || a.slug.localeCompare(b.slug));
  }, [leadsData.leads]);

  const availableCategories = useMemo(
    () => categoryCounts.map((c) => c.slug),
    [categoryCounts]
  );

  const filteredLeads = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (leadsData.leads || []).filter((l) => {
      if (filterMode === "eligible" && !l.eligible) return false;
      if (filterMode === "needs_review" && l.excluded_reason !== "needs_review") return false;
      if (filterMode === "excluded" && l.eligible) return false;
      if (filterMode === "sent" && l.excluded_reason !== "already_sent") return false;
      if (filterMode === "has_email" && !l.email) return false;
      if (filterMode === "verified_email" && !["deliverable", "verified", "likely_valid", "likely valid"].includes((l.email_status || "").toLowerCase())) return false;
      if (filterMode === "email_and_whatsapp" && (!l.email || !l.whatsapp_number)) return false;
      if (filterMode === "no_email" && l.email) return false;
      if (filterMode === "has_whatsapp" && !l.whatsapp_number) return false;
      if (filterMode === "high_quality" && Number(l.quality_score || 0) < 70) return false;
      if (categoryFilter && getCategoryBucket(l) !== categoryFilter) return false;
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
          if (!cancelled) setRenderedPreview({ ...res, leadIndex: activeLead.index });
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
    setBusy("Rewriting with AI...");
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
          ? `AI rewrote draft for ${activeLead.short_name}. Please review & approve.`
          : `Kept default template (${res.error}).`,
      });
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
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
      setNotice({ type: "error", text: "Approve each selected email's final text first." });
      return;
    }
    setBusy(`Scheduling ${approvedList.length} email(s)...`);
    try {
      const res = await apiJson("/api/queue/enqueue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          leads: approvedList.map((l) => ({
            business: l.business,
            short_name: l.short_name,
            email: l.email,
            category: l.category,
            industry: l.industry,
            city: l.city,
            tier: l.tier,
            subject: draftsByIndex[l.index].subject,
            body: draftsByIndex[l.index].body,
            approved: true,
          })),
        }),
      });
      const queuedCount = Array.isArray(res.queued) ? res.queued.length : 0;
      setNotice({ type: "success", text: `Scheduled ${queuedCount} email(s).` });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function sendSelectedNow(isTest) {
    if (isTest && !testTo.trim()) {
      setNotice({ type: "error", text: "Enter a test recipient email." });
      return;
    }
    const selected = (leadsData.leads || []).filter((l) => checkedIndices.has(l.index));
    const targetList = isTest ? selected.slice(0, 1) : selected;
    if (!targetList.length) {
      setNotice({ type: "error", text: "Select at least one lead first." });
      return;
    }
    setBusy(`Sending ${targetList.length} email(s)...`);
    try {
      const res = await apiJson("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          delay: Number(delaySec) || 15,
          test_to: isTest ? testTo.trim() : "",
          leads: targetList.map((l) => ({
            business: l.business,
            short_name: l.short_name,
            email: l.email,
            category: l.category,
            city: l.city,
            tier: l.tier,
            subject: draftsByIndex[l.index]?.subject || l.default_subject,
            body: draftsByIndex[l.index]?.body || l.default_body,
            approved: Boolean(draftsByIndex[l.index]?.approved),
          })),
        }),
      });
      const results = res.results || [];
      const okCount = results.filter((r) => r.status !== "failed").length;
      const failCount = results.length - okCount;
      const firstErr = results.find((r) => r.status === "failed" && r.error)?.error || "";
      setNotice({
        type: failCount > 0 ? "error" : "success",
        text: res.dry_run
          ? `[Test Mode] Simulated ${okCount} email(s), failed ${failCount}.${firstErr ? ` (${firstErr})` : ""}`
          : failCount > 0
            ? `Sent ${okCount} email(s), failed ${failCount}.${firstErr ? ` (${firstErr})` : ""}`
            : `Sent ${okCount} email(s).`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function sendSingleLead(lead) {
    if (!lead || lead.needs_review) return;
    setBusy(`Sending email to ${lead.short_name || lead.business}...`);
    try {
      const draft = draftsByIndex[lead.index] || {};
      const res = await apiJson("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          delay: 0,
          test_to: "",
          leads: [
            {
              business: lead.business,
              short_name: lead.short_name,
              email: lead.email,
              category: lead.category,
              city: lead.city,
              tier: lead.tier,
              subject: draft.subject || lead.default_subject,
              body: draft.body || lead.default_body,
              approved: true,
            },
          ],
        }),
      });
      const r = res.results?.[0] || {};
      setNotice({
        type: r.status === "failed" ? "error" : "success",
        text:
          r.status === "failed"
            ? `Failed: ${r.error}`
            : res.dry_run
              ? `[Test Mode] Simulated send to ${lead.email}.`
              : `Sent email to ${lead.email}.`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function confirmBulkAction(readyLeads) {
    if (!readyLeads.length) return;
    const mode = bulkModalMode;
    setBulkModalMode(null);
    if (mode === "queue") {
      setBusy(`Scheduling ${readyLeads.length} email(s)...`);
      try {
        const res = await apiJson("/api/queue/enqueue", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            source_file: selectedFile,
            leads: readyLeads.map((l) => ({
              business: l.business,
              short_name: l.short_name,
              email: l.email,
              category: l.category,
              industry: l.industry,
              city: l.city,
              tier: l.tier,
              subject: draftsByIndex[l.index]?.subject || l.default_subject,
              body: draftsByIndex[l.index]?.body || l.default_body,
              approved: true,
            })),
          }),
        });
        const queuedCount = Array.isArray(res.queued) ? res.queued.length : 0;
        setNotice({ type: "success", text: `Scheduled ${queuedCount} email(s).` });
        await refreshAll(selectedFile);
      } catch (err) {
        setNotice({ type: "error", text: err.message });
      } finally {
        setBusy("");
      }
      return;
    }

    setBusy(`Sending ${readyLeads.length} email(s)...`);
    try {
      const res = await apiJson("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_file: selectedFile,
          delay: Number(delaySec) || 15,
          test_to: "",
          leads: readyLeads.map((l) => ({
            business: l.business,
            short_name: l.short_name,
            email: l.email,
            category: l.category,
            city: l.city,
            tier: l.tier,
            subject: draftsByIndex[l.index]?.subject || l.default_subject,
            body: draftsByIndex[l.index]?.body || l.default_body,
            approved: true,
          })),
        }),
      });
      const results = res.results || [];
      const okCount = results.filter((r) => r.status !== "failed").length;
      const failCount = results.length - okCount;
      const firstErr = results.find((r) => r.status === "failed" && r.error)?.error || "";
      setNotice({
        type: failCount > 0 ? "error" : "success",
        text: res.dry_run
          ? `[Test Mode] Simulated ${okCount} email(s), failed ${failCount}.${firstErr ? ` (${firstErr})` : ""}`
          : failCount > 0
            ? `Sent ${okCount} email(s), failed ${failCount}.${firstErr ? ` (${firstErr})` : ""}`
            : `Sent ${okCount} email(s).`,
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichSingleLead(leadId) {
    if (!leadId) return;
    setBusy("Checking website for emails & WhatsApp...");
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
          ? `Found email: ${updated.primary_email}`
          : "Website check complete.",
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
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
    try {
      await apiJson("/api/crm/status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_id: leadId, status, channel }),
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    }
  }

  async function deleteExportFile(filename, deleteAll = false) {
    const msg = deleteAll
      ? "Delete ALL saved batches from data/exports?"
      : `Delete ${filename}?`;
    if (!window.confirm(msg)) return;
    setBusy("Deleting...");
    try {
      await apiJson("/api/exports/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(deleteAll ? { all: true } : { file: filename }),
      });
      if (deleteAll || selectedFile === filename) {
        setSelectedFile("");
        setLeadsData({ counts: {}, leads: [] });
        setActiveIndex(null);
      }
      await refreshAll(deleteAll || selectedFile === filename ? "" : selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function deleteSentLogEntry(entry, deleteAll = false) {
    const msg = deleteAll ? "Delete ALL sent history?" : `Remove ${entry.email} from sent history?`;
    if (!window.confirm(msg)) return;
    setBusy("Updating sent history...");
    try {
      await apiJson("/api/sent-log/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(deleteAll ? { all: true } : { timestamp: entry.timestamp, email: entry.email }),
      });
      await refreshAll(selectedFile);
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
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
    setGenProgress({ percent: 2, stage: "Starting lead search..." });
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
          email_only: genEmailOnly,
          no_qualify: genNoQualify,
        }),
      });
      let res = startRes;
      if (startRes.running || startRes.started) {
        while (true) {
          await new Promise((r) => setTimeout(r, 1000));
          const st = await apiJson("/api/generate/status");
          setGenProgress({ percent: st.percent || 0, stage: st.stage || st.progress || "Running..." });
          if (!st.running) {
            if (st.error) throw new Error(st.error);
            res = st.result || {};
            if (!res.ok) throw new Error(res.error || "No leads matched.");
            break;
          }
        }
      }
      const resolvedCatSlug = res.category ? res.category.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") : "";
      setNotice({ type: "success", text: `Found ${res.lead_count} leads (${res.category} in ${res.city}) and saved to database.` });
      await refreshAll("__all__");
      if (resolvedCatSlug) {
        setCategoryFilter(resolvedCatSlug);
      }
      setTab("leads");
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
      setGenProgress(null);
    }
  }

  async function queueAction(endpoint, payload) {
    setBusy("Updating...");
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

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  async function saveSettingsForm(e) {
    e.preventDefault();
    setBusy("Saving settings...");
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

  async function enrichBatchLeads(leadIds) {
    if (!leadIds || leadIds.length === 0) {
      setNotice({ type: "error", text: "No businesses with a website in this view need email discovery." });
      return;
    }
    setBusy(`Checking ${leadIds.length} website(s) for missing emails...`);
    try {
      const res = await apiJson("/api/crm/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lead_ids: leadIds }),
      });
      const foundCount = (res.enriched || []).filter((l) => Boolean(l.primary_email)).length;
      setNotice({
        type: "success",
        text: `Checked ${leadIds.length} website(s). Found/updated ${foundCount} email(s).`,
      });
      await loadFileLeads(selectedFile);
      await loadAnalytics();
    } catch (err) {
      setNotice({ type: "error", text: err.message });
    } finally {
      setBusy("");
    }
  }

  const filterCounts = useMemo(() => {
    const list = leadsData.leads || [];
    return {
      ...(leadsData.counts || {}),
      total: list.length,
      has_email: list.filter((l) => Boolean(l.email)).length,
      verified_email: list.filter((l) =>
        ["deliverable", "verified", "likely_valid", "likely valid"].includes((l.email_status || "").toLowerCase())
      ).length,
      email_and_whatsapp: list.filter((l) => Boolean(l.email && l.whatsapp_number)).length,
      high_quality: list.filter((l) => Number(l.quality_score || 0) >= 70).length,
    };
  }, [leadsData]);
  const activeWarnings = renderedPreview.leadIndex === activeLead?.index ? renderedPreview.warnings || [] : [];
  const subjLen = (activeDraft.subject || "").trim().length;
  const wordCount = (activeDraft.body || "").trim().split(/\s+/).filter(Boolean).length;
  const scheduledCount = (queueData.items || []).filter((i) =>
    ["queued", "overdue", "ambiguous_review", "ooo_review", "interrupted"].includes(i.status)
  ).length;

  if (!authState.checked) {
    return (
      <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center", background: "var(--bg)", color: "var(--muted)", gap: 10 }}>
        <span className="spinner" />
        <span>Checking session...</span>
      </div>
    );
  }

  if (!authState.authenticated) {
    return (
      <LoginScreen
        onLoginSuccess={(user) => {
          setAuthState({ checked: true, authenticated: true, user, needsSeed: false });
          refreshAll().catch((err) => setNotice({ type: "error", text: err.message }));
          loadAnalytics();
        }}
      />
    );
  }

  return (
    <div className="layout">
      <Sidebar
        settings={settings}
        config={config}
        queueData={queueData}
        quotaData={quotaData}
        categoryCounts={categoryCounts}
        categoryFilter={categoryFilter}
        totalLeadsCount={(leadsData.leads || []).length}
        busy={busy}
        onOpenGenerate={() => setShowGenerateModal(true)}
        onSelectCategory={(slug) => {
          setCategoryFilter(slug);
          setTab("leads");
        }}
      />

      <main className="main">
        <div className="topbar">
          <div className="tabs">
            <button className={`btn ${tab === "leads" ? "active" : ""}`} onClick={() => setTab("leads")}>
              Leads
            </button>
            <button className={`btn ${tab === "history" ? "active" : ""}`} onClick={() => setTab("history")}>
              Outbox &amp; Replies {scheduledCount > 0 ? `(${scheduledCount})` : ""}
            </button>
            <button className={`btn ${tab === "analytics" ? "active" : ""}`} onClick={() => { setTab("analytics"); loadAnalytics(); }}>
              Analytics
            </button>
            <button className={`btn ${tab === "settings" ? "active" : ""}`} onClick={() => setTab("settings")}>
              Settings
            </button>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <div className="stats" style={{ fontSize: 12 }}>
              <span>
                {categoryFilter ? (
                  <>Category: <strong>{categoryFilter.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} Leads</strong></>
                ) : (
                  <>Showing <strong>All Leads</strong> (newest first)</>
                )}
              </span>
            </div>
            {authState.user && (
              <>
                <div style={{ width: 1, height: 20, background: "var(--border)" }} />
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "4px 10px 4px 6px",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "var(--panel)",
                  }}
                  title={authState.user.email}
                >
                  <span
                    style={{
                      width: 22,
                      height: 22,
                      borderRadius: 6,
                      background: "rgba(79, 140, 255, 0.22)",
                      color: "#93c5fd",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 11,
                      fontWeight: 700,
                    }}
                  >
                    {(authState.user.name || authState.user.email || "A").slice(0, 1).toUpperCase()}
                  </span>
                  <span style={{ fontSize: 12.5, fontWeight: 500 }}>
                    {authState.user.name || authState.user.email}
                  </span>
                </div>
                <button
                  type="button"
                  className="btn"
                  style={{
                    padding: "6px 12px",
                    fontSize: 12,
                    fontWeight: 600,
                    borderRadius: 8,
                    background: "#dc2626",
                    borderColor: "#ef4444",
                    color: "#ffffff",
                  }}
                  onClick={handleLogout}
                >
                  Sign Out
                </button>
              </>
            )}
          </div>
        </div>

        {busy && (
          <div className="banner">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <span>{genProgress ? `${genProgress.stage}` : busy}</span>
              {genProgress && <strong>{genProgress.percent}%</strong>}
            </div>
            {genProgress && (
              <div style={{ marginTop: 6, height: 6, background: "rgba(255,255,255,0.1)", borderRadius: 999, overflow: "hidden" }}>
                <div style={{ width: `${Math.max(2, Math.min(100, genProgress.percent))}%`, height: "100%", background: "var(--accent)", transition: "width 0.3s ease" }} />
              </div>
            )}
          </div>
        )}
        {(quotaData.accounts || [])
          .filter((a) => a.status !== "NORMAL")
          .map((a) => (
            <div
              key={a.email}
              className={`banner ${a.status === "EXHAUSTED" ? "error" : ""}`}
              style={
                a.status === "EXHAUSTED"
                  ? undefined
                  : {
                      borderColor: "rgba(245, 158, 11, 0.55)",
                      background: "rgba(245, 158, 11, 0.12)",
                      color: "#fde68a",
                    }
              }
            >
              {a.status === "EXHAUSTED" ? (
                <>
                  <strong>Gmail quota exhausted ({a.email}):</strong> {a.total_sent}/{a.daily_limit} used (100%).
                  Sending is paused for this account{a.next_slot_at ? ` until ${a.next_slot_at.slice(0, 19).replace("T", " ")} UTC` : ""}.
                </>
              ) : (
                <>
                  <strong>Gmail quota warning ({a.email}):</strong> {a.usage_pct}% used ({a.total_sent}/{a.daily_limit} in rolling 24h, {a.remaining} remaining).
                </>
              )}
            </div>
          ))}
        {notice && <div className={`banner ${notice.type}`}>{notice.text}</div>}

        {tab === "leads" && (
          <div className="workspace">
            <LeadTable
              leads={filteredLeads}
              busy={busy}
              totalCount={(leadsData.leads || []).length}
              counts={filterCounts}
              filterMode={filterMode}
              setFilterMode={setFilterMode}
              categoryFilter={categoryFilter}
              setCategoryFilter={setCategoryFilter}
              outreachStatusFilter={outreachStatusFilter}
              setOutreachStatusFilter={setOutreachStatusFilter}
              availableCategories={availableCategories}
              search={search}
              setSearch={setSearch}
              selectedFile={selectedFile}
              checkedIndices={checkedIndices}
              setCheckedIndices={setCheckedIndices}
              activeIndex={activeIndex}
              setActiveIndex={setActiveIndex}
              draftsByIndex={draftsByIndex}
              onSelectLead={(idx) => {
                setActiveIndex(idx);
                setWaDraftOverride("");
              }}
              onOpenGenerate={() => setShowGenerateModal(true)}
              onEnrichBatch={enrichBatchLeads}
              onBulkSend={() => setBulkModalMode("send")}
              onBulkQueue={() => setBulkModalMode("queue")}
            />
            <LeadDetailPane
              activeLead={activeLead}
              activeDraft={activeDraft}
              updateActiveDraft={updateActiveDraft}
              previewMode={previewMode}
              setPreviewMode={setPreviewMode}
              renderedPreview={renderedPreview}
              activeWarnings={activeWarnings}
              subjLen={subjLen}
              wordCount={wordCount}
              busy={busy}
              testTo={testTo}
              setTestTo={setTestTo}
              onCustomizeWithGemini={customizeActiveWithGemini}
              onSendSingle={() => sendSingleLead(activeLead)}
              onSendTest={() => sendSelectedNow(true)}
              onEnrichLead={enrichSingleLead}
              onMarkStatus={markLeadStatus}
              waDraftOverride={waDraftOverride}
              setWaDraftOverride={setWaDraftOverride}
              onCopyEmail={(em) => {
                navigator.clipboard?.writeText(em);
                setNotice({ type: "success", text: `Copied ${em}` });
              }}
            />
          </div>
        )}

        {tab === "history" && (
          <OutreachHistory
            queueData={queueData}
            sentLog={sentLog}
            busy={busy}
            editingQueueId={editingQueueId}
            setEditingQueueId={setEditingQueueId}
            editingQueueSubject={editingQueueSubject}
            setEditingQueueSubject={setEditingQueueSubject}
            editingQueueBody={editingQueueBody}
            setEditingQueueBody={setEditingQueueBody}
            onSaveQueueEdit={async (id) => {
              await queueAction("/api/queue/edit", { id, subject: editingQueueSubject, body: editingQueueBody });
              setEditingQueueId(null);
            }}
            onQueueAction={queueAction}
            onCheckReplies={async () => {
              setBusy("Checking inbox...");
              try {
                const res = await apiJson("/api/check-replies", { method: "POST", body: "{}" });
                setNotice({ type: "success", text: `Checked ${res.events_checked} messages.` });
                await refreshAll(selectedFile);
              } catch (err) {
                setNotice({ type: "error", text: err.message });
              } finally {
                setBusy("");
              }
            }}
            onDeleteSentEntry={deleteSentLogEntry}
          />
        )}

        {tab === "analytics" && <AnalyticsView analytics={analytics} onRefresh={loadAnalytics} />}

        {tab === "settings" && (
          <SettingsView
            settings={settings}
            setSettings={setSettings}
            config={config}
            busy={busy}
            onSaveSettings={saveSettingsForm}
            quotaData={quotaData}
            onSaveQuotaAccount={async (payload) => {
              await queueAction("/api/quota/account", payload);
              setNotice({ type: "success", text: `Updated quota settings for ${payload.email}.` });
            }}
            suppressionList={suppressionList}
            newSuppressEmail={newSuppressEmail}
            setNewSuppressEmail={setNewSuppressEmail}
            newSuppressReason={newSuppressReason}
            setNewSuppressReason={setNewSuppressReason}
            onQueueAction={queueAction}
          />
        )}
      </main>

      <BulkReviewModal
        open={Boolean(bulkModalMode)}
        mode={bulkModalMode}
        onClose={() => setBulkModalMode(null)}
        selectedLeads={(leadsData.leads || []).filter((l) => checkedIndices.has(l.index))}
        draftsByIndex={draftsByIndex}
        liveSendingEnabled={Boolean(settings?.live_sending_enabled)}
        delaySec={delaySec}
        setDelaySec={setDelaySec}
        busy={busy}
        onExcludeLead={(idx) =>
          setCheckedIndices((prev) => {
            const next = new Set(prev);
            next.delete(idx);
            return next;
          })
        }
        onConfirm={confirmBulkAction}
      />

      <GenerateModal
        open={showGenerateModal}
        onClose={() => setShowGenerateModal(false)}
        rotation={rotation}
        busy={busy}
        genCategory={genCategory}
        setGenCategory={setGenCategory}
        genCustomCategory={genCustomCategory}
        setGenCustomCategory={setGenCustomCategory}
        genCity={genCity}
        setGenCity={setGenCity}
        genCustomCity={genCustomCity}
        setGenCustomCity={setGenCustomCity}
        genSource={genSource}
        setGenSource={setGenSource}
        genVertical={genVertical}
        setGenVertical={setGenVertical}
        genLimit={genLimit}
        setGenLimit={setGenLimit}
        genEnrichCap={genEnrichCap}
        setGenEnrichCap={setGenEnrichCap}
        genExcludeSeen={genExcludeSeen}
        setGenExcludeSeen={setGenExcludeSeen}
        genEmailOnly={genEmailOnly}
        setGenEmailOnly={setGenEmailOnly}
        genNoQualify={genNoQualify}
        setGenNoQualify={setGenNoQualify}
        onGenerate={generateDailyBatch}
      />
    </div>
  );
}
