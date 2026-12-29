"""Universal, safety-conscious ZIP dataset importer.

Accepts ZIP archives containing common code/data formats. It extracts useful
code, bug, vulnerability, patch, test-case and metadata records without ever
executing uploaded content.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, Header, Depends

router = APIRouter(prefix="/api/datasets", tags=["Dataset Manager"])

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("CODE_DATASETS_DB", str(BASE_DIR / "database" / "code_datasets.db")))

MAX_ARCHIVE_BYTES = 500 * 1024 * 1024       # compressed upload
MAX_TOTAL_UNCOMPRESSED = 2 * 1024 * 1024 * 1024
MAX_FILES = 150_000
MAX_TEXT_FILE = 5 * 1024 * 1024
MAX_RECORDS_PER_IMPORT = 200_000
MAX_FIELD_CHARS = 1_000_000

CODE_EXTENSIONS = {
    ".py": "Python", ".pyi": "Python", ".ipynb": "Jupyter",
    ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cc": "C++",
    ".java": "Java", ".js": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go",
    ".rs": "Rust", ".rb": "Ruby", ".php": "PHP", ".cs": "C#",
    ".swift": "Swift", ".kt": "Kotlin", ".scala": "Scala",
    ".sql": "SQL", ".sh": "Shell", ".bash": "Shell",
    ".html": "HTML", ".css": "CSS", ".vue": "Vue", ".sol": "Solidity",
}
DATA_EXTENSIONS = {".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xml"}
TEXT_EXTENSIONS = {".txt", ".md", ".patch", ".diff", ".rst", ".log"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
CODE_KEYS = {
    "code", "source", "source_code", "content", "snippet", "function",
    "function_code", "program", "original_string", "code_snippet",
    "sourcecode", "text", "implementation",
}
PATCH_KEYS = {"patch", "diff", "bug_patch", "unified_diff"}
BEFORE_KEYS = {"before", "old_code", "buggy_code", "vulnerable_code", "code_before"}
AFTER_KEYS = {"after", "fixed_code", "corrected_code", "code_after", "repair"}
DESC_KEYS = {"description", "summary", "title", "docstring", "message", "details", "problem"}
LABEL_KEYS = {"label", "target", "class", "is_buggy", "vulnerable", "bug", "outcome"}
ISSUE_KEYS = {"cwe", "cwe_id", "cve", "cve_id", "issue_type", "bug_type", "vulnerability_type"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS dataset_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_name TEXT NOT NULL UNIQUE,
    archive_name TEXT,
    version TEXT,
    source_url TEXT,
    license TEXT,
    imported_records INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS code_examples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_name TEXT NOT NULL,
    language TEXT,
    record_type TEXT,
    label TEXT,
    issue_type TEXT,
    severity TEXT,
    description TEXT,
    code TEXT,
    code_before TEXT,
    code_after TEXT,
    patch TEXT,
    source_id TEXT,
    source_path TEXT,
    content_hash TEXT NOT NULL UNIQUE,
    metadata_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_examples_dataset ON code_examples(dataset_name);
CREATE INDEX IF NOT EXISTS idx_examples_language ON code_examples(language);
CREATE INDEX IF NOT EXISTS idx_examples_issue ON code_examples(issue_type);
CREATE INDEX IF NOT EXISTS idx_examples_hash ON code_examples(content_hash);
"""

def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=60000")
    conn.executescript(SCHEMA)
    return conn



