import React, { useEffect, useState } from "react";
import { apiJson } from "../services/api";

const PAGE_SIZE_OPTIONS = [15, 25, 50, 100];

const EVENT_LABELS = {
  EMAIL_SMTP_ACCEPTED: "Email Sent",
  EMAIL_DRY_RUN: "Test Send (Simulated)",
  EMAIL_SEND_FAILED: "Send Failed",
  EMAIL_SMTP_ERROR: "Send Failed",
  EMAIL_SMTP_AUTH_ERROR: "Gmail Login Error",
  SETTINGS_SAVED: "Settings Updated",
  ENRICH_BATCH_COMPLETE: "Email Finder Finished",
  STARTUP_VERIFY: "System Ready",
};

function formatLocalTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 19).replace("T", " ");
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function PaginationBar({ page, pageSize, total, onPageChange, onPageSizeChange }) {
  if (total === 0) return null;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages);
  const start = (safePage - 1) * pageSize + 1;
  const end = Math.min(total, safePage * pageSize);
  return (
    <div className="pagination-bar">
      <span style={{ color: "var(--muted)" }}>
        Showing <strong>{start}–{end}</strong> of <strong>{total}</strong>
      </span>
      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <select
          value={pageSize}
          onChange={(e) => onPageSizeChange(Number(e.target.value))}
          style={{ padding: "3px 6px", fontSize: 12 }}
          aria-label="Rows per page"
        >
          {PAGE_SIZE_OPTIONS.map((sz) => (
            <option key={sz} value={sz}>{sz} / page</option>
          ))}
        </select>
        <button
          type="button"
          className="btn"
          style={{ padding: "3px 9px", fontSize: 12 }}
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
        >
          Prev
        </button>
        <span style={{ color: "var(--muted)", padding: "0 4px" }}>
          Page {safePage} / {totalPages}
        </span>
        <button
          type="button"
          className="btn"
          style={{ padding: "3px 9px", fontSize: 12 }}
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(safePage + 1)}
        >
          Next
        </button>
      </div>
    </div>
  );
}

