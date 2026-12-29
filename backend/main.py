
from fastapi import FastAPI, UploadFile, File, HTTPException, Header
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware
from analysis_engine import router as analysis_engine_router
from alternatives_engine import router as alternatives_router
from project_intelligence import router as project_intelligence_router


from pathlib import Path, PurePosixPath
import re
import zipfile
import shutil
import uuid
import sqlite3
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from dataset_manager.router import router as dataset_manager_router
from database import get_connection, initialize_database


app = FastAPI(title="Predictive Code Assistant API")


def _password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 260000)
    return salt.hex() + "$" + digest.hex()


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, expected = stored.split("$", 1)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 260000).hex()
        return secrets.compare_digest(actual, expected)
    except Exception:
        return False


def _current_user_from_token(token: str):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = get_connection()
    try:
        row = connection.execute(
            """SELECT u.id, u.name, u.email, u.role
               FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.token_hash=? AND s.expires_at > datetime('now')
                 AND u.account_status='active'""",
            (token_hash,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


@app.post("/api/auth/register")
def register_account(payload: dict):
    name = str(payload.get("name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))
    if len(name) < 2 or len(email) < 5 or "@" not in email:
        raise HTTPException(status_code=422, detail="Enter a valid name and email.")
    if len(password) < 8:
        raise HTTPException(status_code=422, detail="Password must contain at least 8 characters.")
    connection = get_connection()
    try:
        admins = connection.execute("SELECT COUNT(*) AS total FROM users WHERE role='admin'").fetchone()["total"]
        role = "admin" if admins == 0 else "developer"
        user_id = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO users (id,name,email,password_hash,role) VALUES (?,?,?,?,?)",
            (user_id, name, email, _password_hash(password), role),
        )
        connection.commit()
        return {"message": "Account created. Please sign in.", "role": role}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    finally:
        connection.close()


@app.post("/api/auth/login")
def login_account(payload: dict):
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))
    connection = get_connection()
    try:
        user = connection.execute(
            "SELECT id,name,email,password_hash,role FROM users WHERE email=? AND account_status='active'",
            (email,),
        ).fetchone()
        if not user or not user["password_hash"] or not _verify_password(password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Incorrect email or password.")
        token = secrets.token_urlsafe(40)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        expires = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        connection.execute(
            "INSERT INTO sessions (id,user_id,token_hash,expires_at) VALUES (?,?,?,?)",
            (str(uuid.uuid4()), user["id"], token_hash, expires),
        )
        connection.commit()
        return {"token": token, "user": {"id": user["id"], "name": user["name"], "email": user["email"], "role": user["role"]}}
    finally:
        connection.close()


@app.get("/api/auth/me")
def auth_me(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Please sign in.")
    user = _current_user_from_token(authorization.split(" ", 1)[1])
    if not user:
        raise HTTPException(status_code=401, detail="Session expired. Please sign in again.")
    return {"user": user}


@app.post("/api/auth/logout")
def logout_account(payload: dict):
    token = str(payload.get("token", ""))
    if token:
        connection = get_connection()
        try:
            connection.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
            connection.commit()
        finally:
            connection.close()
    return {"message": "Signed out."}


app.include_router(dataset_manager_router)
app.include_router(analysis_engine_router)
app.include_router(alternatives_router)
app.include_router(project_intelligence_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploaded_projects"
UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)


# Initialize application database when backend starts
@app.on_event("startup")
def startup():
    initialize_database()
    # Rebase legacy absolute paths so the project remains portable after extraction.
    connection = get_connection()
    try:
        rows = connection.execute("SELECT id FROM projects").fetchall()
        for row in rows:
            project_folder = (UPLOAD_FOLDER / row["id"]).resolve()
            if project_folder.is_dir():
                connection.execute(
                    "UPDATE projects SET project_path = ? WHERE id = ?",
                    (str(project_folder), row["id"]),
                )
        connection.commit()
    finally:
        connection.close()


def get_project_path(project_id: str):
    path = (UPLOAD_FOLDER / project_id).resolve()

    if path.parent != UPLOAD_FOLDER or not path.is_dir():
        raise HTTPException(status_code=404, detail="Project not found")

    return path


def detect_language(file_path: Path):
    extensions = {
        ".py": "Python",
        ".js": "JavaScript",
        ".jsx": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".java": "Java",
        ".c": "C",
        ".cpp": "C++",
        ".h": "C/C++",
        ".cs": "C#",
        ".php": "PHP",
        ".go": "Go",
        ".rs": "Rust",
        ".html": "HTML",
        ".css": "CSS",
        ".sql": "SQL",
        ".ipynb": "Jupyter Notebook",
    }

    return extensions.get(file_path.suffix.lower(), "Other")


def register_project_in_database(project_id, project_name, project_path):
    """Save project and its file metadata in app.db."""

    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT INTO projects (
                id,
                owner_id,
                project_name,
                project_path
            )
            VALUES (?, NULL, ?, ?)
            """,
            (
                project_id,
                project_name,
                str(project_path),
            ),
        )

        for item in project_path.rglob("*"):
            if not item.is_file():
                continue

            relative_path = item.relative_to(project_path).as_posix()

            connection.execute(
                """
                INSERT INTO project_files (
                    project_id,
                    file_name,
                    file_path,
                    language,
                    file_size
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    item.name,
                    relative_path,
                    detect_language(item),
                    item.stat().st_size,
                ),
            )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


@app.get("/")
def home():
    return {
        "message": "Predictive Code Assistant Backend is running!"
    }


# 1. Upload a project ZIP and register it in app.db
@app.post("/upload-project-zip")
async def upload_project_zip(file: UploadFile = File(...)):
    """Safely extract a ZIP into a unique project folder and persist it."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Please upload a ZIP file.")

    # UploadFile uses a spooled temporary file; inspect size without copying
    # the entire archive into application memory.
    try:
        file.file.seek(0, 2)
        archive_size = file.file.tell()
        file.file.seek(0)
    except OSError:
        raise HTTPException(status_code=400, detail="Could not read the uploaded ZIP.")

    MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
    MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
    MAX_FILES = 10000
    MAX_SINGLE_FILE_BYTES = 100 * 1024 * 1024
    if archive_size <= 0:
        raise HTTPException(status_code=400, detail="The uploaded ZIP is empty.")
    if archive_size > MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="ZIP file exceeds the 500 MB upload limit.")

    project_id = str(uuid.uuid4())
    project_name = Path(file.filename).stem[:180] or "Uploaded project"
    project_path = (UPLOAD_FOLDER / project_id).resolve()
    project_path.mkdir(parents=True, exist_ok=False)

    ignored_dirs = {
        "venv", ".venv", ".git", "__pycache__", "node_modules",
        ".idea", ".vscode", ".pytest_cache", ".mypy_cache",
    }

    try:
        with zipfile.ZipFile(file.file) as archive:
            members = archive.infolist()
            if len(members) > MAX_FILES:
                raise ValueError(f"ZIP contains too many entries (maximum {MAX_FILES}).")

            total_size = sum(item.file_size for item in members)
            if total_size > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Uncompressed project exceeds the 1 GB limit.")

            for item in members:
                raw_name = item.filename.replace("\\", "/")
                if not raw_name or "\x00" in raw_name or re.match(r"^[a-zA-Z]:", raw_name):
                    raise ValueError("ZIP contains an invalid file path.")

                relative_path = PurePosixPath(raw_name)
                if relative_path.is_absolute() or ".." in relative_path.parts:
                    raise ValueError("ZIP contains an unsafe file path.")
                if raw_name.startswith("__MACOSX/") or any(
                    part in ignored_dirs for part in relative_path.parts
                ):
                    continue

                # Ignore symlinks and special filesystem entries.
                unix_mode = (item.external_attr >> 16) & 0o170000
                if unix_mode not in (0, 0o100000, 0o040000):
                    continue

                target = (project_path / Path(*relative_path.parts)).resolve()
                if not target.is_relative_to(project_path):
                    raise ValueError("ZIP contains a path outside the project folder.")

                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if item.file_size > MAX_SINGLE_FILE_BYTES:
                    continue

                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item, "r") as source, target.open("wb") as destination:
                    copied = 0
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        copied += len(chunk)
                        if copied > MAX_SINGLE_FILE_BYTES:
                            destination.close()
                            target.unlink(missing_ok=True)
                            break
                        destination.write(chunk)

        register_project_in_database(project_id, project_name, project_path)

    except (zipfile.BadZipFile, ValueError, OSError, sqlite3.Error) as error:
        shutil.rmtree(project_path, ignore_errors=True)
        raise HTTPException(
            status_code=400,
            detail=str(error) if isinstance(error, ValueError)
            else "Project upload or database registration failed.",
        )
    except Exception:
        shutil.rmtree(project_path, ignore_errors=True)
        raise HTTPException(status_code=500, detail="Unexpected error while saving project.")
    finally:
        await file.close()

    return {
        "message": "Project uploaded and registered successfully.",
        "project_id": project_id,
        "project_name": project_name,
    }


@app.get("/projects/{project_id}/files")
def get_project_files(project_id: str):

    project_path = get_project_path(project_id)

    result = []

    for item in sorted(project_path.rglob("*")):

        if not item.is_file():
            continue

        relative_path = item.relative_to(project_path).as_posix()

        result.append({
            "name": item.name,
            "path": relative_path,
            "type": "python" if item.suffix.lower() == ".py" else "file"
        })

    return {
        "project_id": project_id,
        "total_files": len(result),
        "files": result
    }


# 3. Read an individual project file
@app.get("/projects/{project_id}/file")
def read_project_file(project_id: str, path: str):

    project_path = get_project_path(project_id)

    relative_path = PurePosixPath(path)

    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise HTTPException(
            status_code=400,
            detail="Invalid file path"
        )

    file_path = project_path.joinpath(*relative_path.parts).resolve()

    if not file_path.is_relative_to(project_path):
        raise HTTPException(
            status_code=400,
            detail="Invalid file path"
        )

    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="File not found"
        )

    if file_path.stat().st_size > 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="File is larger than 1 MB"
        )

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=415,
            detail="This file is not UTF-8 text"
        )

    return {
        "filename": file_path.name,
        "path": path,
        "content": content
    }

# Save an edited project file before analysis.
@app.put("/projects/{project_id}/file")
def save_project_file(project_id: str, path: str, payload: dict):
    project_path = get_project_path(project_id)
    relative_path = PurePosixPath(path)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise HTTPException(status_code=400, detail="Invalid file path")
    file_path = project_path.joinpath(*relative_path.parts).resolve()
    if not file_path.is_relative_to(project_path):
        raise HTTPException(status_code=400, detail="Invalid file path")
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    content = payload.get("content")
    if not isinstance(content, str):
        raise HTTPException(status_code=422, detail="content must be a string")
    if len(content.encode("utf-8")) > 1024 * 1024:
        raise HTTPException(status_code=413, detail="File is larger than 1 MB")
    file_path.write_text(content, encoding="utf-8")
    return {"message": "File saved", "path": relative_path.as_posix(), "bytes": len(content.encode("utf-8"))}


# 4. Get all projects saved in the application database
@app.get("/api/projects")
def get_saved_projects():

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT
                p.id,
                p.project_name,
                p.project_path,
                p.description,
                p.created_at,
                COUNT(pf.id) AS total_files
            FROM projects p
            LEFT JOIN project_files pf
                ON p.id = pf.project_id
            GROUP BY p.id
            ORDER BY p.created_at DESC
            """
        ).fetchall()

        return {
            "total_projects": len(rows),
            "projects": [dict(row) for row in rows]
        }

    finally:
        connection.close()

class ProjectIntentUpdate(BaseModel):
    intent: str = Field(default="", max_length=10000)


@app.put("/api/projects/{project_id}/intent")
def update_project_intent(project_id: str, request: ProjectIntentUpdate):
    get_project_path(project_id)
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE projects SET description = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (request.intent.strip(), project_id),
        )
        connection.commit()
        return {"project_id": project_id, "intent": request.intent.strip()}
    finally:
        connection.close()


