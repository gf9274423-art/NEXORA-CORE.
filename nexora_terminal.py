import json
import os
import re
import sqlite3
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

try:
    from google import genai
except ImportError:
    genai = None

router = APIRouter()
_started_at = time.monotonic()
DB_PATH = Path(os.getenv("NEXORA_DB_PATH", str(Path(__file__).resolve().parent / "nexora.db")))
DEFAULT_THEME = {
    "accent": "#f2f2f2",
    "surface": "#171717",
    "background": "#080808",
    "radius": 14,
    "compact": False,
    "chat_style": "rounded",
    "tabs_style": "pills",
}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class TerminalRequest(BaseModel):
    command: str = Field(min_length=1, max_length=80)


class EditRequest(BaseModel):
    instruction: str = Field(min_length=3, max_length=1200)


class ApplyRequest(BaseModel):
    theme: dict


def db():
    connection = sqlite3.connect(DB_PATH, timeout=20)
    connection.execute("""CREATE TABLE IF NOT EXISTS studio_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        theme_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    return connection


def clean_theme(value):
    if not isinstance(value, dict):
        raise ValueError("Configuração inválida.")
    theme = dict(DEFAULT_THEME)
    for key in ("accent", "surface", "background"):
        candidate = value.get(key, theme[key])
        if not isinstance(candidate, str) or not HEX.fullmatch(candidate):
            raise ValueError("A IA retornou uma cor inválida.")
        theme[key] = candidate
    radius = value.get("radius", theme["radius"])
    if not isinstance(radius, int) or isinstance(radius, bool) or not 8 <= radius <= 24:
        raise ValueError("Raio visual fora do limite permitido.")
    theme["radius"] = radius
    compact = value.get("compact", theme["compact"])
    if not isinstance(compact, bool):
        raise ValueError("Opção de espaçamento inválida.")
    theme["compact"] = compact
    if value.get("chat_style", theme["chat_style"]) not in ("rounded", "square"):
        raise ValueError("Estilo de chat não permitido.")
    if value.get("tabs_style", theme["tabs_style"]) not in ("pills", "underline"):
        raise ValueError("Estilo de abas não permitido.")
    theme["chat_style"] = value.get("chat_style", theme["chat_style"])
    theme["tabs_style"] = value.get("tabs_style", theme["tabs_style"])
    return theme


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
    command = data.command.strip().lower()
    commands = {
        "help": "Comandos: help, status, version, uptime, clear",
        "status": "NEXORA CORE: online\\nGemini: " + ("conectado" if os.getenv("GEMINI_API_KEY", "").strip() else "não configurado"),
        "version": "NEXORA CORE versão " + os.getenv("NEXORA_VERSION", "1.2.0"),
        "uptime": "Servidor ativo há " + str(int(time.monotonic() - _started_at)) + " segundos",
        "clear": "",
    }
    if command not in commands:
        return {"ok": False, "output": "Comando não permitido. Digite help para ver os comandos disponíveis.", "mode": "safe-allowlist"}
    return {"ok": True, "output": commands[command], "mode": "safe-allowlist"}


@router.get("/studio/config")
def studio_config():
    with db() as conn:
        row = conn.execute("SELECT theme_json FROM studio_versions ORDER BY id DESC LIMIT 1").fetchone()
    return {"theme": json.loads(row[0]) if row else DEFAULT_THEME, "has_saved_version": bool(row)}


@router.post("/studio/preview")
def studio_preview(data: EditRequest):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or genai is None:
        raise HTTPException(status_code=503, detail="Editor IA precisa da conexão Gemini.")
    prompt = (
        "Você é o editor visual da NEXORA CORE. Interprete o pedido do usuário e proponha "
        "somente uma configuração visual segura para a interface web. Não gere código, HTML, "
        "JavaScript, CSS livre, comandos, URLs ou ações de servidor. Responda apenas JSON válido "
        "com as chaves accent, surface, background (cores hex #RRGGBB), radius (inteiro 8 a 24), "
        "compact (boolean), chat_style (rounded ou square), tabs_style (pills ou underline). "
        "Mantenha alto contraste e fundo escuro. Configuração atual: " + json.dumps(DEFAULT_THEME) +
        ". Pedido: " + data.instruction
    )
    try:
        result = genai.Client(api_key=key).models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            contents=prompt,
            config={"response_mime_type": "application/json"},
        )
        proposal = clean_theme(json.loads((result.text or "").strip()))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Não consegui criar a prévia. Tente descrever a mudança de outro jeito.") from exc
    return {"theme": proposal, "message": "Prévia criada. Confira antes de aplicar."}


@router.post("/studio/apply")
def studio_apply(data: ApplyRequest):
    try:
        theme = clean_theme(data.theme)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with db() as conn:
        conn.execute("INSERT INTO studio_versions(theme_json) VALUES (?)", (json.dumps(theme),))
    return {"ok": True, "theme": theme, "message": "Alterações visuais aplicadas e salvas."}


@router.post("/studio/undo")
def studio_undo():
    with db() as conn:
        rows = conn.execute("SELECT id, theme_json FROM studio_versions ORDER BY id DESC LIMIT 2").fetchall()
        if len(rows) < 2:
            raise HTTPException(status_code=409, detail="Ainda não existe uma versão anterior para restaurar.")
        conn.execute("DELETE FROM studio_versions WHERE id = ?", (rows[0][0],))
    return {"ok": True, "theme": json.loads(rows[1][1]), "message": "Versão visual anterior restaurada."}
