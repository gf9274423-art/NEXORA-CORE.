import os
import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Use an isolated database so tests never touch a developer's real data.
_TEST_DB = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
_TEST_DB.close()
os.environ["NEXORA_DB_PATH"] = _TEST_DB.name
os.environ.pop("GEMINI_API_KEY", None)

from fastapi.testclient import TestClient
import main


def setup_function():
    main.init_db()
    main.API_KEY = ""


def test_health_reports_service_and_missing_gemini():
    response = TestClient(main.app).get("/health")
    assert response.status_code == 200
    assert response.json()["name"] == "NEXORA CORE"
    assert response.json()["gemini_configured"] is False


def test_training_lesson_can_be_created_listed_and_deleted():
    client = TestClient(main.app)
    client.post('/auth/register', json={'email': 'lab@nexora.dev', 'password': 'senha-lab-123'})
    created = client.post(
        "/training/add",
        json={"question": "Como criar um jogo?", "answer": "Comece pelo protótipo."},
    )
    assert created.status_code == 200
    lesson_id = created.json()["id"]

    listed = client.get("/training/knowledge")
    assert listed.status_code == 200
    assert any(item["id"] == lesson_id for item in listed.json()["knowledge"])

    deleted = client.delete(f"/training/knowledge/{lesson_id}")
    assert deleted.status_code == 200
    assert not any(
        item["id"] == lesson_id
        for item in client.get("/training/knowledge").json()["knowledge"]
    )


def test_chat_requires_login_then_explains_missing_gemini_key():
    client = TestClient(main.app)
    anonymous = client.post('/chat', json={'message': 'Olá'})
    assert anonymous.status_code == 401
    registered = client.post('/auth/register', json={'email': 'teste@nexora.dev', 'password': 'senha-forte-123'})
    assert registered.status_code == 200
    response = client.post('/chat', json={'message': 'Olá'})
    assert response.status_code == 503
    assert 'GEMINI_API_KEY' in response.json()['detail']

def test_account_registration_login_and_personal_history():
    client = TestClient(main.app)
    created = client.post('/auth/register', json={'email': 'conta@nexora.dev', 'password': 'senha-segura-123'})
    assert created.status_code == 200
    assert client.get('/auth/me').json()['user']['email'] == 'conta@nexora.dev'
    assert client.get('/history').status_code == 200
    client.post('/auth/logout')
    assert client.get('/history').status_code == 401
    logged = client.post('/auth/login', json={'email': 'conta@nexora.dev', 'password': 'senha-segura-123'})
    assert logged.status_code == 200
    assert client.get('/auth/me').status_code == 200

def test_account_rejects_short_password_and_duplicate_email():
    client = TestClient(main.app)
    assert client.post('/auth/register', json={'email': 'novo@nexora.dev', 'password': '123'}).status_code == 422
    assert client.post('/auth/register', json={'email': 'dup@nexora.dev', 'password': 'senha-segura-123'}).status_code == 200
    assert client.post('/auth/register', json={'email': 'DUP@nexora.dev', 'password': 'senha-segura-123'}).status_code == 409
def test_empty_chat_message_is_rejected():
    response = TestClient(main.app).post("/chat", json={"message": ""})
    assert response.status_code == 422