def require_admin(authorization: Optional[str] = Header(default=None)):
    """Dataset Manager is restricted to authenticated admin accounts."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Admin sign-in required.")
    token = authorization.split(" ", 1)[1].strip()
    app_db = BASE_DIR / "database" / "app.db"
    try:
        conn = sqlite3.connect(app_db, timeout=10)
        conn.row_factory = sqlite3.Row
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        user = conn.execute(
            """SELECT u.role FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.token_hash=? AND s.expires_at > datetime('now')
                 AND u.account_status='active'""", (token_hash,)
        ).fetchone()
        conn.close()
    except sqlite3.Error:
        user = None
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Dataset Manager is available to administrators only.")
    return True


def clean_text(value: Any, limit: int = MAX_FIELD_CHARS) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        try:
            value = json.dumps(value, ensure_ascii=False)
        except Exception:
            value = str(value)
    value = str(value).strip()
    if not value:
        return None
    return value[:limit]

def sha(*parts: Any) -> str:
    h = hashlib.sha256()
    for part in parts:
        if part is not None:
            h.update(str(part).encode("utf-8", "replace"))
            h.update(b"\0")
    return h.hexdigest()

def insert_example(conn, dataset, *, language=None, record_type=None, label=None,
                   issue_type=None, severity=None, description=None, code=None,
                   code_before=None, code_after=None, patch=None, source_id=None,
                   source_path=None, metadata=None):
    # Content-based deduplication across repeated imports of the same archive.
    digest = sha(dataset, language, record_type, label, issue_type, description,
                 code, code_before, code_after, patch, source_id, source_path)
    cursor = conn.execute(
        """INSERT OR IGNORE INTO code_examples
        (dataset_name,language,record_type,label,issue_type,severity,description,
         code,code_before,code_after,patch,source_id,source_path,content_hash,
         metadata_json,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (dataset, language, record_type, clean_text(label), clean_text(issue_type),
         clean_text(severity), clean_text(description), clean_text(code),
         clean_text(code_before), clean_text(code_after), clean_text(patch),
         clean_text(source_id), clean_text(source_path), digest,
         json.dumps(metadata or {}, ensure_ascii=False, default=str)[:MAX_FIELD_CHARS],
         datetime.now(timezone.utc).isoformat())
    )
    return cursor.rowcount == 1

def safe_members(zf: zipfile.ZipFile):
    infos = zf.infolist()
    if len(infos) > MAX_FILES:
        raise ValueError(f"Archive has too many entries ({len(infos)}); limit is {MAX_FILES}.")
    total = sum(i.file_size for i in infos)
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise ValueError("Uncompressed archive size exceeds the 2 GB safety limit.")
    safe = []
    for info in infos:
        name = info.filename.replace("\\", "/")
        p = PurePosixPath(name)
        if p.is_absolute() or ".." in p.parts or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
            raise ValueError("Archive contains an unsafe file path.")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:  # symbolic link
            continue
        if info.is_dir():
            continue
        if any(part.lower() in SKIP_DIRS for part in p.parts):
            continue
        safe.append(info)
    return safe

