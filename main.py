import logging
import os
import sqlite3
import secrets
import httpx
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from nexora_games import router as games_router, GameRequest, create_game
from nexora_projects import router as projects_router, WebProjectRequest, create_web_project, suggest_project_title
from nexora_evolution import router as evolution_router, assess_upgrade
from nexora_terminal import router as terminal_router
from nexora_accounts import router as accounts_router, current_user
from nexora_operations import router as operations_router, create_startup_backup
from nexora_tripo import router as tripo_router

try:
    from google import genai
except ImportError:
    genai = None

APP_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("NEXORA_DB_PATH", str(APP_DIR / "nexora.db")))
DB_LOCK = Lock()
MAX_MULTIPLAYER_PLAYERS = 8
API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
AI_PROVIDER = os.getenv("NEXORA_AI_PROVIDER", "gemini").strip().lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "").strip()

app = FastAPI(title="NEXORA CORE", version=os.getenv("NEXORA_VERSION", "1.4.0"))
app.include_router(games_router)
app.include_router(projects_router)
app.include_router(evolution_router)
app.include_router(terminal_router)
app.include_router(accounts_router)
app.include_router(operations_router)
app.include_router(tripo_router)


def db_connect():
    connection = sqlite3.connect(DB_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with DB_LOCK:
        with db_connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS knowledge (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            history_columns = {row["name"] for row in db.execute("PRAGMA table_info(history)").fetchall()}
            if "user_id" not in history_columns:
                db.execute("ALTER TABLE history ADD COLUMN user_id INTEGER REFERENCES users(id)")
            knowledge_columns = {row["name"] for row in db.execute("PRAGMA table_info(knowledge)").fetchall()}
            if "user_id" not in knowledge_columns:
                db.execute("ALTER TABLE knowledge ADD COLUMN user_id INTEGER REFERENCES users(id)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS learning_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    rating TEXT NOT NULL CHECK(rating IN ('good', 'bad')),
                    correction TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
            """)
            feedback_columns = {row["name"] for row in db.execute("PRAGMA table_info(learning_feedback)").fetchall()}
            if "user_id" not in feedback_columns:
                db.execute("ALTER TABLE learning_feedback ADD COLUMN user_id INTEGER REFERENCES users(id)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_history_user_id ON history(user_id, id DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_user_id ON knowledge(user_id, id DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_feedback_user_rating ON learning_feedback(user_id, rating, id DESC)")
            db.execute("PRAGMA optimize")


init_db()
try:
    create_startup_backup()
except Exception:
    logging.exception("NEXORA: backup automático de inicialização falhou; confira o volume persistente.")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)


class Lesson(BaseModel):
    question: str = Field(min_length=1, max_length=3000)
    answer: str = Field(min_length=1, max_length=12000)


class LearningFeedback(BaseModel):
    question: str = Field(min_length=1, max_length=12000)
    answer: str = Field(min_length=1, max_length=12000)
    rating: str = Field(pattern="^(good|bad)$")
    correction: str = Field(default="", max_length=12000)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def format_recent_history(rows):
    """Format a short, account-scoped conversation window for the AI prompt."""
    return chr(10).join(
        f"Usuário: {row['question']}{chr(10)}NEXORA: {row['answer']}"
        for row in reversed(rows)
    )

# Multiplayer persistido em SQLite: funciona entre workers/processos e sobrevive a reinícios
# quando o banco está em um volume persistente.
class MultiplayerHostAction(BaseModel):
    host_player_id: str = Field(min_length=16, max_length=80)
    host_token: str = Field(min_length=24, max_length=100)


class MultiplayerWorldState(BaseModel):
    player_id: str = Field(min_length=8, max_length=80)
    host_token: str = Field(min_length=24, max_length=100)
    world_data: dict = Field(default_factory=dict)


class MultiplayerResumeRequest(BaseModel):
    host_token: str = Field(min_length=24, max_length=100)


class MultiplayerPlayerState(BaseModel):
    player_id: str = Field(min_length=8, max_length=80)
    x: float = Field(ge=-100000, le=100000)
    y: float = Field(ge=-10000, le=10000)
    z: float = Field(ge=-100000, le=100000)
    yaw: float = Field(ge=-1000, le=1000)


def init_multiplayer_db():
    with DB_LOCK:
        with db_connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS multiplayer_rooms (
                    code TEXT PRIMARY KEY,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS multiplayer_players (
                    player_id TEXT PRIMARY KEY,
                    room_code TEXT NOT NULL REFERENCES multiplayer_rooms(code) ON DELETE CASCADE,
                    x REAL NOT NULL DEFAULT 0,
                    y REAL NOT NULL DEFAULT 0,
                    z REAL NOT NULL DEFAULT 0,
                    yaw REAL NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
            """)
            room_columns = {row["name"] for row in db.execute("PRAGMA table_info(multiplayer_rooms)").fetchall()}
            if "host_player_id" not in room_columns:
                db.execute("ALTER TABLE multiplayer_rooms ADD COLUMN host_player_id TEXT NOT NULL DEFAULT ''")
            if "host_token" not in room_columns:
                db.execute("ALTER TABLE multiplayer_rooms ADD COLUMN host_token TEXT NOT NULL DEFAULT ''")
            if "world_state" not in room_columns:
                db.execute("ALTER TABLE multiplayer_rooms ADD COLUMN world_state TEXT NOT NULL DEFAULT '{}'")
            if "host_online" not in room_columns:
                db.execute("ALTER TABLE multiplayer_rooms ADD COLUMN host_online INTEGER NOT NULL DEFAULT 1")
            db.execute("CREATE INDEX IF NOT EXISTS idx_multiplayer_players_room ON multiplayer_players(room_code, updated_at)")


init_multiplayer_db()


def _clean_multiplayer_rooms(db, now):
    # Se o anfitrião cair, pausa o mundo e mantém o salvamento por 30 dias.
    stale_hosts = db.execute("""SELECT r.code FROM multiplayer_rooms r
        LEFT JOIN multiplayer_players p ON p.player_id = r.host_player_id AND p.room_code = r.code
        WHERE r.host_online = 1 AND (p.player_id IS NULL OR p.updated_at < ?)""", (now - 30,)).fetchall()
    for room in stale_hosts:
        db.execute("UPDATE multiplayer_rooms SET host_online = 0 WHERE code = ?", (room["code"],))
        db.execute("DELETE FROM multiplayer_players WHERE room_code = ? AND player_id != (SELECT host_player_id FROM multiplayer_rooms WHERE code = ?)", (room["code"], room["code"]))
    expired = db.execute("SELECT code FROM multiplayer_rooms WHERE created_at < ? AND host_online = 0", (now - 30 * 86400,)).fetchall()
    for room in expired:
        db.execute("DELETE FROM multiplayer_players WHERE room_code = ?", (room["code"],))
        db.execute("DELETE FROM multiplayer_rooms WHERE code = ?", (room["code"],))


@app.post("/multiplayer/rooms")
def multiplayer_create_room():
    now = datetime.now(timezone.utc).timestamp()
    with DB_LOCK:
        with db_connect() as db:
            _clean_multiplayer_rooms(db, now)
            db.commit()  # Persiste a pausa mesmo quando a requisição seguinte responde com erro.
            code = secrets.token_hex(5).upper()
            while db.execute("SELECT 1 FROM multiplayer_rooms WHERE code = ?", (code,)).fetchone():
                code = secrets.token_hex(5).upper()
            player_id = secrets.token_urlsafe(18)
            host_token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO multiplayer_rooms(code, created_at, updated_at, host_player_id, host_token, host_online) VALUES (?, ?, ?, ?, ?, 1)", (code, now, now, player_id, host_token))
            db.execute("INSERT INTO multiplayer_players(player_id, room_code, updated_at) VALUES (?, ?, ?)", (player_id, code, now))
    return {"success": True, "room_code": code, "player_id": player_id, "host_token": host_token, "is_host": True}


@app.post("/multiplayer/rooms/{code}/join")
def multiplayer_join_room(code: str):
    now = datetime.now(timezone.utc).timestamp()
    code = code.upper()
    with DB_LOCK:
        with db_connect() as db:
            _clean_multiplayer_rooms(db, now)
            db.commit()  # Persiste a pausa mesmo quando a requisição seguinte responde com erro.
            room = db.execute("SELECT code, host_online FROM multiplayer_rooms WHERE code = ?", (code,)).fetchone()
            if room is None:
                raise HTTPException(status_code=404, detail="Sala não encontrada ou expirada.")
            if not room["host_online"]:
                raise HTTPException(status_code=409, detail="O mundo está pausado. Aguarde o anfitrião voltar.")
            count = db.execute(
                "SELECT COUNT(*) AS total FROM multiplayer_players WHERE room_code = ? AND updated_at >= ?",
                (code, now - 15)
            ).fetchone()["total"]
            if count >= MAX_MULTIPLAYER_PLAYERS:
                raise HTTPException(status_code=409, detail=f"A sala já está cheia. Limite: {MAX_MULTIPLAYER_PLAYERS} jogadores.")
            player_id = secrets.token_urlsafe(18)
            db.execute(
                "INSERT INTO multiplayer_players(player_id, room_code, updated_at) VALUES (?, ?, ?)",
                (player_id, code, now)
            )
            db.execute("UPDATE multiplayer_rooms SET updated_at = ? WHERE code = ?", (now, code))
    return {"success": True, "room_code": code, "player_id": player_id, "is_host": False}


@app.post("/multiplayer/rooms/{code}/resume")
def multiplayer_resume_room(code: str, data: MultiplayerResumeRequest):
    now = datetime.now(timezone.utc).timestamp()
    code = code.upper()
    with DB_LOCK:
        with db_connect() as db:
            _clean_multiplayer_rooms(db, now)
            db.commit()  # Persiste a pausa mesmo quando a requisição seguinte responde com erro.
            room = db.execute("SELECT host_token FROM multiplayer_rooms WHERE code = ?", (code,)).fetchone()
            if room is None:
                raise HTTPException(status_code=404, detail="Mundo salvo não encontrado ou expirado.")
            if not room["host_token"] or not secrets.compare_digest(str(room["host_token"]), data.host_token):
                raise HTTPException(status_code=403, detail="Somente o anfitrião original pode retomar este mundo.")
            player_id = secrets.token_urlsafe(18)
            db.execute("DELETE FROM multiplayer_players WHERE room_code = ?", (code,))
            db.execute("UPDATE multiplayer_rooms SET host_player_id=?, host_online=1, updated_at=? WHERE code=?", (player_id, now, code))
            db.execute("INSERT INTO multiplayer_players(player_id, room_code, updated_at) VALUES (?, ?, ?)", (player_id, code, now))
    return {"success": True, "room_code": code, "player_id": player_id, "is_host": True, "resumed": True}


@app.post("/multiplayer/rooms/{code}/state")
def multiplayer_update_state(code: str, data: MultiplayerPlayerState):
    now = datetime.now(timezone.utc).timestamp()
    code = code.upper()
    with DB_LOCK:
        with db_connect() as db:
            _clean_multiplayer_rooms(db, now)
            db.commit()  # Persiste a pausa mesmo quando a requisição seguinte responde com erro.
            cursor = db.execute(
                """UPDATE multiplayer_players SET x=?, y=?, z=?, yaw=?, updated_at=?
                   WHERE room_code=? AND player_id=?""",
                (data.x, data.y, data.z, data.yaw, now, code, data.player_id)
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Jogador ou sala não encontrado.")
            room = db.execute("SELECT host_player_id FROM multiplayer_rooms WHERE code = ?", (code,)).fetchone()
            if room and room["host_player_id"] == data.player_id:
                db.execute("UPDATE multiplayer_rooms SET updated_at = ?, host_online = 1 WHERE code = ?", (now, code))
            players = db.execute(
                """SELECT player_id, x, y, z, yaw FROM multiplayer_players
                   WHERE room_code=? AND player_id != ? AND updated_at >= ? ORDER BY updated_at DESC""",
                (code, data.player_id, now - 15)
            ).fetchall()
    return {"success": True, "players": [dict(row) for row in players]}


@app.get("/multiplayer/rooms/{code}/state")
def multiplayer_get_state(code: str, player_id: str):
    now = datetime.now(timezone.utc).timestamp()
    code = code.upper()
    with DB_LOCK:
        with db_connect() as db:
            _clean_multiplayer_rooms(db, now)
            db.commit()  # Persiste a pausa mesmo quando a requisição seguinte responde com erro.
            player = db.execute(
                "SELECT 1 FROM multiplayer_players WHERE room_code=? AND player_id=?",
                (code, player_id)
            ).fetchone()
            if player is None:
                raise HTTPException(status_code=404, detail="Sala encerrada ou jogador desconectado.")
            db.execute(
                "UPDATE multiplayer_players SET updated_at=? WHERE room_code=? AND player_id=?",
                (now, code, player_id)
            )
            room = db.execute("SELECT host_player_id FROM multiplayer_rooms WHERE code=?", (code,)).fetchone()
            if room and room["host_player_id"] == player_id:
                db.execute("UPDATE multiplayer_rooms SET updated_at=?, host_online=1 WHERE code=?", (now, code))
            players = db.execute(
                """SELECT player_id, x, y, z, yaw FROM multiplayer_players
                   WHERE room_code=? AND player_id != ? AND updated_at >= ? ORDER BY updated_at DESC""",
                (code, player_id, now - 15)
            ).fetchall()
    return {"success": True, "players": [dict(row) for row in players]}


@app.post("/multiplayer/rooms/{code}/world")
def multiplayer_save_world(code: str, data: MultiplayerWorldState):
    import json
    code = code.upper()
    encoded = json.dumps(data.world_data, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 512_000:
        raise HTTPException(status_code=413, detail="O salvamento do mundo excede o limite de 512 KB.")
    with DB_LOCK:
        with db_connect() as db:
            room = db.execute("SELECT host_player_id, host_token FROM multiplayer_rooms WHERE code=?", (code,)).fetchone()
            if room is None:
                raise HTTPException(status_code=404, detail="Mundo não encontrado.")
            if room["host_player_id"] != data.player_id:
                raise HTTPException(status_code=403, detail="Somente o anfitrião pode salvar o mundo compartilhado.")
            if not room["host_token"] or not secrets.compare_digest(str(room["host_token"]), data.host_token):
                raise HTTPException(status_code=403, detail="Autorização do anfitrião inválida.")
            db.execute("UPDATE multiplayer_rooms SET world_state=?, updated_at=? WHERE code=?",
                       (encoded, datetime.now(timezone.utc).timestamp(), code))
    return {"success": True, "saved": True}


@app.get("/multiplayer/rooms/{code}/world")
def multiplayer_load_world(code: str, player_id: str):
    import json
    code = code.upper()
    with DB_LOCK:
        with db_connect() as db:
            room = db.execute("SELECT host_player_id, host_online, world_state FROM multiplayer_rooms WHERE code=?", (code,)).fetchone()
            if room is None:
                raise HTTPException(status_code=404, detail="Mundo salvo não encontrado.")
            member = db.execute("SELECT 1 FROM multiplayer_players WHERE room_code=? AND player_id=?", (code, player_id)).fetchone()
            if not member and not (not room["host_online"] and player_id == room["host_player_id"]):
                raise HTTPException(status_code=403, detail="Você não participa deste mundo.")
            return {"success": True, "host_online": bool(room["host_online"]), "world_data": json.loads(room["world_state"] or "{}")}


@app.post("/multiplayer/rooms/{code}/close")
def multiplayer_close_room(code: str, data: MultiplayerHostAction):
    code = code.upper()
    with DB_LOCK:
        with db_connect() as db:
            room = db.execute(
                "SELECT host_player_id, host_token FROM multiplayer_rooms WHERE code = ?", (code,)
            ).fetchone()
            if room is None:
                raise HTTPException(status_code=404, detail="Sala não encontrada.")
            if not secrets.compare_digest(str(room["host_player_id"]), data.host_player_id):
                raise HTTPException(status_code=403, detail="Somente quem criou o mundo pode pausá-lo.")
            if not room["host_token"] or not secrets.compare_digest(str(room["host_token"]), data.host_token):
                raise HTTPException(status_code=403, detail="Código de anfitrião inválido.")
            db.execute("UPDATE multiplayer_rooms SET host_online=0 WHERE code=?", (code,))
            db.execute("DELETE FROM multiplayer_players WHERE room_code=? AND player_id != ?", (code, data.host_player_id))
    return {"success": True, "closed": True, "saved": True, "paused": True}


@app.get("/health")
def health():
    return {"name": "NEXORA CORE", "status": "online", "version": app.version,
            "gemini_configured": bool(API_KEY)}


@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse(PAGE)


def detect_project_request(message: str):
    text = message.lower()
    action = any(word in text for word in ("crie", "criar", "faça", "faz", "fazer", "desenvolva", "desenvolver", "construa", "construir", "monta", "montar", "gere", "gerar", "quero criar", "quero fazer"))
    if not action:
        return None
    if any(word in text for word in ("jogo", "game")):
        genres = {
            "corrida": ("corrida", "carro", "racing"),
            "mundo aberto": ("mundo aberto", "open world"),
            "rpg": ("rpg", "roleplay"),
            "tiro": ("tiro", "fps", "shooter"),
            "terror": ("terror", "horror"),
            "sobrevivência": ("sobreviv", "survival"),
            "simulador": ("simulador", "simulação"),
            "estratégia": ("estratégia", "strategy"),
            "aventura": ("aventura", "adventure"),
            "plataforma": ("plataforma", "platformer"),
            "esportes": ("esporte", "futebol"),
            "puzzle": ("puzzle", "quebra-cabeça")
        }
        genre = next((name for name, words in genres.items() if any(w in text for w in words)), "aventura")
        return ("game", genre)
    if any(word in text for word in ("aplicativo", " app ", "app ", "aplicação")):
        return ("app", "app")
    if "site" in text or "página web" in text or "website" in text:
        return ("site", "site")
    return None


@app.get("/ai/providers")
def ai_provider_status():
    return {"active_provider": AI_PROVIDER if AI_PROVIDER in ("gemini", "claude") else "invalid", "providers": {"gemini": {"configured": bool(API_KEY), "model": MODEL_NAME}, "claude": {"configured": bool(ANTHROPIC_API_KEY and ANTHROPIC_MODEL), "model": ANTHROPIC_MODEL or None}}}


@app.post("/chat")
def chat(data: ChatRequest, request: Request):
    user = current_user(request)
    if any(term in data.message.lower() for term in ("melhore a ia", "melhore a qualidade", "aumente o fps", "deixe a ia mais inteligente", "evolua a nexora", "melhore os jogos", "otimize os jogos")):
        plan = assess_upgrade(data.message)
        supported = ", ".join(plan["supported_now"]) or "Nenhuma capacidade avançada disponível ainda"
        missing = ", ".join(plan["missing_capabilities"]) or "Nenhuma lacuna específica identificada"
        answer = f"Analisei o pedido. Já posso usar: {supported}. Ainda falta: {missing}. Melhorias seguras compatíveis são aplicadas ao gerar o próximo projeto. Mudanças no código da própria NEXORA precisam de revisão e testes antes de entrar em produção."
        with DB_LOCK:
            with db_connect() as db:
                db.execute("INSERT INTO history(user_id, question, answer, created_at) VALUES (?, ?, ?, ?)", (user["id"], data.message, answer, now_iso()))
        return {"answer": answer, "evolution": plan}

    project_intent = detect_project_request(data.message)
    if project_intent:
        kind, genre = project_intent
        if kind == "game":
            result = create_game(GameRequest(
                title="Jogo NEXORA",
                genre=genre,
                description=data.message[:3000] if len(data.message) >= 8 else data.message + " para celular"
            ))
            answer = (
                "Criei um projeto inicial de jogo 3D em Godot. Ele contém os arquivos-fonte "
                "e pode ser baixado para continuar o desenvolvimento. Ainda não é um jogo ultra-realista completo."
            )
            project = {"type": "game", "name": result["game"], "download_url": result["download_url"],
                       "preview_url": result.get("preview_url"), "apk_url": f"/games/build-apk/{result['game']}",
                       "files": result["files"], "engine": result["engine"]}
        else:
            result = create_web_project(WebProjectRequest(
                title=suggest_project_title(data.message, kind),
                kind=kind,
                description=data.message
            ))
            feature_text = ", ".join(result.get("features", []))
            answer = (
                "Criei um " + ("aplicativo web" if kind == "app" else "site") +
                " com o modelo " + result.get("template", "personalizável") +
                ". Recursos incluídos: " + feature_text +
                ". Recursos que dependem de serviços externos, como pagamentos, login próprio, envio real de pedidos ou reprodução de mídia, precisam de integração."
            )
            project = {"type": kind, "name": result["project"], "download_url": result["download_url"],
                       "files": result["files"], "template": result.get("template"),
                       "features": result.get("features", []), "preview_url": result.get("preview_url")}
        with DB_LOCK:
            with db_connect() as db:
                db.execute(
                    "INSERT INTO history(user_id, question, answer, created_at) VALUES (?, ?, ?, ?)",
                    (user["id"], data.message, answer, now_iso())
                )
                db.execute(
                    "INSERT INTO projects(user_id, name, project_type, download_url, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user["id"], project["name"], project["type"], project["download_url"], now_iso())
                )
        return {"answer": answer, "project": project}

    if AI_PROVIDER not in ("gemini", "claude"):
        raise HTTPException(status_code=503, detail="Provedor de IA inválido. Use gemini ou claude.")
    if AI_PROVIDER == "claude" and (not ANTHROPIC_API_KEY or not ANTHROPIC_MODEL):
        raise HTTPException(status_code=503, detail="Claude ainda não foi ativado. O responsável pelo servidor precisa configurar as credenciais autorizadas.")
    if AI_PROVIDER == "gemini" and not API_KEY:
        raise HTTPException(status_code=503, detail="A IA ainda não está conectada. Configure GEMINI_API_KEY nas variáveis do servidor.")
    if AI_PROVIDER == "gemini" and genai is None:
        raise HTTPException(status_code=500, detail="Biblioteca google-genai não instalada.")

    with DB_LOCK:
        with db_connect() as db:
            recent_history = db.execute(
                "SELECT question, answer FROM history WHERE user_id = ? ORDER BY id DESC LIMIT 8", (user["id"],)
            ).fetchall()
            lessons = db.execute(
                "SELECT question, answer FROM knowledge WHERE user_id = ? ORDER BY id DESC LIMIT 30", (user["id"],)
            ).fetchall()
            corrections = db.execute(
                "SELECT question, correction FROM learning_feedback WHERE user_id = ? AND rating = 'bad' AND correction != '' ORDER BY id DESC LIMIT 20", (user["id"],)
            ).fetchall()
            positive_examples = db.execute(
                "SELECT question, answer FROM learning_feedback WHERE user_id = ? AND rating = 'good' ORDER BY id DESC LIMIT 10", (user["id"],)
            ).fetchall()

    conversation_context = format_recent_history(recent_history)
    knowledge = "\\n".join(
        f"Pergunta: {row['question']}\\nResposta: {row['answer']}" for row in reversed(lessons)
    )
    learned_corrections = "\\n".join(
        f"Pedido anterior: {row['question']}\\nCorreção aprovada pelo usuário: {row['correction']}"
        for row in reversed(corrections)
    )
    approved_examples = "\\n".join(
        f"Pedido: {row['question']}\\nResposta aprovada: {row['answer']}"
        for row in reversed(positive_examples)
    )
    prompt = f"""Você é a NEXORA CORE, uma IA criadora de jogos, aplicativos e sites.
Responda em português brasileiro, de forma objetiva. Não diga que criou, testou ou
publicou arquivos se isso não foi feito. Explique limitações técnicas com honestidade.

HISTÓRICO RECENTE DESTA CONTA (use apenas como contexto; a mensagem atual tem prioridade):
{conversation_context or "Esta é a primeira mensagem da conversa."}

CONHECIMENTOS SALVOS:
{knowledge or "Nenhum conhecimento salvo ainda."}

CORREÇÕES APROVADAS:
{learned_corrections or "Ainda não há correções registradas."}

EXEMPLOS AVALIADOS POSITIVAMENTE:
{approved_examples or "Ainda não há exemplos aprovados."}

MENSAGEM:
{data.message}
"""
    try:
        if AI_PROVIDER == "claude":
            response = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": ANTHROPIC_MODEL, "max_tokens": 2048, "messages": [{"role": "user", "content": prompt}]},
                timeout=60.0,
            )
            response.raise_for_status()
            payload = response.json()
            answer = "\\n".join(item.get("text", "") for item in payload.get("content", []) if item.get("type") == "text").strip() or "Não consegui gerar uma resposta desta vez."
        else:
            result = genai.Client(api_key=API_KEY).models.generate_content(model=MODEL_NAME, contents=prompt)
            answer = (getattr(result, "text", None) or "").strip() or "Não consegui gerar uma resposta desta vez."
    except Exception as exc:
        logging.exception("Falha no provedor de IA selecionado (%s).", AI_PROVIDER)
        raise HTTPException(status_code=502, detail="Falha ao consultar a IA. Verifique a conexão do provedor e tente novamente.") from exc

    with DB_LOCK:
        with db_connect() as db:
            db.execute(
                "INSERT INTO history(user_id, question, answer, created_at) VALUES (?, ?, ?, ?)",
                (user["id"], data.message, answer, now_iso())
            )
    return {"answer": answer}


@app.post("/learning/feedback")
def save_learning_feedback(data: LearningFeedback, request: Request):
    user = current_user(request)
    question = data.question.strip()
    answer = data.answer.strip()
    correction = data.correction.strip()
    if data.rating == "bad" and not correction:
        raise HTTPException(status_code=422, detail="Explique como a resposta deveria ser corrigida para a NEXORA aprender.")
    with DB_LOCK:
        with db_connect() as db:
            cursor = db.execute(
                "INSERT INTO learning_feedback(user_id, question, answer, rating, correction, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user["id"], question, answer, data.rating, correction, now_iso())
            )
            if data.rating == "bad":
                db.execute(
                    "INSERT INTO knowledge(user_id, question, answer, created_at) VALUES (?, ?, ?, ?)",
                    (user["id"], "Correção aprovada pelo usuário para: " + question[:2900], correction, now_iso())
                )
    return {"ok": True, "message": "Feedback registrado. A correção será consultada nas próximas conversas.", "id": cursor.lastrowid}


@app.get("/learning/status")
def learning_status(request: Request):
    user = current_user(request)
    with DB_LOCK:
        with db_connect() as db:
            total = db.execute("SELECT COUNT(*) FROM learning_feedback WHERE user_id = ?", (user["id"],)).fetchone()[0]
            corrections = db.execute("SELECT COUNT(*) FROM learning_feedback WHERE user_id = ? AND rating = 'bad' AND correction != ''", (user["id"],)).fetchone()[0]
            positive = db.execute("SELECT COUNT(*) FROM learning_feedback WHERE user_id = ? AND rating = 'good'", (user["id"],)).fetchone()[0]
            lessons = db.execute("SELECT COUNT(*) FROM knowledge WHERE user_id = ?", (user["id"],)).fetchone()[0]
            recent = db.execute(
                "SELECT question, correction, created_at FROM learning_feedback WHERE user_id = ? AND correction != '' ORDER BY id DESC LIMIT 5", (user["id"],)
            ).fetchall()
    return {
        "feedback_total": total,
        "corrections_learned": corrections,
        "positive_examples": positive,
        "knowledge_total": lessons,
        "recent_corrections": [dict(row) for row in recent],
        "learning_mode": "feedback-supervision"
    }


@app.post("/training/add")
def add_lesson(data: Lesson, request: Request):
    user = current_user(request)
    with DB_LOCK:
        with db_connect() as db:
            cursor = db.execute(
                "INSERT INTO knowledge(user_id, question, answer, created_at) VALUES (?, ?, ?, ?)",
                (user["id"], data.question.strip(), data.answer.strip(), now_iso())
            )
    return {"message": "Conhecimento salvo na NEXORA CORE.", "id": cursor.lastrowid}


@app.get("/training/knowledge")
def list_knowledge(request: Request):
    user = current_user(request)
    with DB_LOCK:
        with db_connect() as db:
            rows = db.execute(
                "SELECT id, question, answer, created_at FROM knowledge WHERE user_id = ? ORDER BY id DESC", (user["id"],)
            ).fetchall()
    return {"knowledge": [dict(row) for row in rows]}


@app.delete("/training/knowledge/{lesson_id}")
def delete_lesson(lesson_id: int, request: Request):
    user = current_user(request)
    with DB_LOCK:
        with db_connect() as db:
            cursor = db.execute("DELETE FROM knowledge WHERE id = ? AND user_id = ?", (lesson_id, user["id"]))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Conhecimento não encontrado.")
    return {"message": "Conhecimento removido."}


@app.get("/history")
def history(request: Request, limit: int = 30):
    user = current_user(request)
    limit = max(1, min(limit, 100))
    with DB_LOCK:
        with db_connect() as db:
            rows = db.execute(
                "SELECT question, answer, created_at FROM history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user["id"], limit)
            ).fetchall()
    return {"history": [dict(row) for row in rows]}


PAGE = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#080808">
<title>NEXORA CORE</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;background:#080808;color:#f5f5f5;font:16px Arial,sans-serif;min-height:100vh}
header{padding:18px 16px;border-bottom:1px solid #292929;background:#0d0d0d;position:sticky;top:0;z-index:2}
header h1{font-size:21px;letter-spacing:4px;margin:0}header p{margin:6px 0 0;color:#aaa;font-size:13px}
button,input,textarea{font:inherit;border-radius:10px}
#menuToggle{position:fixed;top:14px;left:14px;z-index:30;width:42px;height:42px;border:1px solid #444;background:#171717;color:#fff;border-radius:12px;font-size:22px;display:none;align-items:center;justify-content:center;cursor:pointer}
#appNav{position:fixed;z-index:25;inset:0 auto 0 0;width:min(290px,84vw);height:100dvh;margin:0;padding:76px 12px 18px;background:#101010;border-right:1px solid #303030;display:flex;flex-direction:column;gap:7px;overflow-y:auto;transform:translateX(-105%);transition:transform .22s ease;box-shadow:12px 0 36px #0008}
#appNav.open{transform:translateX(0)}
#appNav button{width:100%;text-align:left;border:1px solid transparent;background:transparent;color:#ddd;padding:13px 14px;border-radius:11px;cursor:pointer}
#appNav button:hover{background:#202020}
#appNav button.active{background:#f5f5f5;color:#080808;border-color:#f5f5f5;font-weight:700}
#navBackdrop{display:none;position:fixed;inset:0;z-index:24;background:#0009}
#navBackdrop.visible{display:block}
header{padding-left:68px}
main{max-width:850px;margin:auto;padding:0 14px 20px}
.panel{display:none}.panel.active{display:block}
#messages{display:flex;flex-direction:column;gap:12px;padding:12px 0 18px}
.msg{max-width:92%;white-space:pre-wrap;overflow-wrap:anywhere;padding:13px 14px;border-radius:14px;line-height:1.45}
.user{align-self:flex-end;background:#eee;color:#111}.ai{align-self:flex-start;background:#1b1b1b;border:1px solid #333}
.composer{position:sticky;bottom:var(--keyboard-inset,0px);background:#080808;padding:10px 0 calc(10px + env(safe-area-inset-bottom));display:flex;gap:8px;z-index:4}
input,textarea{width:100%;background:#151515;color:white;border:1px solid #444;padding:13px;outline:none}
textarea{min-height:90px;resize:vertical}
.composer textarea{min-width:0;min-height:52px;max-height:180px;resize:vertical}.composer button{min-width:82px;align-self:stretch}
small,.muted{color:#aaa}.field{margin:12px 0}.field label{display:block;margin-bottom:7px}
.item{background:#171717;border:1px solid #333;border-radius:10px;padding:12px;margin:10px 0;overflow-wrap:anywhere}
.item button{margin-top:8px}.status{color:#bbb;padding:8px 0;font-size:13px}
@media(max-width:480px){header{padding:14px 12px 14px 66px}.msg{max-width:96%}#menuToggle{top:10px;left:10px}}
/* NEXORA CORE visual refresh */
:root{--nx-bg:#08090d;--nx-panel:#11141b;--nx-panel-2:#171b24;--nx-line:#292f3b;--nx-text:#f4f6fb;--nx-muted:#9aa4b5;--nx-accent:#e8edf7}
body{background:radial-gradient(ellipse at 50% -18%,#202b40 0%,#0b0e14 42%,#07080b 100%);color:var(--nx-text);font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Arial,sans-serif;letter-spacing:.01em}
header{background:#0c1018eF;border-bottom:1px solid #303746;backdrop-filter:blur(16px);box-shadow:0 8px 30px #0003}
header h1{font-size:20px;font-weight:800;letter-spacing:.22em;background:linear-gradient(100deg,#fff,#aebbd0);-webkit-background-clip:text;background-clip:text;color:transparent}
header p{color:var(--nx-muted)}
main{max-width:900px;padding:18px 16px 28px}
.panel{animation:nxFade .22s ease}
.panel h2{font-size:22px;letter-spacing:-.025em;margin:12px 0;color:#f7f9ff}
.muted,.status,small{color:var(--nx-muted)}
.item{background:linear-gradient(145deg,#151a24,#10141c);border:1px solid #2b3341;border-radius:16px;padding:16px;box-shadow:0 10px 28px #0002}
.msg{max-width:88%;padding:15px 17px;border-radius:18px;line-height:1.55;box-shadow:0 5px 18px #0002}
.msg.user{background:linear-gradient(135deg,#f5f7fb,#cbd5e4);color:#111827;border:1px solid #fff}
.msg.ai{background:linear-gradient(145deg,#171d28,#11151d);border:1px solid #303a4a;color:#edf2fa;border-bottom-left-radius:6px}
.composer{padding:12px;background:#0d1119eF;border:1px solid #303746;border-radius:18px;box-shadow:0 12px 34px #0005;backdrop-filter:blur(14px);gap:10px}
input,textarea,select{background:#101620;color:#f5f7fb;border:1px solid #343e4e;border-radius:12px;transition:border-color .18s,box-shadow .18s}
input:focus,textarea:focus,select:focus{border-color:#aebbd0;box-shadow:0 0 0 3px #aebbd01f;outline:none}
textarea{line-height:1.5}
button{font-weight:650;transition:transform .16s ease,background .16s ease,border-color .16s ease,opacity .16s ease}
button:active{transform:scale(.98)}
button:disabled{opacity:.55;cursor:wait}
button.primary,.primary{border:1px solid #f0f3fa;background:linear-gradient(135deg,#f7f9ff,#cbd5e4);color:#111827;padding:12px 17px;border-radius:12px;box-shadow:0 5px 16px #0003}
button.primary:hover,.primary:hover{background:#fff;box-shadow:0 7px 22px #aebbd033}
button.action,.action{border:1px solid #394455;background:#1a2230;color:#e9eef7;padding:10px 14px;border-radius:11px}
button.action:hover,.action:hover{background:#242f40;border-color:#68778d}
#menuToggle{background:#171e2a;border:1px solid #3a4658;box-shadow:0 5px 18px #0005;backdrop-filter:blur(12px)}
#menuToggle:hover{background:#263246;border-color:#7d8da5}
#appNav{background:linear-gradient(180deg,#111722,#0b0f16);border-right:1px solid #303b4b;box-shadow:18px 0 50px #0009}
#appNav button{font-size:14px;padding:14px 15px;border-radius:12px;color:#cbd4e2}
#appNav button.active{background:linear-gradient(120deg,#f4f6fb,#cbd5e4);color:#111827;box-shadow:0 5px 18px #0004}
#navBackdrop{backdrop-filter:blur(3px)}
#authPanel{padding:24px 18px!important}
#authPanel>.item{background:linear-gradient(145deg,#171e2a,#0f131b)!important;border:1px solid #354052!important;border-radius:22px!important;box-shadow:0 22px 70px #0008}
#authHeading{font-size:25px;letter-spacing:-.03em}
#chatStatus{padding:8px 4px}
a{color:#dce7f8;text-underline-offset:3px}a:hover{color:#fff}
::selection{background:#dce7f8;color:#111827}
@keyframes nxFade{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:translateY(0)}}
@media(max-width:480px){main{padding:12px 12px 22px}.panel h2{font-size:20px}.composer{border-radius:15px;padding:9px}#messages{gap:10px}.msg{padding:13px 14px}}

/* Interface clara inspirada no layout do ChatGPT */
:root{color-scheme:light!important;--nx-bg:#ffffff;--nx-panel:#ffffff;--nx-panel-2:#f7f7f8;--nx-line:#e5e5e5;--nx-text:#202123;--nx-muted:#6b6b6b}
html,body{background:#fff!important;color:#202123!important}
body{background:#fff!important;color:#202123!important}
header{background:#fff!important;color:#202123!important;border-bottom:1px solid #e5e5e5!important;box-shadow:none!important;backdrop-filter:none!important}
header h1{background:none!important;color:#202123!important;-webkit-text-fill-color:#202123!important;letter-spacing:.08em!important}
header p,.muted,.status,small{color:#6b6b6b!important}
#appNav{background:#f7f7f8!important;color:#202123!important;border-right:1px solid #e5e5e5!important;box-shadow:12px 0 32px #0000000d!important}
#appNav button{color:#303030!important;background:transparent!important;border:1px solid transparent!important;border-radius:10px!important;font-size:14px!important;font-weight:500!important;padding:11px 13px!important;box-shadow:none!important}
#appNav button:hover{background:#ececec!important}
#appNav button.active{background:#e7e7e7!important;color:#111!important;border-color:#e7e7e7!important;font-weight:650!important}
#appNav .newChatButton{background:#fff!important;border:1px solid #d9d9d9!important;color:#202123!important;font-weight:650!important;margin:8px 0 14px!important}
#appNav .newChatButton:hover{background:#ededed!important}
.navBrand{display:flex;align-items:center;gap:11px;padding:0 8px 20px;border-bottom:1px solid #e5e5e5;margin-bottom:12px;color:#202123}
.brandMark{width:34px;height:34px;border-radius:11px;background:#202123;color:#fff;display:grid;place-items:center;font-weight:800;font-size:18px}
.navBrand strong{display:block;font-size:13px;letter-spacing:.06em}
.navBrand small{display:block;font-size:11px;margin-top:3px;color:#777!important}
.navSectionLabel{font-size:10px;letter-spacing:.12em;color:#888;padding:10px 12px 3px;font-weight:700}
.navFooter{margin-top:auto;padding:14px 10px 4px;border-top:1px solid #e5e5e5;color:#777;font-size:11px}
#menuToggle{background:#fff!important;color:#202123!important;border:1px solid #e5e5e5!important;box-shadow:0 2px 8px #0000000b!important}
#menuToggle:hover{background:#f3f3f3!important}
#navBackdrop{background:#0005!important;backdrop-filter:blur(2px)}
main{background:#fff!important;color:#202123!important}
.panel h2{color:#202123!important}
.item,.msg.ai{background:#f7f7f8!important;color:#202123!important;border:1px solid #e5e5e5!important;box-shadow:none!important}
.msg.user{background:#e9e9e9!important;color:#202123!important;border:1px solid #e1e1e1!important;box-shadow:none!important}
.composer{background:#fff!important;border:1px solid #dedede!important;box-shadow:0 4px 18px #0000000a!important}
input,textarea,select{background:#fff!important;color:#202123!important;border:1px solid #d9d9d9!important}
input::placeholder,textarea::placeholder{color:#888!important}
button.primary,.primary{background:#202123!important;color:#fff!important;border:1px solid #202123!important;box-shadow:none!important}
button.primary:hover,.primary:hover{background:#383838!important}
button.action,.action{background:#fff!important;color:#202123!important;border:1px solid #d9d9d9!important;box-shadow:none!important}
button.action:hover,.action:hover{background:#f1f1f1!important}
a{color:#333!important}
#authPanel>.item{background:#fff!important;border:1px solid #e5e5e5!important;box-shadow:0 12px 38px #0000000c!important}
#authPanel h2{color:#202123!important}
@media(max-width:480px){#appNav{padding-top:66px}.navBrand{padding-bottom:16px}}

/* Layout persistente: navegação fixa e área de conteúdo com rolagem própria */
html,body{min-height:100%;background:#fff!important}
#appNav{position:fixed!important;top:0!important;bottom:0!important;height:100dvh!important;overflow-y:auto!important;overscroll-behavior:contain!important;z-index:50!important}
#menuToggle{position:fixed!important;z-index:60!important}
#navBackdrop{z-index:45!important}
header{position:sticky!important;top:0!important;z-index:20!important}
#appMain{min-height:calc(100dvh - 72px);padding-bottom:32px}
#messages{padding-bottom:24px}
.composer{position:sticky!important;bottom:var(--keyboard-inset,0px)!important;z-index:15!important;scroll-margin-bottom:12px}
.projectSearch{display:flex;align-items:center;gap:10px;padding:5px 12px;border:1px solid #d8d8d8;border-radius:14px;background:#fff;margin:18px 0 8px;box-shadow:0 2px 8px #00000008}
.projectSearch span{font-size:24px;color:#666}
.projectSearch input{border:0!important;box-shadow:none!important;padding:11px 4px!important;min-width:0}
.projectCard{background:#fff!important;border:1px solid #e5e5e5!important;border-radius:15px!important;padding:18px!important;margin:12px 0!important}
.projectCard strong{font-size:16px;color:#202123}
.projectActions{margin-top:14px}
.projectOpen{display:inline-flex;padding:10px 14px;border:1px solid #d7d7d7;border-radius:10px;background:#f7f7f7;color:#202123!important;text-decoration:none;font-weight:650}
.projectOpen:hover{background:#ededed}

/* Acabamento claro e ergonomia mobile */
#chat{display:flex;flex-direction:column;min-height:calc(100dvh - 105px)}
#messages{width:100%;max-width:820px;margin:0 auto;flex:1;gap:14px;scroll-margin-bottom:calc(90px + var(--keyboard-inset,0px))}
#chatForm{width:100%;max-width:820px;margin:0 auto 4px;border-radius:18px;padding:9px;align-items:flex-end;box-shadow:0 5px 24px #0000000a!important}
#chatForm textarea{border:0!important;box-shadow:none!important;background:transparent!important;min-height:48px;max-height:150px;padding:12px;outline:none}
#chatForm button{min-height:46px;min-width:76px;border-radius:13px}
#chatStatus{width:100%;max-width:820px;margin:0 auto;color:#777!important;font-size:12px}
.msg{overflow-wrap:anywhere;scroll-margin-bottom:calc(100px + var(--keyboard-inset,0px))}
@media(max-width:600px){#chat{min-height:calc(100dvh - 82px)}#chatForm{gap:6px;padding:7px;border-radius:16px}#chatForm textarea{font-size:16px;min-height:46px;padding:10px}#chatForm button{min-width:66px;padding:10px;font-size:14px}#messages{padding-top:14px;padding-bottom:14px}}
</style>
</head>
<body>
<section id="authPanel" style="max-width:460px;margin:9vh auto;padding:24px"><div class="item" style="padding:24px"><h2 id="authHeading">Entrar na NEXORA</h2><p class="muted">Entre ou crie sua conta para manter seus projetos e conversas salvos.</p><form id="authForm"><div class="field"><label for="authEmail">E-mail</label><input id="authEmail" type="email" autocomplete="email" required></div><div class="field"><label for="authPassword">Senha (mínimo 8 caracteres)</label><input id="authPassword" type="password" minlength="8" maxlength="128" autocomplete="current-password" required></div><button class="primary" id="authSubmit" style="width:100%">Entrar</button></form><button class="action" id="authToggle" type="button" style="width:100%;margin-top:10px">Criar conta</button><p id="authStatus" class="status" aria-live="polite"></p></div></section><button id="menuToggle" type="button" aria-label="Abrir menu" aria-expanded="false">☰</button><div id="navBackdrop"></div><header><h1>NEXORA CORE</h1><p>Inteligência Artificial Criadora de Jogos, Aplicativos e Sites · <span id="status">Conectando...</span> <span id="accountBar" style="display:none;float:right"><span id="accountEmail"></span> · <button id="logoutButton" class="action" type="button">Sair</button></span></p></header>
<nav id="appNav" style="display:none" aria-label="Menu principal"><div class="navBrand"><span class="brandMark">N</span><div><strong>NEXORA CORE</strong><small>Seu espaço de criação</small></div></div><button id="newChatButton" class="newChatButton" type="button">＋ Nova conversa</button><div class="navSectionLabel">SEU ESPAÇO</div><button class="active" data-tab="chat">◫ Chat IA</button><button data-tab="history">◷ Histórico</button><button data-tab="myprojects">▣ Meus projetos</button><div class="navSectionLabel">FERRAMENTAS</div><button data-tab="training">✧ Training Lab</button><button data-tab="studio">✎ Editor IA</button><button data-tab="evolution">↗ Evolução</button><button data-tab="system">⚙ Sistema</button><div class="navFooter">NEXORA CORE · Online</div></nav>
<main id="appMain" style="display:none">
<section id="chat" class="panel active">
<div id="messages"><div class="msg ai">Olá! Eu sou a NEXORA CORE. O que vamos criar hoje?</div></div>
<form id="chatForm" class="composer"><textarea id="message" maxlength="20000" rows="2" autocomplete="off" placeholder="Converse ou peça para criar/alterar um jogo, aplicativo ou site..." required></textarea><button class="primary" id="send">Enviar</button></form>
<p class="status" id="chatStatus">Suas conversas aparecem aqui.</p>
</section>
<section id="games" class="panel"><h2>Criador de jogos 3D</h2><p class="muted">Descreva seu jogo para criar um projeto Godot 3D.</p><form id="gameForm"><div class="field"><label for="gameTitle">Nome do jogo</label><input id="gameTitle" maxlength="60" required placeholder="Meu jogo 3D"></div><div class="field"><label for="gameGenre">Gênero</label><select id="gameGenre" required><option value="corrida">Corrida</option><option value="mundo aberto">Mundo aberto</option><option value="rpg">RPG</option><option value="tiro">Tiro</option><option value="terror">Terror</option><option value="sobrevivência">Sobrevivência</option><option value="aventura" selected>Aventura</option><option value="simulador">Simulador</option><option value="estratégia">Estratégia</option><option value="plataforma">Plataforma</option><option value="esportes">Esportes</option><option value="puzzle">Puzzle</option></select></div><div class="field"><label for="gameDescription">Como deve ser o jogo?</label><textarea id="gameDescription" maxlength="3000" required placeholder="Descreva cenário, personagem e objetivo..."></textarea></div><button class="primary" id="gameCreate">Criar projeto 3D</button></form><p class="status" id="gameStatus"></p><div id="gameResult"></div></section>
<section id="training" class="panel">
<h2>Training Lab</h2>
<div class="item"><strong>Evolução da NEXORA</strong><p class="status" id="learningStats">Carregando dados de aprendizado...</p><div id="learningCorrections"></div></div><p class="muted">Adicione conhecimentos para a NEXORA consultar nas próximas conversas.</p>
<form id="lessonForm">
<div class="field"><label for="question">O que a IA deve aprender?</label><input id="question" required maxlength="3000" placeholder="Ex.: Como funciona meu jogo"></div>
<div class="field"><label for="answer">Resposta ou explicação</label><textarea id="answer" required maxlength="12000" placeholder="Escreva o conhecimento..."></textarea></div>
<button class="primary">Salvar conhecimento</button>
</form><div id="lessons"></div><p class="status" id="trainingStatus"></p>
</section>
<section id="history" class="panel"><h2>Histórico recente</h2><div id="historyItems"></div></section>
<section id="myprojects" class="panel"><h2>Meus projetos</h2><p class="muted">Encontre e abra os projetos que você criou, como em um painel de projetos.</p><div class="projectSearch"><span>⌕</span><input id="projectSearchInput" type="search" placeholder="Buscar projeto pelo nome..." autocomplete="off" aria-label="Buscar projeto pelo nome"></div><p class="status" id="projectSearchStatus">Carregando seus projetos...</p><div id="projectItems"></div></section>
<section id="system" class="panel">
<h2>Sistema NEXORA</h2><p class="muted">Terminal administrativo protegido: comandos de diagnóstico permitidos, sem acesso livre ao sistema operacional.</p>
<div class="item"><strong>Status do servidor</strong><p id="systemStatus" class="status">Consultando...</p><button class="action" id="refreshSystem">Atualizar status</button></div>
<div class="item" style="background:#050505;border-color:#555"><label for="terminalCommand">NEXORA CORE — TERMINAL</label><div id="terminalOutput" role="log" aria-live="polite" style="min-height:110px;max-height:260px;overflow:auto;white-space:pre-wrap;color:#d7d7d7;background:#090909;padding:12px;border-radius:8px;margin:10px 0;font:13px monospace">Terminal pronto. Digite help para começar.</div><form id="terminalForm" style="display:flex;gap:8px"><input id="terminalCommand" autocomplete="off" maxlength="80" placeholder="Digite help..." required style="font-family:monospace"><button class="primary">Executar</button></form></div>
</section>
<section id="studio" class="panel">
<h2>Editor inteligente</h2>
<p class="muted">Peça mudanças em português. A NEXORA cria uma prévia visual, sem alterar o código do servidor.</p>
<form id="studioForm">
<div class="field"><label for="studioPrompt">O que você quer mudar?</label><textarea id="studioPrompt" maxlength="1200" required placeholder="Ex.: Deixe as abas mais bonitas e arrume o chat, com visual moderno preto e branco."></textarea></div>
<button class="primary" id="studioPreview">Criar prévia</button>
</form>
<p class="status" id="studioStatus">As mudanças só serão salvas quando você tocar em Aplicar.</p>
<div id="studioPreviewArea" class="item" style="display:none">
<strong>Prévia das alterações</strong>
<div id="studioMock" style="padding:14px;margin-top:12px;border:1px solid #555;border-radius:14px"></div>
<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
<button class="primary" id="studioApply">Aplicar alterações</button>
<button class="action" id="studioUndo">Desfazer última versão</button>
</div>
</div>
</section>
<section id="evolution" class="panel">
<h2>Evolução da NEXORA</h2>
<p class="muted">Peça melhorias em português. A IA identifica o que já consegue fazer e o que ainda precisa ser desenvolvido. Nenhuma alteração de código é publicada sem revisão e testes.</p>
<form id="evolutionForm">
<div class="field"><label for="evolutionRequest">O que você quer melhorar?</label><textarea id="evolutionRequest" maxlength="4000" required placeholder="Ex.: Melhore os gráficos, aumente o FPS e deixe os jogos mais completos."></textarea></div>
<button class="primary">Analisar melhoria</button>
</form>
<div id="evolutionResult" class="item" aria-live="polite">Aguardando seu pedido.</div>
</section>
</main>
<script>
const $=id=>document.getElementById(id);
let authMode='login';
function showApp(user){$('authPanel').style.display='none';$('menuToggle').style.display='flex';$('appNav').style.display='flex';$('appMain').style.display='block';$('accountBar').style.display='inline';$('accountEmail').textContent=user.email;$('status').textContent='Conta conectada';}
function closeNav(){$('appNav').classList.remove('open');$('navBackdrop').classList.remove('visible');$('menuToggle').setAttribute('aria-expanded','false');$('menuToggle').textContent='☰';}function showAuth(){closeNav();$('authPanel').style.display='block';$('menuToggle').style.display='none';$('appNav').style.display='none';$('appMain').style.display='none';$('accountBar').style.display='none';}
$('authToggle').addEventListener('click',()=>{authMode=authMode==='login'?'register':'login';$('authHeading').textContent=authMode==='login'?'Entrar na NEXORA':'Criar conta';$('authSubmit').textContent=authMode==='login'?'Entrar':'Criar conta';$('authToggle').textContent=authMode==='login'?'Criar conta':'Já tenho conta';$('authPassword').autocomplete=authMode==='login'?'current-password':'new-password';$('authStatus').textContent='';});
$('authForm').addEventListener('submit',async e=>{e.preventDefault();$('authSubmit').disabled=true;$('authStatus').textContent='Aguarde...';try{const d=await api('/auth/'+authMode,{method:'POST',body:JSON.stringify({email:$('authEmail').value,password:$('authPassword').value})});showApp(d.user);$('authPassword').value='';loadHistory();}catch(err){$('authStatus').textContent=err.message;}finally{$('authSubmit').disabled=false;}});
$('logoutButton').addEventListener('click',async()=>{try{await api('/auth/logout',{method:'POST'});}finally{showAuth();$('authStatus').textContent='Você saiu da sua conta.';}});
api('/auth/me').then(d=>showApp(d.user)).catch(showAuth);
function openNav(){$('appNav').classList.add('open');$('navBackdrop').classList.add('visible');$('menuToggle').setAttribute('aria-expanded','true');$('menuToggle').textContent='×';}function toggleNav(){if($('appNav').classList.contains('open'))closeNav();else openNav();}$('menuToggle').addEventListener('click',toggleNav);$('navBackdrop').addEventListener('click',closeNav);$('newChatButton').addEventListener('click',()=>{ $('messages').replaceChildren();bubble('Olá! Eu sou a NEXORA CORE. O que vamos criar hoje?','ai');$('message').value='';document.querySelectorAll('nav button[data-tab]').forEach(x=>x.classList.toggle('active',x.dataset.tab==='chat'));document.querySelectorAll('.panel').forEach(x=>x.classList.toggle('active',x.id==='chat'));closeNav();$('message').focus();});document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>{closeNav();
 document.querySelectorAll('nav button').forEach(x=>x.classList.toggle('active',x===b));
 document.querySelectorAll('.panel').forEach(x=>x.classList.toggle('active',x.id===b.dataset.tab));
 if(b.dataset.tab==='training'){loadLessons();loadLearningStatus();}if(b.dataset.tab==='history')loadHistory();if(b.dataset.tab==='myprojects')loadMyProjects();if(b.dataset.tab==='system')loadSystemStatus();if(b.dataset.tab==='studio')loadStudioConfig();
}));
async function api(url,options={}){const r=await fetch(url,{...options,credentials:'same-origin',headers:{'Content-Type':'application/json',...(options.headers||{})}});const d=await r.json();if(!r.ok)throw Error(d.detail||'Erro na solicitação');return d}
function bubble(text,kind){const d=document.createElement('div');d.className='msg '+kind;d.textContent=text;$('messages').appendChild(d);d.scrollIntoView({block:'nearest'});return d}
function addFeedbackControls(container, question, answer){
 const area=document.createElement('div');area.style.cssText='display:flex;gap:8px;flex-wrap:wrap;margin-top:8px';
 const good=document.createElement('button');good.className='action';good.type='button';good.textContent='👍 Boa resposta';
 const bad=document.createElement('button');bad.className='action';bad.type='button';bad.textContent='👎 Corrigir';
 const correction=document.createElement('textarea');correction.placeholder='Explique o que a NEXORA deveria ter respondido...';correction.maxLength=12000;correction.style.display='none';
 const save=document.createElement('button');save.className='primary';save.type='button';save.textContent='Enviar correção';save.style.display='none';
 const status=document.createElement('small');status.className='status';
 good.onclick=async()=>{good.disabled=true;try{const r=await api('/learning/feedback',{method:'POST',body:JSON.stringify({question,answer,rating:'good'})});status.textContent=r.message;bad.disabled=true}catch(e){status.textContent=e.message;good.disabled=false}};
 bad.onclick=()=>{correction.style.display='block';save.style.display='inline-block';correction.focus()};
 save.onclick=async()=>{save.disabled=true;try{const r=await api('/learning/feedback',{method:'POST',body:JSON.stringify({question,answer,rating:'bad',correction:correction.value})});status.textContent=r.message;good.disabled=true;bad.disabled=true;correction.disabled=true}catch(e){status.textContent=e.message;save.disabled=false}};
 area.append(good,bad,correction,save,status);container.append(area);
}

$('message').addEventListener('focus',()=>setTimeout(()=>$('chatForm').scrollIntoView({block:'nearest',behavior:'smooth'}),250));
function updateKeyboardInset(){const viewport=window.visualViewport;const inset=viewport?Math.max(0,window.innerHeight-viewport.height-viewport.offsetTop):0;document.documentElement.style.setProperty('--keyboard-inset',inset+'px');}
if(window.visualViewport){window.visualViewport.addEventListener('resize',updateKeyboardInset);window.visualViewport.addEventListener('scroll',updateKeyboardInset);updateKeyboardInset();}

$('chatForm').addEventListener('submit',async e=>{
 e.preventDefault();const value=$('message').value.trim();if(!value)return;
 bubble(value,'user');$('message').value='';$('send').disabled=true;$('send').textContent='...';$('chatStatus').textContent='NEXORA está pensando...';
 const pending=bubble('Analisando o pedido e preparando a resposta/projeto...','ai');
 try{const d=await api('/chat',{method:'POST',body:JSON.stringify({message:value})});pending.textContent=d.answer;if(d.project){if(d.project.preview_url){const preview=document.createElement('a');preview.href=d.project.preview_url;preview.target='_blank';preview.rel='noopener';preview.textContent='▶ ABRIR PRÉVIA JOGÁVEL';preview.style.display='block';preview.style.color='white';preview.style.padding='12px 0';preview.style.fontWeight='bold';pending.append(document.createElement('br'),preview)}const link=document.createElement('a');link.href=d.project.download_url;link.textContent='⬇ Baixar projeto completo (.zip)';link.style.display='block';link.style.color='white';link.style.padding='12px 0';link.style.fontWeight='bold';pending.append(link);if(d.project.type==='game'){const build=document.createElement('button');build.className='primary';build.type='button';build.textContent='GERAR APK ANDROID';build.style.display='block';build.style.marginTop='8px';build.onclick=async()=>{build.disabled=true;build.textContent='Enviando para compilar...';try{const result=await api(d.project.apk_url,{method:'POST'});const actions=document.createElement('a');actions.href=result.actions_url;actions.target='_blank';actions.rel='noopener';actions.textContent='Abrir compilação e baixar APK quando terminar';actions.style.display='block';actions.style.color='white';actions.style.padding='12px 0';pending.append(actions);build.textContent='Compilação iniciada';}catch(err){build.textContent='Tentar gerar APK novamente';const note=document.createElement('p');note.textContent=err.message;pending.append(note);}finally{build.disabled=false;}};pending.append(build)}}addFeedbackControls(pending,value,d.answer);$('chatStatus').textContent=d.project?'Projeto criado. Confira o arquivo para continuar.':'Resposta concluída.'}
 catch(err){pending.textContent=err.message;$('chatStatus').textContent='Não foi possível concluir.'}
 finally{$('send').disabled=false;$('send').textContent='Enviar';pending.scrollIntoView({block:'nearest',behavior:'smooth'});}
});
$('lessonForm').addEventListener('submit',async e=>{
 e.preventDefault();$('trainingStatus').textContent='Salvando...';
 try{await api('/training/add',{method:'POST',body:JSON.stringify({question:$('question').value,answer:$('answer').value})});$('lessonForm').reset();$('trainingStatus').textContent='Conhecimento salvo!';loadLessons()}
 catch(err){$('trainingStatus').textContent=err.message}
});
async function loadLearningStatus(){
 try{const d=await api('/learning/status');$('learningStats').textContent='Feedbacks: '+d.feedback_total+' · Correções aprendidas: '+d.corrections_learned+' · Conhecimentos: '+d.knowledge_total;$('learningCorrections').replaceChildren();d.recent_corrections.forEach(item=>{const el=document.createElement('div');el.className='item';const q=document.createElement('strong');q.textContent='Pedido: '+item.question;const p=document.createElement('p');p.textContent='Correção: '+item.correction;el.append(q,p);$('learningCorrections').append(el)})}
 catch(e){$('learningStats').textContent=e.message}
}
async function loadLessons(){try{const d=await api('/training/knowledge');$('lessons').replaceChildren();d.knowledge.forEach(x=>{const el=document.createElement('div');el.className='item';const t=document.createElement('strong');t.textContent=x.question;const p=document.createElement('p');p.textContent=x.answer;const btn=document.createElement('button');btn.className='action';btn.textContent='Excluir';btn.onclick=async()=>{if(confirm('Excluir este conhecimento?')){await api('/training/knowledge/'+x.id,{method:'DELETE'});loadLessons()}};el.append(t,p,btn);$('lessons').append(el)})}catch(e){$('trainingStatus').textContent=e.message}}
$('gameForm').addEventListener('submit',async e=>{
 e.preventDefault();$('gameCreate').disabled=true;$('gameStatus').textContent='Criando projeto 3D...';$('gameResult').replaceChildren();
 try{const d=await api('/games/create',{method:'POST',body:JSON.stringify({title:$('gameTitle').value,genre:$('gameGenre').value,description:$('gameDescription').value})});$('gameStatus').textContent='Projeto criado: '+d.game;
 const link=document.createElement('a');link.href=d.download_url;link.textContent='Baixar projeto Godot (.zip)';link.style.display='inline-block';link.style.padding='12px';link.style.color='white';$('gameResult').append(link);
 const build=document.createElement('button');build.className='primary';build.textContent='Gerar APK Android';build.style.display='block';build.style.marginTop='12px';build.onclick=async()=>{build.disabled=true;build.textContent='Enviando para compilar...';try{const result=await api('/games/build-apk/'+encodeURIComponent(d.game),{method:'POST'});$('gameStatus').textContent=result.message;const actions=document.createElement('a');actions.href=result.actions_url;actions.textContent='Abrir compilação e baixar APK';actions.style.display='block';actions.style.marginTop='10px';actions.style.color='white';$('gameResult').append(actions)}catch(err){$('gameStatus').textContent=err.message}finally{build.disabled=false;build.textContent='Gerar APK Android'}};$('gameResult').append(build);
 }catch(err){$('gameStatus').textContent=err.message}finally{$('gameCreate').disabled=false}
});
$('evolutionForm').addEventListener('submit',async e=>{
 e.preventDefault();const box=$('evolutionResult');box.textContent='Analisando capacidades e limitações...';
 try{const d=await api('/evolution/assess',{method:'POST',body:JSON.stringify({request:$('evolutionRequest').value})});
 box.replaceChildren();
 const add=(heading,items)=>{const h=document.createElement('strong');h.textContent=heading;box.append(h);const ul=document.createElement('ul');(items.length?items:['Nenhum item identificado']).forEach(v=>{const li=document.createElement('li');li.textContent=v;ul.append(li)});box.append(ul)};
 add('O que já existe',d.supported_now);add('O que ainda falta',d.missing_capabilities);add('Melhorias seguras previstas',d.safe_actions);
 const note=document.createElement('p');note.className='status';note.textContent=d.honest_status;box.append(note);
 }catch(err){box.textContent=err.message}
});
let studioDraft=null;
let studioCurrent=null;
function applyGlobalTheme(theme){
 let style=document.getElementById('nexoraUserTheme');
 if(!style){style=document.createElement('style');style.id='nexoraUserTheme';document.head.append(style)}
 const radius=theme.radius+'px';
 style.textContent=':root{--nexora-accent:'+theme.accent+';--nexora-surface:'+theme.surface+';--nexora-bg:'+theme.background+'} body{background:var(--nexora-bg)} header{background:var(--nexora-bg);border-color:'+theme.surface+'} nav button{border-radius:'+(theme.tabs_style==='pills'?radius:'4px 4px 0 0')+';background:'+theme.surface+';color:'+theme.accent+';border-color:'+theme.surface+'} nav button.active{background:'+theme.accent+';color:'+theme.background+'} .msg.ai,.item{background:'+theme.surface+';border-color:'+theme.surface+';border-radius:'+(theme.chat_style==='square'?'6px':radius)+'} .msg.user{border-radius:'+(theme.chat_style==='square'?'6px':radius)+'} input,textarea{border-radius:'+radius+'}';
}
function showStudioTheme(theme){
 const mock=$('studioMock');
 mock.style.background=theme.background;mock.style.color=theme.accent;
 mock.style.borderRadius=theme.radius+'px';
 mock.innerHTML='';
 const tabs=document.createElement('div');
 tabs.style.display='flex';tabs.style.gap='8px';tabs.style.marginBottom='12px';
 ['Chat IA','Criar jogos','Training Lab','Sistema'].forEach(label=>{
  const chip=document.createElement('span');chip.textContent=label;
  chip.style.cssText='padding:9px 12px;border-radius:'+theme.radius+'px;background:'+theme.surface+';color:'+theme.accent+';font-size:12px';
  if(theme.tabs_style==='underline')chip.style.borderBottom='2px solid '+theme.accent;
  tabs.append(chip);
 });
 const bubble=document.createElement('div');bubble.textContent='Olá! Vamos criar algo incrível?';
 bubble.style.cssText='padding:14px;background:'+theme.surface+';border-radius:'+(theme.chat_style==='square'?'6px':theme.radius+'px')+';margin-bottom:8px';
 const user=document.createElement('div');user.textContent='Deixe o nosso app mais bonito.';
 user.style.cssText='padding:12px;background:'+theme.surface+';border-radius:'+(theme.chat_style==='square'?'6px':theme.radius+'px')+';text-align:right;margin-left:18%';
 mock.append(tabs,bubble,user);
}
async function loadStudioConfig(){
 try{const d=await api('/studio/config');studioCurrent=d.theme;showStudioTheme(studioCurrent);applyGlobalTheme(studioCurrent)}
 catch(e){$('studioStatus').textContent=e.message}
}
$('studioForm').addEventListener('submit',async e=>{
 e.preventDefault();$('studioPreview').disabled=true;$('studioStatus').textContent='A NEXORA está preparando sua prévia...';
 try{const d=await api('/studio/preview',{method:'POST',body:JSON.stringify({instruction:$('studioPrompt').value})});studioDraft=d.theme;showStudioTheme(studioDraft);$('studioPreviewArea').style.display='block';$('studioStatus').textContent=d.message}
 catch(err){$('studioStatus').textContent=err.message}
 finally{$('studioPreview').disabled=false}
});
$('studioApply').addEventListener('click',async()=>{
 if(!studioDraft)return;$('studioApply').disabled=true;
 try{const d=await api('/studio/apply',{method:'POST',body:JSON.stringify({theme:studioDraft})});studioCurrent=d.theme;studioDraft=null;showStudioTheme(studioCurrent);applyGlobalTheme(studioCurrent);$('studioStatus').textContent=d.message}
 catch(e){$('studioStatus').textContent=e.message}
 finally{$('studioApply').disabled=false}
});
$('studioUndo').addEventListener('click',async()=>{
 $('studioUndo').disabled=true;
 try{const d=await api('/studio/undo',{method:'POST'});studioCurrent=d.theme;studioDraft=null;showStudioTheme(studioCurrent);applyGlobalTheme(studioCurrent);$('studioStatus').textContent=d.message}
 catch(e){$('studioStatus').textContent=e.message}
 finally{$('studioUndo').disabled=false}
});
async function loadSystemStatus(){
 try{const d=await api('/system/status');$('systemStatus').textContent='Online · versão '+d.version+' · Gemini '+(d.gemini_configured?'conectado':'não configurado')+' · ativo há '+d.uptime_seconds+'s'}
 catch(e){$('systemStatus').textContent='Não foi possível consultar: '+e.message}
}
$('refreshSystem').addEventListener('click',loadSystemStatus);
$('terminalForm').addEventListener('submit',async e=>{
 e.preventDefault();const command=$('terminalCommand').value.trim();if(!command)return;
 const out=$('terminalOutput');out.textContent+='\\n> '+command+'\\n';$('terminalCommand').value='';
 try{const d=await api('/system/terminal',{method:'POST',body:JSON.stringify({command})});out.textContent+=d.output+'\\n'}
 catch(err){out.textContent+='Erro: '+err.message+'\\n'}
 out.scrollTop=out.scrollHeight;
});
let nexoraProjects=[];
function renderMyProjects(){
 const q=($('projectSearchInput')?.value||'').trim().toLocaleLowerCase('pt-BR');
 const filtered=nexoraProjects.filter(x=>(x.name+' '+x.project_type).toLocaleLowerCase('pt-BR').includes(q));
 $('projectItems').replaceChildren();
 $('projectSearchStatus').textContent=filtered.length+' de '+nexoraProjects.length+' projeto(s)';
 if(!filtered.length){$('projectItems').textContent=q?'Nenhum projeto encontrado com esse nome.':'Você ainda não criou projetos. Peça no Chat IA para criar seu primeiro projeto.';return;}
 filtered.forEach(x=>{
  const el=document.createElement('article');el.className='item projectCard';
  const title=document.createElement('strong');title.textContent=x.name;
  const type=document.createElement('p');type.className='muted';type.textContent=x.project_type;
  const date=document.createElement('small');date.textContent='Criado em '+new Date(x.created_at).toLocaleString('pt-BR');
  const actions=document.createElement('div');actions.className='projectActions';
  const link=document.createElement('a');link.href=x.download_url;link.textContent='Abrir / baixar projeto';link.className='projectOpen';link.setAttribute('aria-label','Abrir ou baixar '+x.name);
  actions.append(link);el.append(title,type,date,actions);$('projectItems').append(el);
 });
}
$('projectSearchInput').addEventListener('input',renderMyProjects);
async function loadMyProjects(){try{const d=await api('/my-projects');nexoraProjects=d.projects||[];renderMyProjects()}catch(e){$('projectSearchStatus').textContent='Não foi possível carregar os projetos: '+e.message}}
async function loadHistory(){try{const d=await api('/history');$('historyItems').replaceChildren();d.history.forEach(x=>{const el=document.createElement('div');el.className='item';const q=document.createElement('strong');q.textContent='Você: '+x.question;const a=document.createElement('p');a.textContent='NEXORA: '+x.answer;el.append(q,a);$('historyItems').append(el)})}catch(e){$('historyItems').textContent=e.message}}
api('/health').then(d=>$('status').textContent=d.gemini_configured?'Online':'Online · configure a chave Gemini').catch(()=>$('status').textContent='Verifique o servidor');
</script>
</body></html>"""