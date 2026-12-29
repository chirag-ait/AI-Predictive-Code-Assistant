"""
API routes for running the Predictive Code Assistant engine.
Analyzes saved project files without executing them.
"""

from pathlib import Path
import re
import sqlite3
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from database import get_connection
from engine import analyze_code
from ml_risk_model import get_risk_model

router = APIRouter(prefix="/api", tags=["Predictive Analysis"])

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = (BASE_DIR / "uploaded_projects").resolve()
MAX_FILE_BYTES = 1024 * 1024
SUPPORTED_ANALYSIS_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json",
    ".sql", ".java", ".c", ".h", ".cpp", ".cs", ".go", ".rs", ".php",
    ".yaml", ".yml", ".toml", ".ini", ".md",
}
SOURCE_ANALYSIS_EXTENSIONS = SUPPORTED_ANALYSIS_EXTENSIONS - {".md"}
IGNORED_PROJECT_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", "dist",
    "build", ".next", ".idea", ".vscode", "coverage", ".pytest_cache",
}

DATASET_DB = BASE_DIR / "database" / "code_datasets.db"
DATASET_STOPWORDS = {
    "about", "after", "before", "could", "should", "would", "there",
    "their", "these", "those", "which", "while", "where", "when",
    "from", "with", "into", "this", "that", "then", "than", "have",
    "been", "being", "will", "your", "user", "users", "code", "file",
    "function", "method", "value", "line", "risk", "issue", "error",
}