@app.get("/api/projects/{project_id}/risk-history")
def get_project_risk_history(project_id: str, limit: int = 50):
    get_project_path(project_id)
    limit = max(1, min(limit, 200))
    connection = get_connection()
    try:
        analyses = connection.execute(
            """
            SELECT id, created_at, intent, total_findings, analysis_status, code_snapshot
            FROM analysis_runs
            WHERE project_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (project_id, limit),
        ).fetchall()

        if not analyses:
            return {"project_id": project_id, "total_analyses": 0, "runs": []}

        analysis_ids = [row["id"] for row in analyses]
        placeholders = ",".join("?" for _ in analysis_ids)
        finding_rows = connection.execute(
            f"""
            SELECT id, analysis_id, category, severity, title, description,
                   file_path, line_number, evidence, recommendation,
                   confidence, is_verified, created_at
            FROM findings
            WHERE analysis_id IN ({placeholders})
            ORDER BY
                CASE LOWER(severity)
                    WHEN 'critical' THEN 1
                    WHEN 'high' THEN 2
                    WHEN 'medium' THEN 3
                    WHEN 'low' THEN 4
                    ELSE 5
                END,
                file_path, line_number
            """,
            analysis_ids,
        ).fetchall()

        by_analysis = {}
        for row in finding_rows:
            by_analysis.setdefault(row["analysis_id"], []).append(dict(row))

        runs = []
        for row in analyses:
            item = dict(row)
            item["findings"] = by_analysis.get(row["id"], [])
            runs.append(item)

        return {"project_id": project_id, "total_analyses": len(runs), "runs": runs}
    finally:
        connection.close()


# 5. Save project memory
@app.post("/api/projects/{project_id}/memory")
def save_project_memory(
    project_id: str,
    memory_type: str,
    memory_content: str,
    memory_key: str = None
):

    get_project_path(project_id)

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            INSERT INTO project_memory (
                project_id,
                memory_type,
                memory_key,
                memory_content
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                project_id,
                memory_type,
                memory_key,
                memory_content
            )
        )

        connection.commit()

        return {
            "message": "Project memory saved successfully",
            "memory_id": cursor.lastrowid
        }

    finally:
        connection.close()


# 6. Retrieve project memory
@app.get("/api/projects/{project_id}/memory")
def get_project_memory(project_id: str):

    get_project_path(project_id)

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT *
            FROM project_memory
            WHERE project_id = ?
            ORDER BY created_at DESC
            """,
            (project_id,)
        ).fetchall()

        return {
            "project_id": project_id,
            "total_memories": len(rows),
            "memories": [dict(row) for row in rows]
        }

    finally:
        connection.close()


