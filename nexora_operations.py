import hmac
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException

router = APIRouter(tags=["system"])
APP_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("NEXORA_DB_PATH", str(APP_DIR / "nexora.db")))
BACKUP_DIR = Path(os.getenv("NEXORA_BACKUP_DIR", str(APP_DIR / "backups")))
APP_VERSION = os.getenv("NEXORA_VERSION", "1.4.0")
BACKUP_RETENTION = max(1, min(30, int(os.getenv("NEXORA_BACKUP_RETENTION", "7"))))


@router.get("/system/version")
def system_version():
    db_size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    return {
        "name": "NEXORA CORE",
        "version": APP_VERSION,
        "revision": os.getenv("GITHUB_SHA", "local")[:12],
        "database": "available" if DB_PATH.exists() else "not_created",
        "database_size_bytes": db_size,
        "backup_configured": bool(os.getenv("NEXORA_BACKUP_DIR")),
        "backup_retention": BACKUP_RETENTION,
    }


def write_database_backup():
    if not DB_PATH.is_file():
        raise RuntimeError("Banco de dados ainda não foi criado.")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = BACKUP_DIR / f"nexora-{stamp}.sqlite3"
    temporary = destination.with_suffix(".sqlite3.tmp")
    try:
        with sqlite3.connect(DB_PATH, timeout=30) as source:
            with sqlite3.connect(temporary) as target:
                source.backup(target)
                check = target.execute("PRAGMA quick_check").fetchone()[0]
                if check != "ok":
                    raise RuntimeError("A verificação de integridade do backup falhou.")
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    backups = sorted(BACKUP_DIR.glob("nexora-*.sqlite3"), key=lambda item: item.stat().st_mtime, reverse=True)
    for stale in backups[BACKUP_RETENTION:]:
        stale.unlink(missing_ok=True)
    return {
        "ok": True,
        "backup": destination.name,
        "size_bytes": destination.stat().st_size,
        "integrity": "ok",
        "retained_backups": min(len(backups), BACKUP_RETENTION),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def create_startup_backup():
    """Create a verified snapshot at boot only with an explicitly configured backup path."""
    if os.getenv("NEXORA_BACKUP_DIR"):
        return write_database_backup()
    return None


@router.post("/system/backup")
def create_database_backup(x_nexora_admin_token: str | None = Header(default=None)):
    expected = os.getenv("NEXORA_ADMIN_TOKEN", "")
    if not expected or not x_nexora_admin_token or not hmac.compare_digest(x_nexora_admin_token, expected):
        raise HTTPException(status_code=403, detail="Acesso administrativo não autorizado.")
    try:
        return write_database_backup()
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Não foi possível concluir o backup do banco de dados.") from exc
