
import React, { useEffect, useState } from "react";

const API_BASE =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";
const authHeaders = () => ({ Authorization: `Bearer ${localStorage.getItem("pca_auth_token") || ""}` });

type Dataset = {
  dataset_name: string;
  archive_name?: string;
  imported_records: number;
  record_count?: number;
  imported_at?: string;
  notes?: string;
};

type DatasetStats = {
  total_records: number;
  datasets: Dataset[];
};

type SearchResult = {
  id: number;
  dataset_name: string;
  language?: string;
  issue_type?: string;
  record_type?: string;
  description?: string;
  source_id?: string;
  source_path?: string;
  code_preview?: string;
  patch_preview?: string;
};

type FullRecord = {
  id: number;
  dataset_name?: string;
  language?: string;
  record_type?: string;
  label?: string;
  issue_type?: string;
  severity?: string;
  description?: string;
  code?: string;
  code_before?: string;
  code_after?: string;
  patch?: string;
  source_id?: string;
  source_path?: string;
  metadata_json?: string;
  created_at?: string;
  [key: string]: unknown;
};

type ImportResult = {
  dataset_name: string;
  records_seen: number;
  total_records_for_dataset: number;
  records_skipped: number;
  oversized_or_unreadable_files: number;
  files_scanned: number;
  notes?: string;
};

