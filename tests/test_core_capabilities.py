import pytest

from nexora_evolution import apply_safe_profile, assess_upgrade
from nexora_projects import detect_template, safe_slug, build_page, suggest_project_title
from nexora_games import GameRequest, make_design


def test_learning_assessment_reports_realistic_gaps():
    result = assess_upgrade("Quero gráficos realistas e melhor desempenho")
    assert "Biblioteca de modelos 3D profissionais e licenciados" in result["missing_capabilities"]
    assert result["automatic_code_changes"] is False
    assert result["approval_required_for_code_changes"] is True


def test_safe_mobile_profile_limits_scene_cost():
    design = {"obstacles": 18}
    result = apply_safe_profile("otimizar para celular fraco", design)
    assert result["performance_profile"] == "performance"
    assert result["quality_profile"] == "mobile_optimized"
    assert result["shadows"] is False
    assert result["obstacles"] == 10
    assert result["target_fps"] == 60


def test_web_template_detection_and_slug():
    assert detect_template("Quero uma loja com carrinho") == "store"
    assert safe_slug("Meu Projeto! 3D") == "meu_projeto_3d"
    assert suggest_project_title("Quero um blog de notícias", "site") == "Blog NEXORA"


def test_web_page_builder_returns_complete_html_and_feature_list():
    html, features, files = build_page("Meu Site", "Um site de apresentação", "site", "landing")
    assert "<!doctype html>" in html.lower()
    assert "Meu Site" in html
    assert isinstance(features, list)
    assert "index.html" in files


@pytest.mark.parametrize("genre", [
    "corrida", "mundo aberto", "rpg", "tiro", "terror", "sobrevivência",
    "aventura", "simulador", "estratégia", "plataforma", "esportes", "puzzle"
])
def test_game_design_has_mobile_controls_and_win_condition(genre):
    request = GameRequest(title="Teste NEXORA", description="Projeto de teste para validar geração.", genre=genre)
    design = make_design(request)
    assert design["genre"] == genre
    assert design["goal_count"] >= 1
    assert design["target_fps"] == 60
    assert any("Controles" in item for item in design["implemented_features"])