# 7. Delete project memory
@app.delete("/api/projects/{project_id}/memory/{memory_id}")
def delete_project_memory(project_id: str, memory_id: int):

    get_project_path(project_id)

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            DELETE FROM project_memory
            WHERE id = ? AND project_id = ?
            """,
            (memory_id, project_id)
        )

        connection.commit()

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Memory not found"
            )

        return {"message": "Project memory deleted successfully"}

    finally:
        connection.close()

from typing import Optional, List, Literal

# Request models
class AnalysisRequest(BaseModel):
    project_id: str
    file_path: Optional[str] = None
    intent: Optional[str] = None
    code_snapshot: Optional[str] = None

class FindingRequest(BaseModel):
    category: str
    severity: Literal["low", "medium", "high", "critical"]
    title: str
    description: Optional[str] = None
    file_path: Optional[str] = None
    line_number: Optional[int] = None
    evidence: Optional[str] = None
    recommendation: Optional[str] = None
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    is_verified: bool = False

class SaveFindingsRequest(BaseModel):
    findings: List[FindingRequest]

# 8. Create an analysis history record
@app.post("/api/analysis")
def create_analysis(request: AnalysisRequest):

    get_project_path(request.project_id)

    analysis_id = str(uuid.uuid4())

    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT INTO analysis_runs (
                id,
                project_id,
                user_id,
                file_path,
                analysis_status,
                code_snapshot,
                intent,
                total_findings
            )
            VALUES (?, ?, NULL, ?, 'completed', ?, ?, 0)
            """,
            (
                analysis_id,
                request.project_id,
                request.file_path,
                request.code_snapshot,
                request.intent
            )
        )

        connection.commit()

        return {
            "message": "Analysis history created",
            "analysis_id": analysis_id
        }

    finally:
        connection.close()

