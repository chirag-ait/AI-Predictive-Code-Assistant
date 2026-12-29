"""
Project intelligence: persistent Python code index, project memory and impact analysis.
Uploaded source is parsed with AST only; it is never imported or executed.
"""

import ast
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from database import get_connection


router = APIRouter(prefix="/api/projects", tags=["Project Intelligence"])

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = (BASE_DIR / "uploaded_projects").resolve()
MAX_FILE_BYTES = 1024 * 1024


def _project_root(project_id: str) -> Path:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT project_path FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Project not found.")

    root = Path(row["project_path"]).resolve()

    if not root.is_relative_to(UPLOAD_FOLDER) or not root.is_dir():
        raise HTTPException(status_code=400, detail="Invalid project folder.")

    return root


def _ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS project_code_entities (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        name TEXT NOT NULL,
        qualified_name TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        file_path TEXT NOT NULL,
        line_start INTEGER NOT NULL,
        line_end INTEGER NOT NULL,
        docstring TEXT,
        FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
    );

    CREATE INDEX IF NOT EXISTS idx_code_entities_project
        ON project_code_entities(project_id);

    CREATE INDEX IF NOT EXISTS idx_code_entities_name
        ON project_code_entities(project_id, name);

    CREATE TABLE IF NOT EXISTS project_code_edges (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id TEXT NOT NULL,
        source_entity_id TEXT NOT NULL,
        target_entity_id TEXT NOT NULL,
        relation TEXT NOT NULL,
        FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
        FOREIGN KEY(source_entity_id) REFERENCES project_code_entities(id) ON DELETE CASCADE,
        FOREIGN KEY(target_entity_id) REFERENCES project_code_entities(id) ON DELETE CASCADE
    );

    CREATE INDEX IF NOT EXISTS idx_code_edges_project
        ON project_code_edges(project_id);
    """)


class MemoryEntry(BaseModel):
    memory_type: str = Field(
        default="developer_decision",
        min_length=1,
        max_length=80,
    )
    memory_key: str | None = Field(default=None, max_length=200)
    memory_content: str = Field(min_length=1, max_length=10000)


class ImpactRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=300)
    file_path: str | None = None


def _parse_python_file(source: str, relative_path: str):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], []

    module = (
        Path(relative_path)
        .with_suffix("")
        .as_posix()
        .replace("/", ".")
    )

    entities = []
    calls = []

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.scope = []
            self.current_entity = None

        def visit_ClassDef(self, node):
            qname = ".".join([module, *self.scope, node.name])

            entities.append({
                "name": node.name,
                "qualified_name": qname,
                "entity_type": "class",
                "file_path": relative_path,
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
                "docstring": ast.get_docstring(node) or "",
            })

            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def visit_FunctionDef(self, node):
            self._function(node)

        def visit_AsyncFunctionDef(self, node):
            self._function(node)

        def _function(self, node):
            qname = ".".join([module, *self.scope, node.name])

            entities.append({
                "name": node.name,
                "qualified_name": qname,
                "entity_type": "function",
                "file_path": relative_path,
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
                "docstring": ast.get_docstring(node) or "",
            })

            previous = self.current_entity
            self.current_entity = qname

            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

            self.current_entity = previous

        def visit_Import(self, node):
            for alias in node.names:
                entities.append({
                    "name": alias.asname or alias.name.split(".")[0],
                    "qualified_name": f"{module}:import:{alias.name}",
                    "entity_type": "import",
                    "file_path": relative_path,
                    "line_start": node.lineno,
                    "line_end": node.lineno,
                    "docstring": alias.name,
                })

        def visit_ImportFrom(self, node):
            mod = node.module or ""

            for alias in node.names:
                entities.append({
                    "name": alias.asname or alias.name,
                    "qualified_name": f"{module}:import:{mod}.{alias.name}",
                    "entity_type": "import",
                    "file_path": relative_path,
                    "line_start": node.lineno,
                    "line_end": node.lineno,
                    "docstring": f"{mod}.{alias.name}",
                })

        def visit_Call(self, node):
            if self.current_entity:
                name = None

                if isinstance(node.func, ast.Name):
                    name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    name = node.func.attr

                if name:
                    calls.append((
                        self.current_entity,
                        name,
                        getattr(node, "lineno", 1),
                    ))

            self.generic_visit(node)

    Visitor().visit(tree)

    return entities, calls


@router.post("/{project_id}/index")
def build_project_index(project_id: str):
    root = _project_root(project_id)

    parsed_entities = []
    raw_calls = []
    scanned = 0
    skipped = 0

    for path in root.rglob("*.py"):
        if not path.is_file():
            continue

        try:
            resolved = path.resolve()

            if (
                not resolved.is_relative_to(root)
                or resolved.stat().st_size > MAX_FILE_BYTES
            ):
                skipped += 1
                continue

            source = resolved.read_text(encoding="utf-8")

        except (OSError, UnicodeDecodeError):
            skipped += 1
            continue

        relative = resolved.relative_to(root).as_posix()

        entities, calls = _parse_python_file(source, relative)

        parsed_entities.extend(entities)
        raw_calls.extend(calls)
        scanned += 1

    conn = get_connection()

    try:
        _ensure_tables(conn)

        conn.execute(
            "DELETE FROM project_code_edges WHERE project_id = ?",
            (project_id,),
        )
        conn.execute(
            "DELETE FROM project_code_entities WHERE project_id = ?",
            (project_id,),
        )

        name_to_ids = {}
        qualified_to_id = {}

        for item in parsed_entities:
            entity_id = str(uuid.uuid4())

            conn.execute("""
                INSERT INTO project_code_entities
                (
                    id, project_id, name, qualified_name, entity_type,
                    file_path, line_start, line_end, docstring
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                entity_id,
                project_id,
                item["name"],
                item["qualified_name"],
                item["entity_type"],
                item["file_path"],
                item["line_start"],
                item["line_end"],
                item["docstring"][:2000],
            ))

            name_to_ids.setdefault(item["name"], []).append(entity_id)
            qualified_to_id[item["qualified_name"]] = entity_id

        edge_count = 0

        for source_qname, target_name, _line in raw_calls:
            source_id = qualified_to_id.get(source_qname)
            candidates = name_to_ids.get(target_name, [])

            if source_id and candidates:
                target_id = candidates[0]

                if target_id != source_id:
                    conn.execute("""
                        INSERT INTO project_code_edges
                        (
                            project_id, source_entity_id,
                            target_entity_id, relation
                        )
                        VALUES (?, ?, ?, 'calls')
                    """, (project_id, source_id, target_id))

                    edge_count += 1

        functions = sum(
            1 for item in parsed_entities
            if item["entity_type"] == "function"
        )
        classes = sum(
            1 for item in parsed_entities
            if item["entity_type"] == "class"
        )
        imports = sum(
            1 for item in parsed_entities
            if item["entity_type"] == "import"
        )

        summary = (
            f"Python code index refreshed: {scanned} files scanned, "
            f"{functions} functions, {classes} classes, "
            f"{imports} imports, "
            f"{edge_count} statically detected call relationships."
        )

        conn.execute("""
            INSERT INTO project_memory
            (project_id, memory_type, memory_key, memory_content)
            VALUES (?, 'code_index_summary', 'latest_index', ?)
        """, (project_id, summary))

        conn.commit()

        return {
            "project_id": project_id,
            "files_scanned": scanned,
            "files_skipped": skipped,
            "functions": functions,
            "classes": classes,
            "imports": imports,
            "relationships": edge_count,
            "summary": summary,
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


@router.get("/{project_id}/index")
def get_project_index(project_id: str):
    _project_root(project_id)

    conn = get_connection()

    try:
        _ensure_tables(conn)

        rows = conn.execute("""
            SELECT
                id, name, qualified_name, entity_type, file_path,
                line_start, line_end, docstring
            FROM project_code_entities
            WHERE project_id = ?
            ORDER BY file_path, line_start
        """, (project_id,)).fetchall()

        counts = {
            kind: sum(
                1 for row in rows
                if row["entity_type"] == kind
            )
            for kind in ("function", "class", "import")
        }

        relationship_row = conn.execute("""
            SELECT COUNT(*) AS total
            FROM project_code_edges
            WHERE project_id = ?
        """, (project_id,)).fetchone()

        relationships = (
            relationship_row["total"] if relationship_row else 0
        )

        return {
            "project_id": project_id,
            "total_entities": len(rows),
            "counts": counts,
            "relationships": relationships,
            "entities": [dict(row) for row in rows],
        }

    finally:
        conn.close()


@router.post("/{project_id}/memory-entry")
def add_memory_entry(project_id: str, request: MemoryEntry):
    _project_root(project_id)

    conn = get_connection()

    try:
        cur = conn.execute("""
            INSERT INTO project_memory
            (project_id, memory_type, memory_key, memory_content)
            VALUES (?, ?, ?, ?)
        """, (
            project_id,
            request.memory_type,
            request.memory_key,
            request.memory_content,
        ))

        conn.commit()

        return {
            "message": "Project memory saved.",
            "memory_id": cur.lastrowid,
        }

    finally:
        conn.close()


@router.post("/{project_id}/impact")
def analyze_code_impact(project_id: str, request: ImpactRequest):
    _project_root(project_id)

    conn = get_connection()

    try:
        _ensure_tables(conn)

        params = [
            project_id,
            request.symbol,
            request.symbol,
        ]

        sql = """
            SELECT
                id, name, qualified_name, entity_type,
                file_path, line_start, line_end
            FROM project_code_entities
            WHERE project_id = ?
              AND (name = ? OR qualified_name = ?)
        """

        if request.file_path:
            sql += " AND file_path = ?"
            params.append(request.file_path)

        selected_rows = conn.execute(sql, params).fetchall()

        if not selected_rows:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Symbol not found. Rebuild the index and check "
                    "the exact function or class name."
                ),
            )

        selected_ids = [row["id"] for row in selected_rows]
        placeholders = ",".join("?" for _ in selected_ids)

        dependents = conn.execute(f"""
            SELECT DISTINCT
                e.name, e.qualified_name, e.entity_type,
                e.file_path, e.line_start, e.line_end,
                edge.relation
            FROM project_code_edges edge
            JOIN project_code_entities e
                ON e.id = edge.source_entity_id
            WHERE edge.project_id = ?
              AND edge.target_entity_id IN ({placeholders})
            ORDER BY e.file_path, e.line_start
        """, [project_id, *selected_ids]).fetchall()

        selected = [dict(row) for row in selected_rows]
        affected = [dict(row) for row in dependents]

        files = sorted(
            set(item["file_path"] for item in selected + affected)
        )

        return {
            "project_id": project_id,
            "target": selected,
            "affected_entities": affected,
            "affected_files": files,
            "direct_dependents": len(affected),
            "note": (
                "Static Python AST call relationships only. Dynamic calls, "
                "reflection, framework wiring and runtime dependencies "
                "may not be detected."
            ),
        }

    finally:
        conn.close()