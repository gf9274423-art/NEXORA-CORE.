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


def test_chat_explains_that_gemini_key_is_required():
    response = TestClient(main.app).post("/chat", json={"message": "Olá"})
    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


def test_empty_chat_message_is_rejected():
    response = TestClient(main.app).post("/chat", json={"message": ""})
    assert response.status_code == 422

def test_game_generator_creates_downloadable_godot_project(monkeypatch, tmp_path):
    import nexora_games

    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    response = TestClient(main.app).post(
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

    download = TestClient(main.app).get(payload["download_url"])
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"

def test_apk_build_reports_missing_cloud_configuration(monkeypatch):
    monkeypatch.delenv("NEXORA_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("NEXORA_GITHUB_REPO", raising=False)
    response = TestClient(main.app).post("/games/build-apk/projeto-inexistente")
    assert response.status_code == 503
    assert "NEXORA_GITHUB_TOKEN" in response.json()["detail"]
