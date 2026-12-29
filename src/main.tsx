import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./styles.css";

const API = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";
type User = { id: string; name: string; email: string; role: "admin" | "developer" };

function AuthGate() {
  const [user, setUser] = useState<User | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const token = localStorage.getItem("pca_auth_token");
    if (!token) return;
    fetch(`${API}/api/auth/me`, { headers: { Authorization: `Bearer ${token}` } })
      .then(async response => response.ok ? response.json() : Promise.reject())
      .then(data => setUser(data.user))
      .catch(() => localStorage.removeItem("pca_auth_token"));
  }, []);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch(`${API}/api/auth/${mode}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, email, password })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Authentication failed.");
      if (mode === "register") {
        setMode("login"); setPassword("");
        setError(`Account created as ${data.role}. Please sign in.`);
      } else {
        localStorage.setItem("pca_auth_token", data.token);
        setUser(data.user);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not connect to backend.");
    } finally { setBusy(false); }
  };

  if (user) return <App currentUser={user} onLogout={() => {
    const token = localStorage.getItem("pca_auth_token") || "";
    void fetch(`${API}/api/auth/logout`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
    localStorage.removeItem("pca_auth_token"); setUser(null);
  }} />;

  return <main className="auth-screen">
    <section className="auth-card">
      <div className="auth-brand"><span className="auth-mark">AI</span><div><strong>Predictive Code Assistant</strong><small>Developer intelligence workspace</small></div></div>
      <h1>{mode === "login" ? "Welcome back" : "Create your account"}</h1>
      <p className="auth-subtitle">{mode === "login" ? "Sign in to continue to your workspace." : "Register to start using predictive code analysis."}</p>
      <form onSubmit={submit} className="auth-form">
        {mode === "register" && <label>Full name<input value={name} onChange={e => setName(e.target.value)} required minLength={2} placeholder="Your name" /></label>}
        <label>Email address<input type="email" value={email} onChange={e => setEmail(e.target.value)} required placeholder="developer@example.com" /></label>
        <label>Password<input type="password" value={password} onChange={e => setPassword(e.target.value)} required minLength={8} placeholder="At least 8 characters" /></label>
        {error && <div className="auth-error">{error}</div>}
        <button type="submit" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
      </form>
      <div className="auth-switch">{mode === "login" ? "New to the assistant?" : "Already have an account?"} <button onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); }}>{mode === "login" ? "Register" : "Sign in"}</button></div>
      <small className="auth-note">The first registered account becomes the administrator. Later registrations are developer accounts.</small>
    </section>
  </main>;
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><AuthGate /></React.StrictMode>
);
