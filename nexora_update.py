import os
import shutil
import tempfile
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / ".nexora_backups"

VERSION = "1.0.0"

# Somente arquivos autorizados podem ser atualizados.
ALLOWED_FILES = {
    "main.py",
    "nexora_core.py",
    "requirements.txt",
    "nexora_update.py",
}


def status():
    return {
        "nome": "NEXORA UPDATE",
        "status": "Online",
        "versao": VERSION,
        "backup_automatico": True,
        "recuperacao": True,
        "atualizacao_segura": True
    }


def create_backup():
    BACKUP_DIR.mkdir(exist_ok=True)

    backup_name = datetime.now().strftime(
        "backup_%Y%m%d_%H%M%S"
    )

    backup_path = BACKUP_DIR / backup_name
    backup_path.mkdir()

    for filename in ALLOWED_FILES:
        source = BASE_DIR / filename

        if source.is_file():
            shutil.copy2(
                source,
                backup_path / filename
            )

    return str(backup_path)


def apply_update(files):
    if not isinstance(files, dict) or not files:
        raise ValueError("Pacote de atualização inválido.")

    for filename, content in files.items():
        if filename not in ALLOWED_FILES:
            raise ValueError(
                f"Arquivo não autorizado: {filename}"
            )

        if not isinstance(content, str):
            raise ValueError("Conteúdo inválido.")

    backup = create_backup()
    temporary_files = []

    try:
        for filename, content in files.items():
            destination = BASE_DIR / filename

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=BASE_DIR,
                delete=False
            ) as temp:
                temp.write(content)
                temporary_files.append(
                    (Path(temp.name), destination)
                )

        for temporary, destination in temporary_files:
            os.replace(temporary, destination)

        return {
            "sucesso": True,
            "mensagem": "Atualização aplicada.",
            "backup": backup
        }

    except Exception:
        for temporary, _ in temporary_files:
            if temporary.exists():
                temporary.unlink()

        restore_backup(backup)
        raise


def restore_backup(backup_path=None):
    if backup_path:
        backup = Path(backup_path)
    else:
        if not BACKUP_DIR.exists():
            raise FileNotFoundError("Nenhum backup encontrado.")

        backups = sorted(BACKUP_DIR.iterdir())

        if not backups:
            raise FileNotFoundError("Nenhum backup encontrado.")

        backup = backups[-1]

    if not backup.is_dir():
        raise ValueError("Backup inválido.")

    for filename in ALLOWED_FILES:
        source = backup / filename

        if source.is_file():
            shutil.copy2(
                source,
                BASE_DIR / filename
            )

    return {
        "sucesso": True,
        "mensagem": "Backup restaurado."
    }
