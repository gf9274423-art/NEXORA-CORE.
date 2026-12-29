import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
import main
import nexora_operations


def test_system_version_exposes_release_and_database_status(tmp_path, monkeypatch):
    db_path = tmp_path / "nexora.sqlite3"
    db_path.write_bytes(b"")
    monkeypatch.setattr(nexora_operations, "DB_PATH", db_path)
    response = TestClient(main.app).get("/system/version")
    assert response.status_code == 200
    assert response.json()["name"] == "NEXORA CORE"
    assert response.json()["version"] == main.app.version
    assert response.json()["database"] == "available"


def test_database_backup_requires_admin_secret(tmp_path, monkeypatch):
    db_path = tmp_path / "source.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('safe')")
    monkeypatch.setattr(nexora_operations, "DB_PATH", db_path)
    monkeypatch.setattr(nexora_operations, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("NEXORA_ADMIN_TOKEN", "test-admin-secret")

    client = TestClient(main.app)
    denied = client.post("/system/backup")
    assert denied.status_code == 403

    created = client.post("/system/backup", headers={"X-Nexora-Admin-Token": "test-admin-secret"})
    assert created.status_code == 200
    payload = created.json()
    assert payload["ok"] is True
    assert payload["integrity"] == "ok"
    backup_path = nexora_operations.BACKUP_DIR / payload["backup"]
    assert backup_path.is_file()
    with sqlite3.connect(backup_path) as db:
        assert db.execute("SELECT value FROM sample").fetchone()[0] == "safe"


def test_database_backup_rejects_wrong_admin_secret(tmp_path, monkeypatch):
    db_path = tmp_path / "source.sqlite3"
    with sqlite3.connect(db_path):
        pass
    monkeypatch.setattr(nexora_operations, "DB_PATH", db_path)
    monkeypatch.setattr(nexora_operations, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("NEXORA_ADMIN_TOKEN", "correct-secret")
    response = TestClient(main.app).post(
        "/system/backup", headers={"X-Nexora-Admin-Token": "wrong-secret"}
    )
    assert response.status_code == 403
    assert not nexora_operations.BACKUP_DIR.exists()


def test_startup_backup_runs_only_when_backup_path_is_configured(tmp_path, monkeypatch):
    db_path = tmp_path / "source.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('startup')")
    backup_dir = tmp_path / "persistent-backups"
    monkeypatch.setattr(nexora_operations, "DB_PATH", db_path)
    monkeypatch.setattr(nexora_operations, "BACKUP_DIR", backup_dir)
    monkeypatch.delenv("NEXORA_BACKUP_DIR", raising=False)
    assert nexora_operations.create_startup_backup() is None
    assert not backup_dir.exists()

    monkeypatch.setenv("NEXORA_BACKUP_DIR", str(backup_dir))
    result = nexora_operations.create_startup_backup()
    assert result["integrity"] == "ok"
    assert (backup_dir / result["backup"]).is_file()
