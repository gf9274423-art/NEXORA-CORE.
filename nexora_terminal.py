import os
import time
from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter()
_started_at = time.monotonic()

class TerminalRequest(BaseModel):
    command: str = Field(min_length=1, max_length=80)

@router.get("/system/status")
def system_status():
    return {
        "name": "NEXORA CORE",
        "status": "online",
        "version": os.getenv("NEXORA_VERSION", "1.2.0"),
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "uptime_seconds": int(time.monotonic() - _started_at),
        "terminal_mode": "safe-allowlist",
    }

@router.post("/system/terminal")
def system_terminal(data: TerminalRequest):
    # Never execute user input through a shell or subprocess.
    command = data.command.strip().lower()
    commands = {
        "help": "Comandos disponíveis: help, status, version, uptime, clear",
        "status": "NEXORA CORE: online\\nGemini: " + ("conectado" if os.getenv("GEMINI_API_KEY", "").strip() else "não configurado"),
        "version": "NEXORA CORE versão " + os.getenv("NEXORA_VERSION", "1.2.0"),
        "uptime": "Servidor ativo há " + str(int(time.monotonic() - _started_at)) + " segundos",
        "clear": "",
    }
    if command not in commands:
        return {"ok": False, "output": "Comando não permitido. Digite help para ver os comandos disponíveis.", "mode": "safe-allowlist"}
    return {"ok": True, "output": commands[command], "mode": "safe-allowlist"}
