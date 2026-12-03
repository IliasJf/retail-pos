"""Restore database snapshots into an isolated copy before accepting them."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import uuid


def _check_database(connection):
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("The backup failed SQLite integrity checks.")
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("The backup has inconsistent database references.")
    tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if not {"products", "users", "sales", "sale_items", "settings"}.issubset(tables):
        raise ValueError("Select a Retail POS database backup.")
    counts = {}
    for table in sorted(tables):
        quoted = '"' + table.replace('"', '""') + '"'
        counts[table] = connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
    schema = connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
    ).fetchall()
    return schema, counts


@contextmanager
def restored_copy(source_path, temporary_directory):
    source_path = Path(source_path).resolve()
    if not source_path.is_file():
        raise ValueError("The selected backup file was not found.")
    temporary = Path(temporary_directory) / f".restore_check_{uuid.uuid4().hex}.db"
    source = restored = None
    try:
        source = sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)
        source.execute("BEGIN")
        original = _check_database(source)
        restored = sqlite3.connect(temporary)
        source.backup(restored)
        if _check_database(restored) != original:
            raise ValueError("The restored database does not match the backup.")
        restored.close()
        restored = None
        source.close()
        source = None
        yield temporary
    finally:
        if restored is not None:
            restored.close()
        if source is not None:
            source.close()
        temporary.unlink(missing_ok=True)
        Path(str(temporary) + "-wal").unlink(missing_ok=True)
        Path(str(temporary) + "-shm").unlink(missing_ok=True)


def verify_backup(source_path):
    with restored_copy(source_path, Path(source_path).parent):
        pass