def test_game_generator_creates_downloadable_godot_project(monkeypatch, tmp_path):
    import nexora_games

    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    client = TestClient(main.app)
    client.post('/auth/register', json={'email': 'game@nexora.dev', 'password': 'senha-game-123'})
    response = client.post(
        "/games/create",
        json={
            "title": "Aventura Teste",
            "genre": "aventura",
            "description": "Um jogo 3D de exploração em uma ilha misteriosa."
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["engine"] == "Godot 4"
    assert (tmp_path / "aventura_teste.zip").is_file()

    download = client.get(payload["download_url"])
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"

def test_apk_build_reports_missing_cloud_configuration(monkeypatch):
    client = TestClient(main.app)
    client.post('/auth/register', json={'email': 'apk@nexora.dev', 'password': 'senha-apk-123'})
    monkeypatch.delenv("NEXORA_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("NEXORA_GITHUB_REPO", raising=False)
    created = client.post('/games/create', json={'title': 'APK Teste', 'genre': 'aventura', 'description': 'Teste de compilação Android'})
    assert created.status_code == 200
    response = client.post('/games/build-apk/' + created.json()['game'])
    assert response.status_code == 503
    assert "NEXORA_GITHUB_TOKEN" in response.json()["detail"]

def test_learning_feedback_is_saved_privately_to_account():
    client = TestClient(main.app)
    client.post('/auth/register', json={'email': 'aprendizado@nexora.dev', 'password': 'senha-aprender-123'})
    saved = client.post('/learning/feedback', json={'question': 'Faça um carro', 'answer': 'Resposta errada', 'rating': 'bad', 'correction': 'Precisa criar um veículo controlável.'})
    assert saved.status_code == 200
    status = client.get('/learning/status').json()
    assert status['feedback_total'] == 1
    assert status['corrections_learned'] == 1
    lessons = client.get('/training/knowledge').json()['knowledge']
    assert len(lessons) == 1
    assert 'veículo controlável' in lessons[0]['answer']

def test_training_lab_requires_login():
    client = TestClient(main.app)
    assert client.get('/training/knowledge').status_code == 401
    assert client.get('/learning/status').status_code == 401

def test_training_and_projects_are_isolated_between_accounts(monkeypatch, tmp_path):
    import nexora_games
    monkeypatch.setattr(nexora_games, 'GAMES_DIR', tmp_path)
    first = TestClient(main.app)
    second = TestClient(main.app)
    first.post('/auth/register', json={'email': 'primeiro@nexora.dev', 'password': 'senha-primeiro-123'})
    second.post('/auth/register', json={'email': 'segundo@nexora.dev', 'password': 'senha-segundo-123'})
    first.post('/training/add', json={'question': 'Meu sistema', 'answer': 'Minha correção privada'})
    created = first.post('/games/create', json={'title': 'Meu Jogo Privado', 'genre': 'aventura', 'description': 'Projeto privado de teste'})
    assert created.status_code == 200
    assert len(first.get('/my-projects').json()['projects']) == 1
    assert second.get('/my-projects').json()['projects'] == []
    assert second.get('/training/knowledge').json()['knowledge'] == []
    assert second.get('/games/download/' + created.json()['game']).status_code == 404

def test_web_project_route_saves_private_project_and_download(monkeypatch, tmp_path):
    import nexora_projects
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    first = TestClient(main.app)
    second = TestClient(main.app)
    first.post('/auth/register', json={'email': 'site1@nexora.dev', 'password': 'senha-site-123'})
    second.post('/auth/register', json={'email': 'site2@nexora.dev', 'password': 'senha-site-456'})
    created = first.post('/projects/create', json={
        'title': 'Anime Teste',
        'description': 'Crie um site para ver anime com busca e catálogo',
        'kind': 'site'
    })
    assert created.status_code == 200
    payload = created.json()
    assert payload['template'] == 'anime'
    assert first.get(payload['preview_url']).status_code == 200
    assert 'CATÁLOGO DE ANIME' in first.get(payload['preview_url']).text
    assert first.get(payload['download_url']).status_code == 200
    assert second.get(payload['download_url']).status_code == 404
    assert second.get(payload['preview_url']).status_code == 404


def test_web_project_download_requires_login(monkeypatch, tmp_path):
    import nexora_projects
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    created = nexora_projects.create_web_project(nexora_projects.WebProjectRequest(
        title='Privado', description='Um site privado de demonstração', kind='site'))
    response = TestClient(main.app).get(created['download_url'])
    assert response.status_code == 401

def test_positive_feedback_is_counted_as_learning_example():
    client = TestClient(main.app)
    client.post('/auth/register', json={'email': 'positivo@nexora.dev', 'password': 'senha-positiva-123'})
    saved = client.post('/learning/feedback', json={
        'question': 'Crie uma página de tarefas',
        'answer': 'A página tem cadastro e conclusão de tarefas.',
        'rating': 'good',
        'correction': ''
    })
    assert saved.status_code == 200
    status = client.get('/learning/status').json()
    assert status['positive_examples'] == 1


def test_recent_conversation_context_is_formatted_in_chronological_order():
    rows = [
        {"question": "Segunda pergunta", "answer": "Segunda resposta"},
        {"question": "Primeira pergunta", "answer": "Primeira resposta"},
    ]
    context = main.format_recent_history(rows)
    assert context.index("Primeira pergunta") < context.index("Segunda pergunta")
    assert "NEXORA: Primeira resposta" in context


def test_game_preview_is_generated_with_mobile_controls(tmp_path, monkeypatch):
    import nexora_games
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    data = nexora_games.GameRequest(title="Prévia Mobile", genre="aventura", description="Jogo de exploração para celular")
    result = nexora_games.create_game(data)
    preview = (tmp_path / result["game"] / "preview.html").read_text(encoding="utf-8")
    assert result["preview_url"].endswith(result["game"])
    assert "pointermove" in preview
    assert "touch-action:none" in preview
    assert "OBJETIVO CONCLUÍDO!" in preview



def test_multiplayer_world_save_requires_host_token_and_persists_snapshot():
    client = TestClient(main.app)
    created = client.post("/multiplayer/rooms")
    assert created.status_code == 200
    room = created.json()
    code = room["room_code"]
    player_id = room["player_id"]
    token = room["host_token"]
    snapshot = {"schema_version": 2, "inventory": {"madeira": 12}, "day_clock": 123.5}

    denied = client.post(
        f"/multiplayer/rooms/{code}/world",
        json={"player_id": player_id, "host_token": "x" * 24, "world_data": snapshot},
    )
    assert denied.status_code == 403

    saved = client.post(
        f"/multiplayer/rooms/{code}/world",
        json={"player_id": player_id, "host_token": token, "world_data": snapshot},
    )
    assert saved.status_code == 200
    assert saved.json()["saved"] is True

    loaded = client.get(f"/multiplayer/rooms/{code}/world", params={"player_id": player_id})
    assert loaded.status_code == 200
    assert loaded.json()["world_data"] == snapshot


def test_multiplayer_guest_cannot_save_or_pause_host_world():
    client = TestClient(main.app)
    created = client.post("/multiplayer/rooms")
    room = created.json()
    joined = client.post(f"/multiplayer/rooms/{room['room_code']}/join")
    assert joined.status_code == 200

    guest_save = client.post(
        f"/multiplayer/rooms/{room['room_code']}/world",
        json={"player_id": joined.json()["player_id"], "host_token": room["host_token"], "world_data": {"bad": True}},
    )
    assert guest_save.status_code == 403

    guest_pause = client.post(
        f"/multiplayer/rooms/{room['room_code']}/close",
        json={"host_player_id": joined.json()["player_id"], "host_token": room["host_token"]},
    )
    assert guest_pause.status_code == 403

    host_pause_without_token = client.post(
        f"/multiplayer/rooms/{room['room_code']}/close",
        json={"host_player_id": room["player_id"]},
    )
    assert host_pause_without_token.status_code == 422
