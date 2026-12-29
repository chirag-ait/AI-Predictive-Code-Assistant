
import sqlite3
from pathlib import Path

# Database location:
# backend/database/app.db
BASE_DIR = Path(__file__).resolve().parent
DATABASE_DIR = BASE_DIR / "database"
DATABASE_PATH = DATABASE_DIR / "app.db"


def get_connection():
    """Create and return a database connection."""
    DATABASE_DIR.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")

    return connection


def initialize_database():
    """Create all application tables if they do not exist."""

    connection = get_connection()

    try:
        connection.executescript("""

        -- 1. USER ACCOUNTS
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT,
            role TEXT NOT NULL DEFAULT 'developer',
            account_status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        -- 2. LOGIN SESSIONS
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        );

        -- 3. USER PROJECTS
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            owner_id TEXT,
            project_name TEXT NOT NULL,
            project_path TEXT,
            description TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (owner_id) REFERENCES users(id)
                ON DELETE SET NULL
        );

        -- 4. PROJECT FILE METADATA
        CREATE TABLE IF NOT EXISTS project_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            file_name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            language TEXT,
            file_size INTEGER DEFAULT 0,
            last_modified TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (project_id) REFERENCES projects(id)
                ON DELETE CASCADE,
            UNIQUE(project_id, file_path)
        );

        -- 5. PROJECT MEMORY
        CREATE TABLE IF NOT EXISTS project_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            memory_type TEXT NOT NULL,
            memory_key TEXT,
            memory_content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (project_id) REFERENCES projects(id)
                ON DELETE CASCADE
        );

        -- 6. ANALYSIS HISTORY
        CREATE TABLE IF NOT EXISTS analysis_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT,
            user_id TEXT,
            file_path TEXT,
            analysis_status TEXT NOT NULL DEFAULT 'completed',
            code_snapshot TEXT,
            intent TEXT,
            total_findings INTEGER DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (project_id) REFERENCES projects(id)
                ON DELETE SET NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE SET NULL
        );

        -- 7. PREDICTED RISKS AND FINDINGS
        CREATE TABLE IF NOT EXISTS findings (
            id TEXT PRIMARY KEY,
            analysis_id TEXT NOT NULL,
            category TEXT NOT NULL,
            severity TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            file_path TEXT,
            line_number INTEGER,
            evidence TEXT,
            recommendation TEXT,
            confidence REAL,
            is_verified INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (analysis_id) REFERENCES analysis_runs(id)
                ON DELETE CASCADE
        );

        -- 8. USER SETTINGS
        CREATE TABLE IF NOT EXISTS user_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL UNIQUE,
            settings_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        );

        -- INDEXES FOR FASTER SEARCH
        CREATE INDEX IF NOT EXISTS idx_projects_owner
        ON projects(owner_id);

        CREATE INDEX IF NOT EXISTS idx_files_project
        ON project_files(project_id);

        CREATE INDEX IF NOT EXISTS idx_memory_project
        ON project_memory(project_id);

        CREATE INDEX IF NOT EXISTS idx_analysis_project
        ON analysis_runs(project_id);

        CREATE INDEX IF NOT EXISTS idx_analysis_user
        ON analysis_runs(user_id);

        CREATE INDEX IF NOT EXISTS idx_findings_analysis
        ON findings(analysis_id);

        CREATE INDEX IF NOT EXISTS idx_sessions_user
        ON sessions(user_id);

        """)

        # Backward-compatible migration for existing app.db files.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in columns:
            connection.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'developer'")
        connection.commit()
        print("Application database initialized successfully.")

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


if __name__ == "__main__":
    initialize_database()