export default function DatasetManager() {
  const [stats, setStats] = useState<DatasetStats | null>(null);
  const [results, setResults] = useState<SearchResult[]>([]);
  const [query, setQuery] = useState("");
  const [dataset, setDataset] = useState("");
  const [datasetName, setDatasetName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [importReport, setImportReport] = useState<ImportResult | null>(null);

  const [expandedRecord, setExpandedRecord] = useState<number | null>(null);
  const [fullRecord, setFullRecord] = useState<FullRecord | null>(null);
  const [recordLoading, setRecordLoading] = useState(false);
  const [recordError, setRecordError] = useState("");

  async function loadStats() {
    const response = await fetch(`${API_BASE}/api/datasets/stats`, { headers: authHeaders() });

    if (!response.ok) {
      throw new Error("Could not load dataset statistics. Check FastAPI.");
    }

    setStats(await response.json());
  }

  async function search() {
    setBusy(true);
    setError("");

    try {
      const params = new URLSearchParams({
        q: query,
        limit: "25",
      });

      if (dataset) params.set("dataset", dataset);

      const response = await fetch(
        `${API_BASE}/api/datasets/search?${params}`,
        { headers: authHeaders() }
      );

      if (!response.ok) throw new Error("Search failed.");

      const data = await response.json();
      setResults(data.results || []);
      setExpandedRecord(null);
      setFullRecord(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setBusy(false);
    }
  }

  async function viewFullRecord(recordId: number) {
    if (expandedRecord === recordId) {
      setExpandedRecord(null);
      setFullRecord(null);
      setRecordError("");
      return;
    }

    setExpandedRecord(recordId);
    setFullRecord(null);
    setRecordError("");
    setRecordLoading(true);

    try {
      const response = await fetch(
        `${API_BASE}/api/datasets/record/${recordId}`,
        { headers: authHeaders() }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not load full record.");
      }

      setFullRecord(data);
    } catch (err) {
      setRecordError(
        err instanceof Error ? err.message : "Could not load full record."
      );
    } finally {
      setRecordLoading(false);
    }
  }

  async function importZip(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const uploadForm = event.currentTarget;

    if (!file) {
      setError("Choose a ZIP file first.");
      return;
    }

    setBusy(true);
    setError("");
    setMessage("");
    setImportReport(null);

    try {
      const form = new FormData();
      form.append("file", file);

      if (datasetName.trim()) {
        form.append("dataset_name", datasetName.trim());
      }

      const response = await fetch(`${API_BASE}/api/datasets/import`, {
        method: "POST",
        headers: authHeaders(),
        body: form,
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Import failed.");
      }

      setImportReport(data as ImportResult);
      setMessage(`Finished scanning "${data.dataset_name}".`);
      setFile(null);
      setDatasetName("");

      uploadForm.reset();

      await loadStats();
      await search();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    loadStats().catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    search();
  }, [dataset]);

  // Display metadata as formatted JSON.
  function formatMetadata(value: unknown): string {
    if (value === null || value === undefined || value === "") {
      return "No metadata stored.";
    }

    if (typeof value === "object") {
      return JSON.stringify(value, null, 2);
    }

    if (typeof value === "string") {
      try {
        const parsed = JSON.parse(value);
        return JSON.stringify(parsed, null, 2);
      } catch {
        // Preserve the original text if it is not valid JSON.
        return value;
      }
    }

    return String(value);
  }

  function RecordField({
    label,
    value,
  }: {
    label: string;
    value: unknown;
  }) {
    if (value === null || value === undefined || value === "") return null;

    return (
      <div style={{ marginBottom: 12 }}>
        <strong>{label}</strong>
        <pre style={codeStyle}>{formatMetadata(value)}</pre>
      </div>
    );
  }

  return (
    <main style={{ maxWidth: 1100, margin: "0 auto", padding: 24, color: "inherit" }}>
      <header style={{ marginBottom: 22 }}>
        <h1 style={{ marginBottom: 6 }}>Dataset Manager</h1>
        <p style={{ opacity: 0.7, marginTop: 0 }}>
          Upload ZIP archives from different sources. The importer scans code
          and dataset files and stores relevant records for your predictive
          code assistant.
        </p>
      </header>

      {error && <div role="alert" style={alertStyle}>{error}</div>}
      {message && <div role="status" style={successStyle}>{message}</div>}

      <section style={panelStyle}>
        <h2 style={h2Style}>Dataset overview</h2>

        <div style={{ fontSize: 32, fontWeight: 700 }}>
          {stats?.total_records?.toLocaleString() ?? "—"}
        </div>

        <div style={{ opacity: 0.65, marginBottom: 14 }}>
          Total indexed records
        </div>

        <div style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit,minmax(210px,1fr))",
          gap: 12,
        }}>
          {(stats?.datasets || []).map((item) => (
            <div key={item.dataset_name} style={miniCard}>
              <strong>{item.dataset_name}</strong>
              <div style={{ fontSize: 24, marginTop: 8 }}>
                {(item.record_count ?? item.imported_records ?? 0).toLocaleString()}
              </div>
              <small style={{ opacity: 0.65 }}>records currently stored</small>
              {item.archive_name && (
                <small style={{ display: "block", opacity: 0.55, marginTop: 5 }}>
                  {item.archive_name}
                </small>
              )}
            </div>
          ))}

          {!stats?.datasets?.length && (
            <p>No datasets registered yet. Import a ZIP below.</p>
          )}
        </div>

        <button
          style={secondaryButton}
          onClick={() => loadStats().catch((err) => setError(err.message))}
        >
          Refresh statistics
        </button>
      </section>

      <section style={panelStyle}>
        <h2 style={h2Style}>Universal ZIP importer</h2>

        <p style={{ opacity: 0.75 }}>
          Upload a ZIP containing code or relevant dataset files. CSV, TSV,
          JSON, JSONL, patches, diffs and source code are supported.
          Unrelated files are skipped. Maximum compressed upload: 500 MB.
        </p>

        <form onSubmit={importZip} style={{ display: "grid", gap: 12 }}>
          <label style={{ display: "grid", gap: 6 }}>
            <strong>Dataset name (optional)</strong>
            <input
              value={datasetName}
              onChange={(event) => setDatasetName(event.target.value)}
              placeholder="Leave blank to use the ZIP filename"
              style={textInput}
              maxLength={120}
            />
          </label>

          <label style={{ display: "grid", gap: 6 }}>
            <strong>Choose ZIP file</strong>
            <input
              type="file"
              accept=".zip,application/zip"
              onChange={(event) =>
                setFile(event.target.files?.[0] || null)
              }
            />
          </label>

          {file && (
            <small style={{ opacity: 0.7 }}>
              Selected: {file.name} · {(file.size / (1024 * 1024)).toFixed(2)} MB
            </small>
          )}

          <div>
            <button disabled={busy || !file} style={primaryButton}>
              {busy ? "Scanning and importing…" : "Scan and import ZIP"}
            </button>
          </div>
        </form>

        {importReport && (
          <div style={{ ...miniCard, marginTop: 16 }}>
            <strong>Import report</strong>
            <div style={reportGrid}>
              <ReportValue label="Files scanned" value={importReport.files_scanned} />
              <ReportValue label="Relevant records found" value={importReport.records_seen} />
              <ReportValue label="Records skipped" value={importReport.records_skipped} />
              <ReportValue
                label="Large/unreadable files"
                value={importReport.oversized_or_unreadable_files}
              />
              <ReportValue
                label="Total records in dataset"
                value={importReport.total_records_for_dataset}
              />
            </div>
            {importReport.notes && (
              <p style={{ opacity: 0.7, marginBottom: 0 }}>
                {importReport.notes}
              </p>
            )}
          </div>
        )}

        <small style={{ display: "block", opacity: 0.6, marginTop: 12 }}>
          Safety: imported code is stored as data and never executed.
        </small>
      </section>

      <section style={panelStyle}>
        <h2 style={h2Style}>Search stored examples</h2>

        <div style={{
          display: "flex",
          flexWrap: "wrap",
          gap: 10,
          marginBottom: 14,
        }}>
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") search();
            }}
            placeholder="Search issue, CVE, CWE or code…"
            style={textInput}
          />

          <select
            value={dataset}
            onChange={(event) => setDataset(event.target.value)}
            style={textInput}
          >
            <option value="">All datasets</option>
            {(stats?.datasets || []).map((item) => (
              <option key={item.dataset_name} value={item.dataset_name}>
                {item.dataset_name}
              </option>
            ))}
          </select>

          <button
            style={secondaryButton}
            onClick={search}
            disabled={busy}
          >
            Search
          </button>
        </div>

        <div style={{ display: "grid", gap: 10 }}>
          {results.map((item) => (
            <article key={item.id} style={miniCard}>
              <div style={{
                display: "flex",
                justifyContent: "space-between",
                gap: 10,
                flexWrap: "wrap",
              }}>
                <strong>{item.dataset_name} · #{item.id}</strong>
                <small>
                  {item.language || "Unknown language"} ·{" "}
                  {item.issue_type || item.record_type || "Example"}
                </small>
              </div>

              <p style={{ marginBottom: 6 }}>
                {item.description || "No description supplied."}
              </p>

              {item.source_path && (
                <small style={{ opacity: 0.65 }}>
                  File: {item.source_path}
                </small>
              )}

              {item.source_id && (
                <small style={{ display: "block", opacity: 0.65 }}>
                  Source ID: {item.source_id}
                </small>
              )}

              {(item.code_preview || item.patch_preview) && (
                <pre style={codeStyle}>
                  {item.code_preview || item.patch_preview}
                </pre>
              )}

              <button
                style={secondaryButton}
                onClick={() => viewFullRecord(item.id)}
                disabled={recordLoading && expandedRecord === item.id}
              >
                {expandedRecord === item.id
                  ? "Hide full metadata"
                  : "View full metadata"}
              </button>

              {expandedRecord === item.id && (
                <div style={{
                  marginTop: 16,
                  padding: 14,
                  border: "1px solid #8885",
                  borderRadius: 10,
                }}>
                  <h3 style={{ marginTop: 0 }}>Complete stored record</h3>

                  {recordLoading && <p>Loading complete record…</p>}

                  {recordError && (
                    <div role="alert" style={alertStyle}>
                      {recordError}
                    </div>
                  )}

                  {fullRecord && fullRecord.id === item.id && (
                    <>
                      <h4>Stored metadata (original JSON)</h4>
                      <pre style={fullJsonStyle}>
                        {formatMetadata(fullRecord.metadata_json)}
                      </pre>

                      <h4>Extracted record fields</h4>

                      <RecordField label="Dataset" value={fullRecord.dataset_name} />
                      <RecordField label="Record ID" value={fullRecord.id} />
                      <RecordField label="Label" value={fullRecord.label} />
                      <RecordField label="Language" value={fullRecord.language} />
                      <RecordField label="Record type" value={fullRecord.record_type} />
                      <RecordField label="Issue type" value={fullRecord.issue_type} />
                      <RecordField label="Severity" value={fullRecord.severity} />
                      <RecordField label="Description" value={fullRecord.description} />
                      <RecordField label="Source ID" value={fullRecord.source_id} />
                      <RecordField label="Source path" value={fullRecord.source_path} />
                      <RecordField label="Created at" value={fullRecord.created_at} />

                      <RecordField label="Complete code" value={fullRecord.code} />
                      <RecordField label="Code before" value={fullRecord.code_before} />
                      <RecordField label="Code after" value={fullRecord.code_after} />
                      <RecordField label="Patch" value={fullRecord.patch} />

                      <h4>Complete database record (all columns)</h4>
                      <pre style={fullJsonStyle}>
                        {JSON.stringify(fullRecord, null, 2)}
                      </pre>
                    </>
                  )}
                </div>
              )}
            </article>
          ))}

          {!results.length && (
            <p style={{ opacity: 0.65 }}>
              No matching records. Try another search.
            </p>
          )}
        </div>
      </section>
    </main>
  );
}