def read_text(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> Optional[str]:
    if info.file_size > MAX_TEXT_FILE:
        return None
    try:
        raw = zf.read(info)
        if info.filename.lower().endswith((".jsonl.gz", ".gz")):
            import gzip
            with gzip.GzipFile(fileobj=io.BytesIO(raw), mode="rb") as compressed:
                raw = compressed.read(MAX_TEXT_FILE + 1)
            if len(raw) > MAX_TEXT_FILE:
                return None
        return raw.decode("utf-8-sig", "replace")
    except Exception:
        return None

def normalized_map(obj: dict) -> dict:
    result = {}
    for key, value in obj.items():
        normalized = re.sub(r"[^a-z0-9]+", "_", str(key).lower()).strip("_")
        result[normalized] = value
    return result

def pick(mapping: dict, keys):
    for key in keys:
        value = mapping.get(key)
        if value is not None and str(value).strip():
            return value
    return None

def infer_language(path: str, mapping: Optional[dict] = None) -> str:
    ext = Path(path).suffix.lower()
    if ext in CODE_EXTENSIONS:
        return CODE_EXTENSIONS[ext]
    if mapping:
        val = pick(mapping, {"language", "lang", "programming_language"})
        if val:
            return str(val)[:80]
    return "Unknown"

def is_relevant_record(mapping: dict) -> bool:
    keys = set(mapping)
    if keys.intersection(CODE_KEYS | PATCH_KEYS | BEFORE_KEYS | AFTER_KEYS):
        return True
    if keys.intersection(DESC_KEYS) and keys.intersection(LABEL_KEYS | ISSUE_KEYS):
        return True
    # Preserve records explicitly identified as code/security/test data.
    joined = " ".join(str(v)[:500] for v in mapping.values()).lower()
    signals = ("vulnerability", "buggy", "bug fix", "bugfix", "cwe-", "cve-",
               "test case", "security flaw", "source code", "code snippet")
    return any(signal in joined for signal in signals)

def import_mapping(conn, dataset: str, mapping: dict, path: str, row_id: str,
                   default_language: str, counters: dict):
    mapping = normalized_map(mapping)
    if not is_relevant_record(mapping):
        counters["skipped"] += 1
        return
    code = clean_text(pick(mapping, CODE_KEYS))
    patch = clean_text(pick(mapping, PATCH_KEYS))
    before = clean_text(pick(mapping, BEFORE_KEYS))
    after = clean_text(pick(mapping, AFTER_KEYS))
    description = clean_text(pick(mapping, DESC_KEYS))
    label = clean_text(pick(mapping, LABEL_KEYS))
    issue = clean_text(pick(mapping, ISSUE_KEYS))
    language = clean_text(pick(mapping, {"language", "lang", "programming_language"})) or default_language
    severity = clean_text(pick(mapping, {"severity", "risk", "cvss", "score"}))
    # Store original non-code fields as searchable provenance/metadata.
    metadata = {k: v for k, v in mapping.items()
                if k not in CODE_KEYS | PATCH_KEYS | BEFORE_KEYS | AFTER_KEYS}
    inserted = insert_example(
        conn, dataset, language=language, record_type="structured_dataset_record",
        label=label, issue_type=issue, severity=severity,
        description=description, code=code, code_before=before,
        code_after=after, patch=patch, source_id=row_id,
        source_path=path, metadata=metadata,
    )
    counters["seen" if inserted else "skipped"] += 1

def import_json_value(conn, dataset, value, path, counters, default_language):
    if isinstance(value, list):
        for index, item in enumerate(value):
            if counters["seen"] + counters["skipped"] >= MAX_RECORDS_PER_IMPORT:
                break
            if isinstance(item, dict):
                import_mapping(conn, dataset, item, path, str(index), default_language, counters)
            elif isinstance(item, str) and len(item.strip()) > 30:
                import_mapping(conn, dataset, {"code": item}, path, str(index), default_language, counters)
    elif isinstance(value, dict):
        # Common dataset wrappers: {"data":[...]}, {"records":[...]}, etc.
        nested = next((v for k, v in value.items()
                       if str(k).lower() in {"data", "records", "examples", "samples", "items"}
                       and isinstance(v, list)), None)
        if nested is not None:
            import_json_value(conn, dataset, nested, path, counters, default_language)
        else:
            import_mapping(conn, dataset, value, path, "1", default_language, counters)

def process_member(conn, dataset, zf, info, counters):
    if counters["seen"] + counters["skipped"] >= MAX_RECORDS_PER_IMPORT:
        return
    path = info.filename
    ext = Path(path).suffix.lower()
    lower_path = path.lower()
    recognized = (
        ext in CODE_EXTENSIONS
        or ext in DATA_EXTENSIONS
        or ext in TEXT_EXTENSIONS
        or ext == ".xml"
        or lower_path.endswith(".jsonl.gz")
    )
    if not recognized:
        counters["skipped"] += 1
        return
    # CodeSearchNet and other repositories often store compressed JSONL.
    text = read_text(zf, info)
    if text is None:
        counters["oversized_or_unreadable"] += 1
        return
    language = infer_language(path)

    if lower_path.endswith((".jsonl", ".ndjson", ".jsonl.gz")):
        for line_no, line in enumerate(text.splitlines(), 1):
            if counters["seen"] + counters["skipped"] >= MAX_RECORDS_PER_IMPORT:
                break
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                counters["skipped"] += 1
                continue
            if isinstance(obj, dict):
                import_mapping(conn, dataset, obj, path, str(line_no), language, counters)
        return

    if ext == ".json":
        try:
            obj = json.loads(text)
            import_json_value(conn, dataset, obj, path, counters, language)
        except Exception:
            counters["skipped"] += 1
        return

    if ext in {".csv", ".tsv"}:
        try:
            delimiter = "\t" if ext == ".tsv" else ","
            reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
            for row_no, row in enumerate(reader, 1):
                if counters["seen"] + counters["skipped"] >= MAX_RECORDS_PER_IMPORT:
                    break
                import_mapping(conn, dataset, row, path, str(row_no), language, counters)
        except Exception:
            counters["skipped"] += 1
        return

    if ext in CODE_EXTENSIONS:
        # A source file itself is useful even when it has no labels.
        inserted = insert_example(
            conn, dataset, language=language, record_type="source_code",
            description=f"Source file imported from {Path(path).name}",
            code=text, source_id=Path(path).stem, source_path=path,
            metadata={"file_extension": ext},
        )
        counters["seen" if inserted else "skipped"] += 1
        return

    if ext in {".patch", ".diff"}:
        inserted = insert_example(
            conn, dataset, language=language, record_type="code_patch",
            description=f"Patch imported from {Path(path).name}",
            patch=text, source_id=Path(path).stem, source_path=path,
        )
        counters["seen" if inserted else "skipped"] += 1
        return

    # Text/Markdown/XML and extensionless files are only kept if they look relevant.
    if ext in TEXT_EXTENSIONS or ext == ".xml" or not ext:
        low = text.lower()
        if any(term in low for term in ("vulnerability", "bug", "cwe-", "cve-",
                                         "stack trace", "expected output", "actual output",
                                         "test case", "source code", "def ", "class ")):
            inserted = insert_example(
                conn, dataset, language=language, record_type="relevant_text",
                description=f"Relevant text from {Path(path).name}",
                code=text if any(token in low for token in ("def ", "class ", "function")) else None,
                source_id=Path(path).stem, source_path=path,
                metadata={"file_extension": ext or "none", "text_excerpt": text[:4000]},
            )
            counters["seen" if inserted else "skipped"] += 1
        else:
            counters["skipped"] += 1
        return

    counters["skipped"] += 1

def guess_dataset_name(filename: str) -> str:
    name = Path(filename).stem
    name = re.sub(r"[_-](main|master|develop|release|dataset)$", "", name, flags=re.I)
    name = re.sub(r"[^A-Za-z0-9 ._-]+", "_", name).strip(" ._-")
    return (name or "Uploaded Dataset")[:120]

@router.on_event("startup")
def ensure_db():
    conn = connect()
    conn.close()

@router.get("/stats")
def stats(_admin: bool = Depends(require_admin)):
    conn = connect()
    try:
        datasets = [dict(r) for r in conn.execute(
            """SELECT dataset_name,archive_name,version,source_url,license,
                      imported_records,imported_at,notes
               FROM dataset_sources ORDER BY dataset_name"""
        )]
        actual = {r["dataset_name"]: r["n"] for r in conn.execute(
            "SELECT dataset_name,COUNT(*) n FROM code_examples GROUP BY dataset_name"
        )}
        for item in datasets:
            item["record_count"] = actual.get(item["dataset_name"], 0)
        total = conn.execute("SELECT COUNT(*) FROM code_examples").fetchone()[0]
        return {"database": str(DB_PATH), "total_records": total, "datasets": datasets}
    finally:
        conn.close()

@router.get("/search")
def search(q: str = Query("", max_length=300), dataset: Optional[str] = None,
           language: Optional[str] = None, limit: int = Query(20, ge=1, le=100),
           offset: int = Query(0, ge=0), _admin: bool = Depends(require_admin)):
    conn = connect()
    try:
        where, args = [], []
        if dataset:
            where.append("dataset_name=?")
            args.append(dataset)
        if language:
            where.append("language=?")
            args.append(language)
        if q:
            where.append("(description LIKE ? OR issue_type LIKE ? OR source_id LIKE ? OR code LIKE ? OR patch LIKE ? OR metadata_json LIKE ?)")
            like = f"%{q}%"
            args.extend([like] * 6)
        clause = " WHERE " + " AND ".join(where) if where else ""
        rows = conn.execute(
            f"""SELECT id,dataset_name,language,record_type,label,issue_type,severity,
                       description,substr(code,1,1200) code_preview,
                       substr(patch,1,1200) patch_preview,source_id,source_path
                FROM code_examples{clause} ORDER BY id DESC LIMIT ? OFFSET ?""",
            args + [limit, offset]
        ).fetchall()
        total = conn.execute(f"SELECT COUNT(*) FROM code_examples{clause}", args).fetchone()[0]
        return {"total": total, "limit": limit, "offset": offset,
                "results": [dict(r) for r in rows]}
    finally:
        conn.close()

@router.post("/import")
async def import_zip(file: UploadFile = File(...),
                     dataset_name: Optional[str] = Form(None), _admin: bool = Depends(require_admin)):
    filename = Path(file.filename or "upload.zip").name
    if not filename.lower().endswith(".zip"):
        raise HTTPException(400, "Please upload a .zip archive.")
    temp_path = None
    try:
        size = 0
        with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
            temp_path = tmp.name
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ARCHIVE_BYTES:
                    raise HTTPException(413, "ZIP exceeds the 500 MB upload limit.")
                tmp.write(chunk)

        with zipfile.ZipFile(temp_path) as zf:
            members = safe_members(zf)
            name = (dataset_name or "").strip() or guess_dataset_name(filename)
            if len(name) > 120:
                raise HTTPException(400, "Dataset name must be 120 characters or fewer.")
            counters = {"seen": 0, "skipped": 0, "oversized_or_unreadable": 0}
            conn = connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                for index, info in enumerate(members, 1):
                    process_member(conn, name, zf, info, counters)
                    if index % 500 == 0:
                        conn.commit()
                        conn.execute("BEGIN IMMEDIATE")
                notes = (
                    "Universal importer scanned common code and data formats. "
                    "Only relevant records were stored; uploaded code was never executed. "
                    "Unknown or unrelated formats may be skipped and may require custom mapping."
                )
                conn.execute(
                    """INSERT INTO dataset_sources
                       (dataset_name,archive_name,imported_records,imported_at,notes)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(dataset_name) DO UPDATE SET
                       archive_name=excluded.archive_name,
                       imported_records=(SELECT COUNT(*) FROM code_examples
                                         WHERE dataset_name=excluded.dataset_name),
                       imported_at=excluded.imported_at,notes=excluded.notes""",
                    (name, filename, counters["seen"],
                     datetime.now(timezone.utc).isoformat(), notes)
                )
                conn.commit()
                actual = conn.execute(
                    "SELECT COUNT(*) FROM code_examples WHERE dataset_name=?", (name,)
                ).fetchone()[0]
                return {
                    "message": "ZIP scan and import completed.",
                    "dataset_name": name,
                    "records_seen": counters["seen"],
                    "total_records_for_dataset": actual,
                    "records_skipped": counters["skipped"],
                    "oversized_or_unreadable_files": counters["oversized_or_unreadable"],
                    "files_scanned": len(members),
                    "notes": notes
                }
            except HTTPException:
                conn.rollback()
                raise
            except Exception as exc:
                conn.rollback()
                raise HTTPException(400, f"Import failed and was rolled back: {exc}")
            finally:
                conn.close()
    except zipfile.BadZipFile:
        raise HTTPException(400, "The uploaded ZIP file is invalid or corrupted.")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    finally:
        await file.close()
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

@router.get("/record/{record_id}")
def get_record(record_id: int, _admin: bool = Depends(require_admin)):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM code_examples WHERE id=?", (record_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Record not found")
        return dict(row)
    finally:
        conn.close()