def find_related_dataset_examples(finding: dict, limit: int = 3) -> list[dict]:
    """Return keyword-related dataset records as unverified context, not labels."""
    if not DATASET_DB.is_file():
        return []

    searchable = " ".join(
        str(finding.get(key) or "")
        for key in ("title", "category", "description", "evidence")
    ).lower()
    terms = [
        token for token in dict.fromkeys(re.findall(r"[a-z][a-z0-9_]{3,}", searchable))
        if token not in DATASET_STOPWORDS
    ][:5]
    if not terms:
        return []

    conditions = []
    params = []
    fields = ("issue_type", "description", "code", "patch", "label")
    for term in terms:
        for field in fields:
            conditions.append(f"LOWER(COALESCE({field}, '')) LIKE ?")
            params.append(f"%{term}%")

    try:
        connection = sqlite3.connect(DATASET_DB, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute(
                f"""
                SELECT dataset_name, language, record_type, label, issue_type,
                       severity, description, source_path, source_id
                FROM code_examples
                WHERE {" OR ".join(conditions)}
                ORDER BY id DESC
                LIMIT ?
                """,
                [*params, limit],
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()
    except sqlite3.Error:
        # Dataset lookup must never make core static analysis unavailable.
        return []



class RunProjectAnalysisRequest(BaseModel):
    intent: str | None = None


@router.post("/projects/{project_id}/run-analysis")
def run_project_analysis(project_id: str, request: RunProjectAnalysisRequest):
    connection = get_connection()

    try:
        project = connection.execute(
            "SELECT id, project_path FROM projects WHERE id = ?",
            (project_id,)
        ).fetchone()

        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        project_path = Path(project["project_path"]).resolve()

        # Ensure the saved path remains inside the backend upload directory.
        if not project_path.is_relative_to(UPLOAD_FOLDER) or not project_path.is_dir():
            raise HTTPException(status_code=400, detail="Invalid project folder")

        analysis_id = str(uuid.uuid4())
        all_findings = []
        analyzed_files = 0
        context_files = 0
        skipped_files = 0
        project_text: dict[str, str] = {}

        # Read supported text files across the whole project (including src/,
        # frontend and configuration files). Files are never imported/executed.
        for file_path in project_path.rglob("*"):
            if not file_path.is_file():
                continue
            if (
                file_path.suffix.lower() not in SUPPORTED_ANALYSIS_EXTENSIONS
                and file_path.name.lower() not in {".env", ".env.example"}
            ):
                continue
            if any(part in IGNORED_PROJECT_DIRS for part in file_path.parts):
                continue
            try:
                resolved = file_path.resolve()
                if not resolved.is_relative_to(project_path):
                    skipped_files += 1
                    continue
                if resolved.stat().st_size > MAX_FILE_BYTES:
                    skipped_files += 1
                    continue
                source = resolved.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                skipped_files += 1
                continue

            relative_path = resolved.relative_to(project_path).as_posix()
            project_text[relative_path] = source
            context_files += 1

        # Build a simple cross-file identifier map. This is contextual evidence,
        # not a complete semantic dependency graph.
        symbol_files: dict[str, list[str]] = {}
        file_symbols: dict[str, list[str]] = {}
        for relative_path, source in project_text.items():
            if Path(relative_path).suffix.lower() not in SOURCE_ANALYSIS_EXTENSIONS:
                continue
            identifiers = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b", source))
            file_symbols[relative_path] = sorted(identifiers)
            for symbol in identifiers:
                symbol_files.setdefault(symbol, []).append(relative_path)
        project_context = {
            "symbol_files": symbol_files,
            "file_symbols": file_symbols,
            "project_file_count": context_files,
        }

        ml_model, ml_status = get_risk_model()

        # Analyse every supported source/config file. Python receives AST checks;
        # supported non-Python files receive safe text-pattern checks and provide
        # cross-file context to findings in other files.
        for relative_path, source in project_text.items():
            if (
                Path(relative_path).suffix.lower() not in SOURCE_ANALYSIS_EXTENSIONS
                and Path(relative_path).name.lower() not in {".env", ".env.example"}
            ):
                continue
            report = analyze_code(
                source,
                relative_path,
                request.intent,
                project_context=project_context,
                ml_model=ml_model,
            )
            analyzed_files += 1

            for finding in report["findings"]:
                references = find_related_dataset_examples(finding)
                finding["related_dataset_examples"] = references
                finding["dataset_match_count"] = len(references)
                all_findings.append(finding)

        unique_findings = {}
        for finding in all_findings:
            key = (
                finding.get("file_path"),
                finding.get("category"),
                finding.get("title"),
                finding.get("line_number"),
            )
            unique_findings.setdefault(key, finding)
        all_findings = list(unique_findings.values())

        connection.execute(
            """
            INSERT INTO analysis_runs (
                id, project_id, user_id, file_path, analysis_status,
                code_snapshot, intent, total_findings
            )
            VALUES (?, ?, NULL, NULL, 'completed', ?, ?, ?)
            """,
            (
                analysis_id,
                project_id,
                f"Hybrid analysis of {analyzed_files} supported project file(s) in 8-line text batches",
                request.intent,
                len(all_findings),
            )
        )

        for finding in all_findings:
            connection.execute(
                """
                INSERT INTO findings (
                    id, analysis_id, category, severity, title, description,
                    file_path, line_number, evidence, recommendation,
                    confidence, is_verified
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    analysis_id,
                    finding["category"],
                    finding["severity"],
                    finding["title"],
                    finding["description"],
                    finding["file_path"],
                    finding["line_number"],
                    finding["evidence"],
                    finding["recommendation"],
                    finding["confidence"],
                    0,
                )
            )

        connection.commit()

        return {
            "message": "Project analysis completed",
            "analysis_id": analysis_id,
            "project_id": project_id,
            "analyzed_files": analyzed_files,
            "context_files": context_files,
            "skipped_files": skipped_files,
            "analysis_batch_size": 8,
            "analysis_batches": sum(
                (len(source.splitlines()) + 7) // 8
                for path, source in project_text.items()
                if (
                    Path(path).suffix.lower() in SOURCE_ANALYSIS_EXTENSIONS
                    or Path(path).name.lower() in {".env", ".env.example"}
                )
            ),
            "total_findings": len(all_findings),
            "findings": all_findings,
            "ml_model": ml_status,
            "engine": "hybrid-static-ml-project-aware-v4",
        }

    except HTTPException:
        connection.rollback()
        raise
    except Exception as error:
        connection.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Analysis failed: {str(error)}"
        )
    finally:
        connection.close()
