import React, { useState } from "react";
import { apiJson, setAuthToken } from "../services/api";

export default function LoginScreen({ onLoginSuccess }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res = await apiJson("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: email.trim(), password }),
      });
      if (res.token) setAuthToken(res.token);
      onLoginSuccess(res.user);
    } catch (err) {
      setError(err.message || "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 20,
        background: "var(--bg)",
      }}
    >
      <form
        onSubmit={handleSubmit}
        className="card"
        style={{
          width: "100%",
          maxWidth: 380,
          padding: 24,
          display: "flex",
          flexDirection: "column",
          gap: 14,
          background: "var(--panel)",
        }}
      >
        <div>
          <div className="brand" style={{ fontSize: 20 }}>Leadgen Studio</div>
          <div style={{ fontSize: 13, color: "var(--muted)", marginTop: 4 }}>
            Sign in to access your leads and email outreach.
          </div>
        </div>

        {error && (
          <div className="banner error" style={{ fontSize: 12, margin: 0 }}>
            {error}
          </div>
        )}

        <label className="field-group">
          Email
          <input
            type="email"
            required
            autoFocus
            placeholder="admin@genpixel.in"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>

        <label className="field-group">
          Password
          <input
            type="password"
            required
            placeholder="••••••••"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            style={{
              background: "var(--bg)",
              color: "var(--text)",
              border: "1px solid var(--border)",
              borderRadius: 8,
              padding: "7px 10px",
              fontFamily: "inherit",
              fontSize: 13,
            }}
          />
        </label>

        <button type="submit" className="btn primary" style={{ padding: "9px 12px", fontWeight: 600 }} disabled={busy}>
          {busy ? "Signing in..." : "Sign In"}
        </button>
      </form>
    </div>
  );
}
