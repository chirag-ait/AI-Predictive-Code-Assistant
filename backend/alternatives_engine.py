"""Rule-based alternative generator. It never executes or modifies project code."""
from pathlib import Path
from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from database import get_connection

router = APIRouter(prefix="/api", tags=["Alternative Solutions"])

class AlternativeRequest(BaseModel):
    title: str
    category: str = "General"
    description: str = ""
    file_path: str
    line_number: int = 0
    intent: str = ""

def project_root_for(project_id: str) -> Path:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT project_path FROM projects WHERE id = ?", (project_id,))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Project not found.")
    path = row["project_path"] if hasattr(row, "keys") else row[0]
    root = Path(path).resolve()
    uploads = (Path(__file__).resolve().parent / "uploaded_projects").resolve()
    try:
        root.relative_to(uploads)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project location.")
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Project files were not found.")
    return root

def alt(i: str, title: str, approach: str, code: str, benefits: list[str], tradeoffs: list[str], reduction: str) -> dict[str, Any]:
    return {"id": i, "title": title, "approach": approach, "code": code, "benefits": benefits, "tradeoffs": tradeoffs, "risk_reduction": reduction}

def build_alternatives(req: AlternativeRequest) -> list[dict[str, Any]]:
    text = f"{req.title} {req.category} {req.description}".lower()
    if any(k in text for k in ("sql", "query", "database", "unbounded", "pagination", "select *")):
        return [
            alt("pagination", "Add database pagination", "Retrieve a bounded page rather than loading the entire table.", '''def get_users(limit=100, offset=0):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    return db.query("SELECT id, name, email FROM users LIMIT ? OFFSET ?", (limit, offset))''', ["Bounds memory use and response size."], ["Callers must handle multiple pages.", "The DB wrapper must support parameter binding."], "High when the issue is an unbounded result set."),
            alt("db-filter", "Filter and select required columns", "Push filtering into the database and avoid retrieving unused fields.", '''def get_active_users():
    return db.query("SELECT id, name, email FROM users WHERE active = ?", (True,))''', ["Transfers fewer rows and columns."], ["Filtering must match business rules.", "Indexes may be needed."], "Medium to high when excess data is the main cause."),
            alt("batch", "Process records in batches", "For full-table jobs, fetch and process small batches.", '''def process_all_users(batch_size=500):
    offset = 0
    while True:
        batch = db.query("SELECT id, name FROM users LIMIT ? OFFSET ?", (batch_size, offset))
        if not batch:
            break
        process_users(batch)
        offset += len(batch)''', ["Avoids holding all records in memory."], ["Requires more database calls.", "Long jobs need retry/progress handling."], "High for batch workloads currently loading all rows."),
        ]
    if any(k in text for k in ("eval", "exec", "injection", "shell=true", "command")):
        return [
            alt("explicit-map", "Replace dynamic execution with explicit logic", "Use an allowlisted operation map instead of evaluating user-provided code.", '''OPERATIONS = {"add": lambda a, b: a + b, "subtract": lambda a, b: a - b}
def run_operation(name, a, b):
    operation = OPERATIONS.get(name)
    if operation is None:
        raise ValueError("Unsupported operation")
    return operation(a, b)''', ["Removes arbitrary code execution."], ["Supported operations must be maintained."], "High when untrusted input reached dynamic execution."),
            alt("allowlist", "Validate input with an allowlist", "Reject values that are not explicitly supported.", '''ALLOWED = {"read", "list", "status"}
def validate_action(value):
    if value not in ALLOWED:
        raise ValueError("Unsupported action")
    return value''', ["Rejects unexpected input early."], ["The allowlist must match valid application behavior."], "Medium to high when uncontrolled input is the cause."),
        ]
    if any(k in text for k in ("request", "http", "timeout", "network")):
        return [
            alt("timeout", "Set explicit network timeouts", "Prevent a request from waiting indefinitely.", '''import requests
response = requests.get(url, timeout=(3.05, 10))
response.raise_for_status()''', ["Bounds connection and read waiting time."], ["Tune values for the service; handle timeout exceptions."], "High for network calls currently missing timeouts."),
            alt("retry", "Add bounded retry handling", "Retry transient failures a limited number of times with backoff.", '''import time
import requests
def get_with_retry(url, attempts=3):
    for attempt in range(attempts):
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            return response
        except requests.RequestException:
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt)''', ["Improves resilience to temporary failures."], ["Retries add latency; avoid blindly retrying non-idempotent calls."], "Medium for intermittent network failures."),
        ]
    if "mutable default" in text or "default argument" in text:
        return [alt("none-default", "Use None as the default", "Create a fresh mutable object inside each function call.", '''def add_item(item, items=None):
    if items is None:
        items = []
    items.append(item)
    return items''', ["Prevents state leaking between calls."], ["Initialize the value before using it."], "High for shared mutable default-argument state.")]
    if any(k in text for k in ("loop", "performance", "scalability", "repeated")):
        return [
            alt("set-membership", "Use a set for repeated membership checks", "Build a set once when repeatedly checking membership in a large collection.", '''allowed_ids = set(allowed_id_list)
for item in items:
    if item.id in allowed_ids:
        process(item)''', ["Average membership checks are faster."], ["Uses extra memory; values must be hashable."], "Medium to high when repeated linear membership checks dominate."),
            alt("db-aggregate", "Move filtering or aggregation to the database", "Reduce application-side processing by returning only grouped results.", '''rows = db.query("SELECT status, COUNT(*) AS total FROM orders GROUP BY status")''', ["Reduces data transferred to Python."], ["Benchmark query plans and indexes."], "Medium; validate with workload benchmarks."),
        ]
    return [
        alt("validate", "Add input validation and explicit error handling", "Validate assumptions at the boundary and handle expected failures.", '''def process_value(value):
    if value is None:
        raise ValueError("value is required")
    try:
        return perform_operation(value)
    except ExpectedError as exc:
        raise ProcessingError("Could not process value") from exc''', ["Detects invalid states earlier.", "Improves error visibility."], ["Adapt validation and exception types to your application."], "Depends on the exact cause; inspect source context before applying."),
        alt("regression-test", "Add a regression test", "Capture the risky condition in a test before changing the implementation.", '''def test_process_value_rejects_missing_value():
    with pytest.raises(ValueError):
        process_value(None)''', ["Protects against regressions.", "Documents expected behavior."], ["A test alone does not fix the underlying code."], "Improves detection; pair it with an implementation fix."),
    ]

@router.post("/projects/{project_id}/alternatives")
def generate_project_alternatives(project_id: str, request: AlternativeRequest):
    root = project_root_for(project_id)
    relative = Path(request.file_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise HTTPException(status_code=400, detail="Invalid source file path.")
    source = (root / relative).resolve()
    try:
        source.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid source file path.")
    if not source.is_file():
        raise HTTPException(status_code=404, detail="Finding source file was not found.")
    try:
        source.read_text(encoding="utf-8")  # Read only; never execute or modify.
    except (OSError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Could not read the finding source file.")
    return {"project_id": project_id, "file_path": request.file_path, "finding": request.title, "engine": "rule-based-alternatives-v1", "alternatives": build_alternatives(request), "note": "Review and test suggestions before applying. Project files are not modified."}
