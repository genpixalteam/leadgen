import React, { useEffect, useState } from "react";
import { apiJson } from "../services/api";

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
  const [logs, setLogs] = useState([]);
  const [logModule, setLogModule] = useState("");
  const [logLevel, setLogLevel] = useState("");
  const [logsLoading, setLogsLoading] = useState(false);

  async function loadLogs(mod = logModule, lvl = logLevel) {
    setLogsLoading(true);
    try {
      const qs = new URLSearchParams();
      if (mod) qs.set("module", mod);
      if (lvl) qs.set("level", lvl);
      qs.set("limit", "200");
      const res = await apiJson(`/api/logs?${qs.toString()}`);
      setLogs(res.logs || []);
    } catch {
      // ignore
    } finally {
      setLogsLoading(false);
    }
  }

  useEffect(() => {
    if (view === "logs") {
      loadLogs(logModule, logLevel);
    }
  }, [view, logModule, logLevel]);

  const items = queueData.items || [];
  const todaySent = queueData?.sent_today ?? 0;
  const dailyCap = queueData?.daily_cap ?? 20;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <div className="seg-tabs">
          <button className={`seg-tab ${view === "scheduled" ? "active" : ""}`} onClick={() => setView("scheduled")}>
            Scheduled ({items.length})
          </button>
          <button className={`seg-tab ${view === "sent" ? "active" : ""}`} onClick={() => setView("sent")}>
            Sent Log ({sentLog.length})
          </button>
          <button className={`seg-tab ${view === "logs" ? "active" : ""}`} onClick={() => setView("logs")}>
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
              <select value={logModule} onChange={(e) => setLogModule(e.target.value)} style={{ fontSize: 12 }}>
                <option value="">All Activity</option>
                <option value="email_send">Email Sending</option>
                <option value="enrichment">Website &amp; Email Finder</option>
                <option value="settings">Settings</option>
              </select>
              <select value={logLevel} onChange={(e) => setLogLevel(e.target.value)} style={{ fontSize: 12 }}>
                <option value="">All Levels</option>
                <option value="ERROR">Errors Only</option>
                <option value="INFO">Info Only</option>
              </select>
              <button className="btn" disabled={logsLoading} onClick={() => loadLogs(logModule, logLevel)}>
                {logsLoading ? "Refreshing..." : "Refresh Logs"}
              </button>
            </>
          )}
        </div>
      </div>

      {view === "scheduled" ? (
        <div className="table-wrap">
          {items.length === 0 ? (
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
                {items.map((it) => (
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
                    <td style={{ whiteSpace: "nowrap", fontSize: 12 }}>{(it.scheduled_for || "").slice(0, 16).replace("T", " ")}</td>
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
      ) : view === "sent" ? (
        <div className="table-wrap">
          {sentLog.length === 0 ? (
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
                {sentLog.map((r, i) => (
                  <tr key={i}>
                    <td style={{ whiteSpace: "nowrap" }}>{(r.timestamp || "").slice(0, 19)}</td>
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
      ) : (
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
                  <th>Time</th>
                  <th>Level</th>
                  <th>Event</th>
                  <th>Recipient</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((lg) => (
                  <tr key={lg.id}>
                    <td style={{ whiteSpace: "nowrap", fontSize: 12 }}>{(lg.timestamp || "").slice(0, 19).replace("T", " ")}</td>
                    <td>
                      <span className={`pill ${lg.level === "ERROR" ? "bad" : lg.status === "sent" ? "ok" : ""}`}>
                        {lg.level}
                      </span>
                    </td>
                    <td style={{ fontSize: 12 }}>{lg.action || lg.module}</td>
                    <td style={{ fontSize: 12 }}>{lg.recipient || lg.business || "—"}</td>
                    <td style={{ fontSize: 12, color: "var(--muted)" }}>{lg.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
