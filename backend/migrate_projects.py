
from pathlib import Path
import sqlite3
import uuid

from database import get_connection

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploaded_projects"


def detect_language(file_path):
    extensions = {
        ".py": "Python",
        ".js": "JavaScript",
        ".jsx": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".java": "Java",
        ".c": "C",
        ".cpp": "C++",
        ".html": "HTML",
        ".css": "CSS",
        ".sql": "SQL",
        ".ipynb": "Jupyter Notebook",
    }

    return extensions.get(file_path.suffix.lower(), "Other")


def migrate_projects():
    if not UPLOAD_FOLDER.exists():
        print("No uploaded_projects folder found.")
        return

    connection = get_connection()

    migrated = 0
    skipped = 0

    try:
        for folder in UPLOAD_FOLDER.iterdir():

            if not folder.is_dir():
                continue

            project_id = folder.name

            existing = connection.execute(
                "SELECT id FROM projects WHERE id = ?",
                (project_id,)
            ).fetchone()

            if existing:
                skipped += 1
                continue

            project_name = folder.name

            connection.execute(
                """
                INSERT INTO projects (
                    id, owner_id, project_name, project_path
                )
                VALUES (?, NULL, ?, ?)
                """,
                (project_id, project_name, str(folder.resolve()))
            )

            for item in folder.rglob("*"):

                if not item.is_file():
                    continue

                relative_path = item.relative_to(folder).as_posix()

                connection.execute(
                    """
                    INSERT OR IGNORE INTO project_files (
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
                        item.stat().st_size
                    )
                )

            migrated += 1

        connection.commit()

        print("Migration completed!")
        print("Projects registered:", migrated)
        print("Projects already registered:", skipped)

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


if __name__ == "__main__":
    migrate_projects()
