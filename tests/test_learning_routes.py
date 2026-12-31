from fastapi.testclient import TestClient

import main
import nexora_accounts


def _client_for_tmp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "nexora-test.sqlite3"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(nexora_accounts, "DB_PATH", db_path)
    nexora_accounts.init_accounts()
    main.init_db()
    return TestClient(main.app)


def _register(client, email):
    response = client.post("/auth/register", json={"email": email, "password": "SenhaSegura123"})
    assert response.status_code == 200
    return response


def test_learning_feedback_is_saved_and_counted_per_account(monkeypatch, tmp_path):
    client = _client_for_tmp_db(monkeypatch, tmp_path)
    _register(client, "alfa@example.com")

    feedback = client.post("/learning/feedback", json={
        "question": "Como criar um jogo?",
        "answer": "Resposta incompleta",
        "rating": "bad",
        "correction": "Explique em etapas e gere os arquivos do projeto."
    })
    assert feedback.status_code == 200
    status = client.get("/learning/status").json()
    assert status["feedback_total"] == 1
    assert status["corrections_learned"] == 1
    assert status["knowledge_total"] == 1
    assert status["recent_corrections"][0]["correction"] == "Explique em etapas e gere os arquivos do projeto."

    _register(client, "beta@example.com")
    other_status = client.get("/learning/status").json()
    assert other_status["feedback_total"] == 0
    assert other_status["corrections_learned"] == 0
    assert other_status["knowledge_total"] == 0


def test_learning_rejects_empty_correction_and_requires_login(monkeypatch, tmp_path):
    client = _client_for_tmp_db(monkeypatch, tmp_path)
    unauthorized = client.get("/learning/status")
    assert unauthorized.status_code == 401

    _register(client, "alfa@example.com")
    invalid = client.post("/learning/feedback", json={
        "question": "Pergunta", "answer": "Resposta", "rating": "bad", "correction": " "
    })
    assert invalid.status_code == 422


def test_training_knowledge_can_be_added_listed_and_deleted(monkeypatch, tmp_path):
    client = _client_for_tmp_db(monkeypatch, tmp_path)
    _register(client, "alfa@example.com")

    added = client.post("/training/add", json={
        "question": "Como o usuário prefere projetos?",
        "answer": "Entregar um projeto completo, sem fragmentos."
    })
    assert added.status_code == 200
    lesson_id = added.json()["id"]
    listed = client.get("/training/knowledge").json()["knowledge"]
    assert len(listed) == 1
    assert listed[0]["id"] == lesson_id

    deleted = client.delete(f"/training/knowledge/{lesson_id}")
    assert deleted.status_code == 200
    assert client.get("/training/knowledge").json()["knowledge"] == []


def test_chat_prompt_uses_only_current_account_approved_corrections(monkeypatch, tmp_path):
    client = _client_for_tmp_db(monkeypatch, tmp_path)
    _register(client, "alfa@example.com")
    client.post("/learning/feedback", json={
        "question": "Criar projeto",
        "answer": "Resposta antiga",
        "rating": "bad",
        "correction": "Sempre entregar arquivos completos e explicar como testar."
    })

    captured = {}

    class FakeModels:
        def generate_content(self, model, contents):
            captured["prompt"] = contents
            class Result:
                text = "Resposta de teste."
            return Result()

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    class FakeGenAI:
        Client = FakeClient

    monkeypatch.setattr(main, "API_KEY", "fake-test-key")
    monkeypatch.setattr(main, "genai", FakeGenAI)
    response = client.post("/chat", json={"message": "Como faço um projeto?"})
    assert response.status_code == 200
    assert "Sempre entregar arquivos completos e explicar como testar." in captured["prompt"]
    assert "CORREÇÕES APROVADAS" in captured["prompt"]
