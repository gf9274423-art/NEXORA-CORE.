import zipfile
import pytest
from pydantic import ValidationError

import nexora_games
import nexora_projects
from nexora_evolution import apply_safe_profile, assess_upgrade
from nexora_games import GameRequest


def test_genre_selector_values_are_validated():
    assert GameRequest(title="Corrida", description="Jogo de corrida", genre="corrida").genre == "corrida"
    with pytest.raises(ValidationError):
        GameRequest(title="Teste", description="Jogo de teste", genre="inventado")


def test_fps_request_applies_safe_mobile_profile():
    design = apply_safe_profile("Aumente o FPS e otimize para celular fraco", {"obstacles": 18})
    assert design["performance_profile"] == "performance"
    assert design["shadows"] is False
    assert design["obstacles"] <= 10


def test_upgrade_assessment_reports_missing_realism_features():
    result = assess_upgrade("Quero gráficos ultra realistas e multiplayer")
    assert "Modelos 3D profissionais" in result["missing_capabilities"]
    assert "Servidor multiplayer" in result["missing_capabilities"]
    assert result["automatic_code_changes"] is False


def test_web_project_creates_downloadable_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    data = nexora_projects.WebProjectRequest(title="Meu Site", description="Um site de teste", kind="site")
    result = nexora_projects.create_web_project(data)
    archive = tmp_path / "meu_site.zip"
    assert result["success"] is True
    assert archive.is_file()
    with zipfile.ZipFile(archive) as bundle:
        assert "index.html" in bundle.namelist()
        assert "README.md" in bundle.namelist()


def test_game_project_creates_zip_without_provider_key(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    data = GameRequest(title="Corrida Teste", description="Jogo de corrida simples", genre="corrida")
    result = nexora_games.create_game(data)
    assert result["success"] is True
    assert (tmp_path / "corrida_teste.zip").is_file()
    assert result["genre"] == "corrida"

def test_game_contains_collectible_goal_and_victory_condition(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, 'GAMES_DIR', tmp_path)
    monkeypatch.setenv('GEMINI_API_KEY', '')
    result = nexora_games.create_game(GameRequest(title='Ilha Jogável', description='Explore uma ilha e encontre itens', genre='aventura'))
    main_script = (tmp_path / result['game'] / 'scripts' / 'main.gd').read_text(encoding='utf-8')
    assert 'Area3D.new()' in main_script
    assert 'Cristais: %d/5' in main_script
    assert 'OBJETIVO CONCLUÍDO!' in main_script
    assert 'Coleta de 5 cristais com colisão e condição de vitória' in result['design']['implemented_features']