# 9. Save predicted findings for an analysis
@app.post("/api/analysis/{analysis_id}/findings")
def save_findings(
    analysis_id: str,
    request: SaveFindingsRequest
):

    connection = get_connection()

    try:
        analysis = connection.execute(
            "SELECT id FROM analysis_runs WHERE id = ?",
            (analysis_id,)
        ).fetchone()

        if not analysis:
            raise HTTPException(
                status_code=404,
                detail="Analysis not found"
            )

        for finding in request.findings:

            if finding.line_number is not None and finding.line_number < 1:
                raise HTTPException(
                    status_code=400,
                    detail="Line number must be at least 1"
                )

            connection.execute(
                """
                INSERT INTO findings (
                    id,
                    analysis_id,
                    category,
                    severity,
                    title,
                    description,
                    file_path,
                    line_number,
                    evidence,
                    recommendation,
                    confidence,
                    is_verified
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    analysis_id,
                    finding.category,
                    finding.severity,
                    finding.title,
                    finding.description,
                    finding.file_path,
                    finding.line_number,
                    finding.evidence,
                    finding.recommendation,
                    finding.confidence,
                    int(finding.is_verified)
                )
            )

        connection.execute(
            """
            UPDATE analysis_runs
            SET total_findings = ?
            WHERE id = ?
            """,
            (len(request.findings), analysis_id)
        )

        connection.commit()

        return {
            "message": "Findings saved successfully",
            "total_findings": len(request.findings)
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

# 10. Retrieve analysis history for a project
@app.get("/api/projects/{project_id}/analysis")
def get_analysis_history(project_id: str):

    get_project_path(project_id)

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT *
            FROM analysis_runs
            WHERE project_id = ?
            ORDER BY created_at DESC
            """,
            (project_id,)
        ).fetchall()

        return {
            "project_id": project_id,
            "total_analyses": len(rows),
            "analyses": [dict(row) for row in rows]
        }

    finally:
        connection.close()

# 11. Retrieve findings for one analysis
@app.get("/api/analysis/{analysis_id}/findings")
def get_analysis_findings(analysis_id: str):

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT *
            FROM findings
            WHERE analysis_id = ?
            ORDER BY
                CASE severity
                    WHEN 'critical' THEN 1
                    WHEN 'high' THEN 2
                    WHEN 'medium' THEN 3
                    WHEN 'low' THEN 4
                    ELSE 5
                END
            """,
            (analysis_id,)
        ).fetchall()

        return {
            "analysis_id": analysis_id,
            "total_findings": len(rows),
            "findings": [dict(row) for row in rows]
        }

    finally:
        connection.close()