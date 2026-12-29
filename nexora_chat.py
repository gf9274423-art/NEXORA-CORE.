import json
import uuid
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent
CHAT_DIR = BASE_DIR / "nexora_chat_data"


def load_json(path, default):
    if not path.exists():
        return default

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def save_json(path, data):
    CHAT_DIR.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    temporary.replace(path)


def create_chat():
    chat_id = str(uuid.uuid4())
    path = CHAT_DIR / f"{chat_id}.json"

    data = {
        "id": chat_id,
        "criado_em": datetime.now().isoformat(),
        "mensagens": [],
        "etapas": []
    }

    save_json(path, data)
    return data


def get_chat(chat_id):
    path = CHAT_DIR / f"{chat_id}.json"
    return load_json(path, None)


def add_message(chat_id, role, content):
    path = CHAT_DIR / f"{chat_id}.json"
    data = load_json(path, None)

    if data is None:
        raise ValueError("Conversa não encontrada.")

    data["mensagens"].append({
        "id": str(uuid.uuid4()),
        "tipo": str(role),
        "conteudo": str(content),
        "data": datetime.now().isoformat()
    })

    save_json(path, data)
    return data


def start_progress(chat_id, steps):
    path = CHAT_DIR / f"{chat_id}.json"
    data = load_json(path, None)

    if data is None:
        raise ValueError("Conversa não encontrada.")

    data["etapas"] = [
        {
            "nome": str(step),
            "status": "pendente"
        }
        for step in steps
    ]

    save_json(path, data)
    return data["etapas"]


def update_progress(chat_id, step_index, status):
    path = CHAT_DIR / f"{chat_id}.json"
    data = load_json(path, None)

    if data is None:
        raise ValueError("Conversa não encontrada.")

    if step_index < 0 or step_index >= len(data["etapas"]):
        raise IndexError("Etapa inválida.")

    allowed = ["pendente", "fazendo", "concluida", "erro"]

    if status not in allowed:
        raise ValueError("Status inválido.")

    data["etapas"][step_index]["status"] = status
    save_json(path, data)

    return data["etapas"]


def list_chats():
    if not CHAT_DIR.exists():
        return []

    result = []

    for path in CHAT_DIR.glob("*.json"):
        data = load_json(path, None)

        if data:
            result.append({
                "id": data["id"],
                "criado_em": data["criado_em"],
                "mensagens": len(data["mensagens"])
            })

    return result


def status():
    return {
        "sistema": "NEXORA CHAT",
        "status": "Online",
        "historico": True,
        "acompanhamento_de_progresso": True,
        "etapas_de_criacao": True
    }
