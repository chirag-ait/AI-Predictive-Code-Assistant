import { useEffect, useState } from "react";
import { Activity, BookOpen, RefreshCw, Search, Save, GitBranch, Code2 } from "lucide-react";

const API = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

type Entity = {
  id: string;
  name: string;
  qualified_name: string;
  entity_type: string;
  file_path: string;
  line_start: number;
  line_end: number;
  docstring?: string;
};

type Memory = {
  id: number;
  memory_type: string;
  memory_key?: string;
  memory_content: string;
  created_at: string;
};

export default function ProjectIntelligence({ projectId }: { projectId: string }) {
  const [entities, setEntities] = useState<Entity[]>([]);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [counts, setCounts] = useState({ function: 0, class: 0, import: 0 });
  const [symbol, setSymbol] = useState("");
  const [fileFilter, setFileFilter] = useState("");
  const [impact, setImpact] = useState<any>(null);
  const [memoryText, setMemoryText] = useState("");
  const [memoryType, setMemoryType] = useState("developer_decision");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function loadData() {
    if (!projectId) return;
    setError("");
    try {
      const [indexResponse, memoryResponse] = await Promise.all([
        fetch(`${API}/api/projects/${projectId}/index`),
        fetch(`${API}/api/projects/${projectId}/memory`)
      ]);
      const indexData = await indexResponse.json();
      const memoryData = await memoryResponse.json();
      if (!indexResponse.ok) throw new Error(indexData.detail || "Could not load code index.");
      if (!memoryResponse.ok) throw new Error(memoryData.detail || "Could not load project memory.");
      setEntities(indexData.entities || []);
      setCounts({
        function: indexData.counts?.function || 0,
        class: indexData.counts?.class || 0,
        import: indexData.counts?.import || 0
      });
      setMemories(memoryData.memories || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load project intelligence.");
    }
  }

  useEffect(() => { void loadData(); }, [projectId]);

  async function buildIndex() {
    setBusy(true); setError(""); setMessage(""); setImpact(null);
    try {
      const response = await fetch(`${API}/api/projects/${projectId}/index`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Indexing failed.");
      setMessage(data.summary);
      await loadData();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Indexing failed.");
    } finally { setBusy(false); }
  }

  async function runImpact() {
    if (!symbol.trim()) { setError("Enter a function or class name."); return; }
    setBusy(true); setError(""); setImpact(null);
    try {
      const response = await fetch(`${API}/api/projects/${projectId}/impact`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ symbol: symbol.trim(), file_path: fileFilter.trim() || null })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Impact analysis failed.");
      setImpact(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Impact analysis failed.");
    } finally { setBusy(false); }
  }

  async function saveMemory() {
    if (!memoryText.trim()) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await fetch(`${API}/api/projects/${projectId}/memory-entry`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ memory_type: memoryType, memory_content: memoryText.trim() })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save memory.");
      setMemoryText(""); setMessage("Project memory saved.");
      await loadData();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save memory.");
    } finally { setBusy(false); }
  }

  async function deleteMemory(id: number) {
    try {
      const response = await fetch(`${API}/api/projects/${projectId}/memory/${id}`, { method: "DELETE" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not delete memory.");
      await loadData();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not delete memory."); }
  }

  const panel: React.CSSProperties = { border: "1px solid #8885", borderRadius: 12, padding: 18, marginBottom: 18 };
  const input: React.CSSProperties = { padding: 10, border: "1px solid #8888", borderRadius: 8, background: "transparent", color: "inherit", minWidth: 180 };
  const primary: React.CSSProperties = { padding: "10px 14px", border: 0, borderRadius: 8, background: "#2563eb", color: "white", cursor: "pointer" };

  if (!projectId) return <section style={panel}><h2>Project intelligence</h2><p>Upload or open a saved project first.</p></section>;

  return <main style={{ maxWidth: 1100, margin: "0 auto", padding: 24 }}>
    <header style={{ marginBottom: 20 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}><GitBranch size={22} /><h1 style={{ margin: 0 }}>Project memory & code impact</h1></div>
      <p style={{ opacity: .7 }}>Build a searchable Python code index, save developer decisions, and inspect statically detectable dependencies.</p>
      <button style={primary} onClick={buildIndex} disabled={busy}><RefreshCw size={14} /> {busy ? "Working..." : "Build / refresh code index"}</button>
    </header>

    {error && <div role="alert" style={{ ...panel, borderColor: "#dc2626" }}>{error}</div>}
    {message && <div role="status" style={{ ...panel, borderColor: "#16a34a" }}>{message}</div>}

    <section style={panel}>
      <h2 style={{ marginTop: 0 }}>Code index</h2>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(130px,1fr))", gap: 12 }}>
        {[["Functions", counts.function], ["Classes", counts.class], ["Imports", counts.import]].map(([label, value]) =>
          <div key={String(label)} style={{ padding: 14, border: "1px solid #8884", borderRadius: 9 }}>
            <div style={{ fontSize: 25, fontWeight: 700 }}>{value}</div><small>{label}</small>
          </div>)}
      </div>
      <p style={{ opacity: .65, marginBottom: 0 }}>Indexing reads Python files only. Files that are too large, unreadable or syntactically invalid may be skipped or partially indexed.</p>
      <div style={{ marginTop: 14, display: "grid", gap: 8 }}>
        {entities.slice(0, 80).map(entity => <div key={entity.id} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", borderTop: "1px solid #8883", paddingTop: 8 }}>
          <Code2 size={14} /><b>{entity.name}</b><small>{entity.entity_type}</small><small style={{ opacity: .65 }}>{entity.file_path}:{entity.line_start}</small>
        </div>)}
        {!entities.length && <p style={{ opacity: .65 }}>No index yet. Click Build / refresh code index.</p>}
        {entities.length > 80 && <small>Showing first 80 of {entities.length} indexed entities.</small>}
      </div>
    </section>

    <section style={panel}>
      <h2 style={{ marginTop: 0 }}><Activity size={18} /> Code impact analysis</h2>
      <p style={{ opacity: .7 }}>Find indexed functions that call the selected function or class.</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        <input style={input} value={symbol} onChange={e => setSymbol(e.target.value)} placeholder="Function or class name" />
        <input style={input} value={fileFilter} onChange={e => setFileFilter(e.target.value)} placeholder="Optional file path, e.g. src/users.py" />
        <button style={primary} onClick={runImpact} disabled={busy}><Search size={14} /> Analyze impact</button>
      </div>
      {impact && <div style={{ marginTop: 16 }}>
        <b>{impact.direct_dependents} direct dependent(s)</b>
        <p>Target: {impact.target.map((x: Entity) => `${x.qualified_name} (${x.file_path}:${x.line_start})`).join(", ")}</p>
        <b>Affected files</b><ul>{impact.affected_files.map((x: string) => <li key={x}>{x}</li>)}</ul>
        <b>Dependent functions / classes</b>
        {impact.affected_entities.length ? <ul>{impact.affected_entities.map((x: Entity) => <li key={`${x.qualified_name}-${x.file_path}`}>{x.qualified_name} — {x.file_path}:{x.line_start}</li>)}</ul> : <p>No direct dependents were detected by the current static index.</p>}
        <small style={{ opacity: .65 }}>{impact.note}</small>
      </div>}
    </section>

    <section style={panel}>
      <h2 style={{ marginTop: 0 }}><BookOpen size={18} /> Developer memory</h2>
      <p style={{ opacity: .7 }}>Save important project decisions, constraints, architecture notes or known issues.</p>
      <div style={{ display: "grid", gap: 9 }}>
        <select style={input} value={memoryType} onChange={e => setMemoryType(e.target.value)}>
          <option value="developer_decision">Developer decision</option>
          <option value="architecture">Architecture</option>
          <option value="known_issue">Known issue</option>
          <option value="project_constraint">Project constraint</option>
          <option value="todo">Important TODO</option>
        </select>
        <textarea style={{ ...input, width: "100%", boxSizing: "border-box" }} rows={3} value={memoryText} onChange={e => setMemoryText(e.target.value)} placeholder="Example: All database access must use parameterized queries." />
        <div><button style={primary} onClick={saveMemory} disabled={busy || !memoryText.trim()}><Save size={14} /> Save memory</button></div>
      </div>
      <div style={{ display: "grid", gap: 10, marginTop: 16 }}>
        {memories.map(memory => <article key={memory.id} style={{ border: "1px solid #8884", borderRadius: 9, padding: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}><b>{memory.memory_type.replace(/_/g, " ")}</b><button onClick={() => deleteMemory(memory.id)} className="outline-btn">Delete</button></div>
          <p style={{ whiteSpace: "pre-wrap", marginBottom: 4 }}>{memory.memory_content}</p>
          <small style={{ opacity: .6 }}>{memory.created_at}</small>
        </article>)}
        {!memories.length && <p style={{ opacity: .65 }}>No saved project memories yet. Build the index or add a developer note.</p>}
      </div>
    </section>
  </main>;
}