function ReportValue({
  label,
  value,
}: {
  label: string;
  value: number;
}) {
  return (
    <div>
      <div style={{ fontSize: 22, fontWeight: 700 }}>
        {Number(value || 0).toLocaleString()}
      </div>
      <small style={{ opacity: 0.65 }}>{label}</small>
    </div>
  );
}

const panelStyle: React.CSSProperties = {
  border: "1px solid #8885",
  borderRadius: 12,
  padding: 18,
  marginBottom: 18,
};

const miniCard: React.CSSProperties = {
  border: "1px solid #8884",
  borderRadius: 10,
  padding: 14,
  minWidth: 0,
};

const h2Style: React.CSSProperties = {
  fontSize: 18,
  marginTop: 0,
};

const primaryButton: React.CSSProperties = {
  background: "#2563eb",
  color: "white",
  border: 0,
  borderRadius: 8,
  padding: "10px 16px",
  cursor: "pointer",
};

const secondaryButton: React.CSSProperties = {
  background: "transparent",
  color: "inherit",
  border: "1px solid #8888",
  borderRadius: 8,
  padding: "9px 14px",
  cursor: "pointer",
  marginTop: 14,
};

const textInput: React.CSSProperties = {
  minWidth: 220,
  flex: 1,
  padding: 10,
  borderRadius: 8,
  border: "1px solid #8888",
  background: "transparent",
  color: "inherit",
};

const codeStyle: React.CSSProperties = {
  overflowX: "auto",
  maxHeight: 220,
  padding: 12,
  borderRadius: 8,
  background: "#8881",
  fontSize: 12,
  whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
};

const fullJsonStyle: React.CSSProperties = {
  overflowX: "auto",
  maxHeight: 600,
  padding: 14,
  borderRadius: 8,
  background: "#8881",
  fontSize: 12,
  lineHeight: 1.6,
  whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
};

const alertStyle: React.CSSProperties = {
  background: "#b91c1c18",
  border: "1px solid #b91c1c66",
  padding: 12,
  borderRadius: 8,
  marginBottom: 12,
};

const successStyle: React.CSSProperties = {
  background: "#15803d18",
  border: "1px solid #15803d66",
  padding: 12,
  borderRadius: 8,
  marginBottom: 12,
};

const reportGrid: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fit,minmax(140px,1fr))",
  gap: 12,
  marginTop: 14,
};