export default function OutreachHistory({
  queueData,
  sentLog,
  busy,
  editingQueueId,
  setEditingQueueId,
  editingQueueSubject,
  setEditingQueueSubject,
  editingQueueBody,
  setEditingQueueBody,
  onSaveQueueEdit,
  onQueueAction,
  onCheckReplies,
  onDeleteSentEntry,
}) {
  const [view, setView] = useState("scheduled");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [pagedQueue, setPagedQueue] = useState({ items: null, total: 0 });
  const [pagedSent, setPagedSent] = useState({ rows: null, total: 0 });
  const [logsState, setLogsState] = useState({ logs: [], total: 0 });
  const [logModule, setLogModule] = useState("");
  const [logLevel, setLogLevel] = useState("");
  const [logsLoading, setLogsLoading] = useState(false);

  async function loadPagedView(targetView = view, pg = page, sz = pageSize, mod = logModule, lvl = logLevel) {
    setLogsLoading(true);
    try {
      if (targetView === "scheduled") {
        const res = await apiJson(`/api/queue?page=${pg}&page_size=${sz}`);
        setPagedQueue({ items: res.items || [], total: res.total ?? (res.items || []).length });
      } else if (targetView === "sent") {
        const res = await apiJson(`/api/sent-log?page=${pg}&page_size=${sz}`);
        setPagedSent({ rows: res.rows || [], total: res.total ?? (res.rows || []).length });
      } else {
        const qs = new URLSearchParams({ page: String(pg), page_size: String(sz) });
        if (mod) qs.set("module", mod);
        if (lvl) qs.set("level", lvl);
        const res = await apiJson(`/api/logs?${qs.toString()}`);
        setLogsState({ logs: res.logs || [], total: res.total ?? (res.logs || []).length });
      }
    } catch {
      // ignore
    } finally {
      setLogsLoading(false);
    }
  }

  useEffect(() => {
    loadPagedView(view, page, pageSize, logModule, logLevel);
  }, [view, page, pageSize, logModule, logLevel, queueData.items?.length, sentLog.length]);

  const queueItems = pagedQueue.items ?? (queueData.items || []);
  const queueTotal = pagedQueue.items ? pagedQueue.total : (queueData.total ?? (queueData.items || []).length);
  const sentRows = pagedSent.rows ?? sentLog;
  const sentTotal = pagedSent.rows ? pagedSent.total : sentLog.length;
  const logs = logsState.logs || [];
  const logsTotal = logsState.total ?? logs.length;
  const todaySent = queueData?.sent_today ?? 0;
  const dailyCap = queueData?.daily_cap ?? 20;

  return (
    <div className="history-shell">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <div className="seg-tabs">
          <button className={`seg-tab ${view === "scheduled" ? "active" : ""}`} onClick={() => { setView("scheduled"); setPage(1); }}>
            Scheduled ({queueTotal})
          </button>
          <button className={`seg-tab ${view === "sent" ? "active" : ""}`} onClick={() => { setView("sent"); setPage(1); }}>
            Sent Log ({sentTotal})
          </button>
          <button className={`seg-tab ${view === "logs" ? "active" : ""}`} onClick={() => { setView("logs"); setPage(1); }}>
            Activity Logs
          </button>
        </div>

        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          {view === "scheduled" ? (
            <>
              <button className="btn" disabled={Boolean(busy)} onClick={() => onQueueAction("/api/queue/process", {})}>
                Process Due Now
              </button>
              <button className="btn" disabled={Boolean(busy)} onClick={onCheckReplies}>
                Check Inbox Replies
              </button>
            </>
          ) : view === "sent" ? (
            <>
              <span
                className={`pill ${todaySent >= dailyCap ? "warn" : "ok"}`}
                title="Total emails sent today against your daily limit"
              >
                Today Sent: {todaySent} / {dailyCap}
              </span>
              {sentLog.length > 0 && (
                <button className="btn danger" disabled={Boolean(busy)} onClick={() => onDeleteSentEntry({}, true)}>
                  Delete All Sent
                </button>
              )}
            </>
          ) : (
            <>
              <select value={logModule} onChange={(e) => { setLogModule(e.target.value); setPage(1); }} style={{ fontSize: 12 }}>
                <option value="">All Activity</option>
                <option value="email_send">Email Sending</option>
                <option value="enrichment">Website &amp; Email Finder</option>
                <option value="settings">Settings</option>
              </select>
              <select value={logLevel} onChange={(e) => { setLogLevel(e.target.value); setPage(1); }} style={{ fontSize: 12 }}>
                <option value="">All Levels</option>
                <option value="ERROR">Errors Only</option>
                <option value="INFO">Info Only</option>
              </select>
              <button className="btn" disabled={logsLoading} onClick={() => loadPagedView("logs", page, pageSize, logModule, logLevel)}>
                {logsLoading ? "Refreshing..." : "Refresh Logs"}
              </button>
            </>
          )}
        </div>
      </div>

      {view === "scheduled" ? (
        <div className="history-table-card">
          <div className="table-wrap">
          {queueItems.length === 0 ? (
            <div className="empty-state">
              <div style={{ fontWeight: 600, color: "var(--text)" }}>No scheduled emails</div>
              <div style={{ fontSize: 12 }}>
                Select leads in the Leads tab, approve their text, and click Queue to schedule them.
              </div>
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Business / Email</th>
                  <th>Stage</th>
                  <th>Scheduled</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {queueItems.map((it) => (
                  <tr key={it.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{it.business}</div>
                      <div style={{ fontSize: 11, color: "var(--muted)" }}>{it.email}</div>
                      {editingQueueId === it.id ? (
                        <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 6 }}>
                          <input type="text" value={editingQueueSubject} onChange={(e) => setEditingQueueSubject(e.target.value)} />
                          <textarea rows={4} value={editingQueueBody} onChange={(e) => setEditingQueueBody(e.target.value)} />
                          <div style={{ display: "flex", gap: 6 }}>
                            <button className="btn primary" style={{ padding: "3px 8px", fontSize: 11 }} onClick={() => onSaveQueueEdit(it.id)}>
                              Save (Requires Re-approval)
                            </button>
                            <button className="btn" style={{ padding: "3px 8px", fontSize: 11 }} onClick={() => setEditingQueueId(null)}>
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>{it.subject}</div>
                      )}
                    </td>
                    <td>{it.kind}</td>
                    <td style={{ whiteSpace: "nowrap", fontSize: 12 }}>{formatLocalTime(it.scheduled_for || it.scheduled_for_utc)}</td>
                    <td>
                      <span className={`pill ${it.status === "sent" ? "ok" : it.status === "overdue" || it.status === "failed" ? "bad" : "warn"}`}>
                        {it.status}
                      </span>
                      {!it.approved && it.status !== "sent" && <div style={{ fontSize: 10, color: "#fde68a" }}>Unapproved</div>}
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                        {!it.approved && it.status !== "sent" && (
                          <button className="btn primary" style={{ padding: "3px 7px", fontSize: 11 }} onClick={() => onQueueAction("/api/queue/approve", { id: it.id })}>
                            Approve
                          </button>
                        )}
                        {it.status === "overdue" && (
                          <button className="btn" style={{ padding: "3px 7px", fontSize: 11 }} onClick={() => onQueueAction("/api/queue/reschedule", { id: it.id })}>
                            Reschedule
                          </button>
                        )}
                        {it.status !== "sent" && (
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
                            <button className="btn danger" style={{ padding: "3px 7px", fontSize: 11 }} onClick={() => onQueueAction("/api/queue/cancel", { id: it.id })}>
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
          )}
          </div>
          <PaginationBar
            page={page}
            pageSize={pageSize}
            total={queueTotal}
            onPageChange={setPage}
            onPageSizeChange={(sz) => { setPageSize(sz); setPage(1); }}
          />
        </div>
      ) : view === "sent" ? (
        <div className="history-table-card">
          <div className="table-wrap">
          {sentRows.length === 0 ? (
            <div className="empty-state">
              <div style={{ fontWeight: 600, color: "var(--text)" }}>No emails sent yet</div>
              <div style={{ fontSize: 12 }}>Sent emails will appear here once dispatched.</div>
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Business</th>
                  <th>Email</th>
                  <th>Subject</th>
                  <th>Status</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {sentRows.map((r, i) => (
                  <tr key={i}>
                    <td style={{ whiteSpace: "nowrap", fontSize: 12 }}>{formatLocalTime(r.timestamp)}</td>
                    <td>{r.business}</td>
                    <td>{r.email}</td>
                    <td>{r.subject}</td>
                    <td><span className={`pill ${r.status === "sent" ? "ok" : "bad"}`}>{r.status}</span></td>
                    <td>
                      <button
                        className="btn danger"
                        style={{ padding: "2px 7px", fontSize: 11 }}
                        disabled={Boolean(busy)}
                        onClick={() => onDeleteSentEntry(r, false)}
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          </div>
          <PaginationBar
            page={page}
            pageSize={pageSize}
            total={sentTotal}
            onPageChange={setPage}
            onPageSizeChange={(sz) => { setPageSize(sz); setPage(1); }}
          />
        </div>
      ) : (
        <div className="history-table-card">
          <div className="table-wrap">
          {logs.length === 0 ? (
            <div className="empty-state">
              <div style={{ fontWeight: 600, color: "var(--text)" }}>No activity logs yet</div>
              <div style={{ fontSize: 12 }}>Email sends, errors, and settings updates will appear here.</div>
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Status</th>
                  <th>Activity</th>
                  <th>Business / Email</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((lg) => {
                  const isErr = lg.level === "ERROR" || lg.status === "failed";
                  const statusText = isErr ? "Failed" : lg.status === "sent" ? "Sent" : "Done";
                  const eventLabel = EVENT_LABELS[lg.action] || String(lg.action || lg.module || "Activity").replace(/_/g, " ");
                  return (
                    <tr key={lg.id}>
                      <td style={{ whiteSpace: "nowrap", fontSize: 12 }}>{formatLocalTime(lg.timestamp)}</td>
                      <td>
                        <span className={`pill ${isErr ? "bad" : "ok"}`}>
                          {statusText}
                        </span>
                      </td>
                      <td style={{ fontSize: 12, fontWeight: 500 }}>{eventLabel}</td>
                      <td style={{ fontSize: 12 }}>{lg.recipient || lg.business || "—"}</td>
                      <td style={{ fontSize: 12, color: "var(--muted)" }}>{lg.message}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          </div>
          <PaginationBar
            page={page}
            pageSize={pageSize}
            total={logsTotal}
            onPageChange={setPage}
            onPageSizeChange={(sz) => { setPageSize(sz); setPage(1); }}
          />
        </div>
      )}
    </div>
  );
}
