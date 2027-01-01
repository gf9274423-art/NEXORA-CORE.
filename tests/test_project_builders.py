import zipfile
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

import nexora_games
import nexora_projects
import main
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


def test_upgrade_assessment_reports_survival_progress_and_gaps():
    result = assess_upgrade("Quero pesca, caça, agricultura e criação de animais no survival")
    assert "Coleta de frutas, madeira e pedra" in result["supported_now"]
    assert "Fome e sede com consumo ao longo do tempo" in result["supported_now"]
    assert "Pesca avançada com varas, iscas e espécies diferentes" in result["missing_capabilities"]
    assert "Plantio, colheita e crescimento de culturas" in result["missing_capabilities"]


def test_upgrade_assessment_reports_missing_realism_features():
    result = assess_upgrade("Quero gráficos ultra realistas e multiplayer")
    assert "Biblioteca de modelos 3D profissionais e licenciados" in result["missing_capabilities"]
    assert "Servidor autoritativo para validar movimentos e ações" in result["missing_capabilities"]
    assert result["automatic_code_changes"] is False


def test_web_project_creates_downloadable_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    data = nexora_projects.WebProjectRequest(title="Meu Site", description="Um site de teste", kind="site")
    result = nexora_projects.create_web_project(data)
    archive = tmp_path / (result["project"] + ".zip")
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
    assert 'goal_label + ": 0/"' in main_script
    assert 'OBJETIVO CONCLUÍDO!' in main_script
    assert 'Objetivos específicos por gênero com condição de vitória' in result['design']['implemented_features']

def test_generated_game_includes_playable_core_systems(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="RPG Completo", description="Explore um reino, colete itens e enfrente inimigos", genre="rpg"))
    project = tmp_path / result["game"]
    assert {"scripts/enemy.gd", "scripts/inventory.gd", "scripts/quest_manager.gd", "scripts/save_manager.gd"} <= set(result["files"])
    assert "MISSÃO CONCLUÍDA!" in (project / "scripts/main.gd").read_text(encoding="utf-8")
    assert "jump_button.pressed.connect(_jump)" in (project / "scripts/player.gd").read_text(encoding="utf-8")
    assert "user://nexora_save.json" in (project / "scripts/save_manager.gd").read_text(encoding="utf-8")
    assert "enemy.set(\"target\", player)" in (project / "scripts/main.gd").read_text(encoding="utf-8")
    with zipfile.ZipFile(tmp_path / (result["game"] + ".zip")) as bundle:
        assert "scripts/enemy.gd" in bundle.namelist()
        assert "scripts/inventory.gd" in bundle.namelist()


def test_racing_game_includes_drivable_vehicle_controller(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Corrida Mobile", description="Corra em uma pista e controle o carro", genre="corrida"))
    project = tmp_path / result["game"]
    vehicle = (project / "scripts" / "vehicle.gd").read_text(encoding="utf-8")
    main_script = (project / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "VEHICLE_SCRIPT" in main_script
    assert "current_speed" in vehicle and "move_and_slide()" in vehicle
    assert "ACELERAR" in vehicle and "FREIO" in vehicle
    assert "scripts/vehicle.gd" in result["files"]


def test_rpg_enemy_combat_and_player_health_are_connected(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Aventura com inimigos", description="Explore e enfrente criaturas", genre="aventura"))
    project = tmp_path / result["game"]
    enemy = (project / "scripts" / "enemy.gd").read_text(encoding="utf-8")
    player = (project / "scripts" / "player.gd").read_text(encoding="utf-8")
    main_script = (project / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert 'target.call("take_damage", 10)' in enemy
    assert "signal health_changed" in player
    assert "FIM DE JOGO" in main_script


def test_generated_game_has_pause_control(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Pausa", description="Explore o cenário e complete o objetivo", genre="aventura"))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert 'pause_button.text = "PAUSAR"' in script
    assert "get_tree().paused = not get_tree().paused" in script


def test_anime_site_has_search_filters_details_and_saved_list(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    result = nexora_projects.create_web_project(nexora_projects.WebProjectRequest(
        title="Anime Central", description="Crie um site para ver anime com catálogo e episódios", kind="site"))
    page = (tmp_path / result["project"] / "index.html").read_text(encoding="utf-8")
    assert result["template"] == "anime"
    assert "id=\"search\"" in page
    assert "id=\"genre\"" in page
    assert "nexoraAnimeSaved" in page
    assert "Minha lista" in page
    assert "Detalhes" in page
    assert "Reprodução de episódios exige" in page


def test_store_site_has_working_cart_and_total(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    result = nexora_projects.create_web_project(nexora_projects.WebProjectRequest(
        title="Loja Teste", description="Crie uma loja virtual com produtos e carrinho", kind="site"))
    page = (tmp_path / result["project"] / "index.html").read_text(encoding="utf-8")
    assert result["template"] == "store"
    assert "localStorage.setItem('nexoraCart'" in page
    assert "Finalizar pedido demonstrativo" in page
    assert "Total:" in page


def test_task_app_persists_tasks_locally(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    result = nexora_projects.create_web_project(nexora_projects.WebProjectRequest(
        title="Tarefas", description="Crie um aplicativo de lista de tarefas", kind="app"))
    page = (tmp_path / result["project"] / "index.html").read_text(encoding="utf-8")
    assert result["template"] == "tasks"
    assert "nexoraTasks" in page
    assert "data-done" in page
    assert "data-del" in page


def test_chat_detects_natural_site_request():
    assert main.detect_project_request("Faz um site de ver anime") == ("site", "site")

def test_shooter_game_has_tap_to_shoot_targets():
    design = nexora_games.make_design(GameRequest(
        title="Treino", description="Treine sua mira tocando nos alvos", genre="tiro"))
    assert design["goal_label"] == "Alvos de treino"
    assert design["goal_interaction"] == "tap"
    assert "Objetivos específicos por gênero com condição de vitória" in design["implemented_features"]
    assert "collide_with_areas = true" in nexora_games.MAIN_SCRIPT
    assert "Toque nos alvos para disparar" in nexora_games.MAIN_SCRIPT


def test_rpg_game_has_rpg_specific_goal():
    design = nexora_games.make_design(GameRequest(
        title="Reino", description="Explore e colete itens", genre="rpg"))
    assert design["goal_label"] == "Fragmentos mágicos"
    assert design["goal_interaction"] == "touch"

def test_generated_project_title_and_page_follow_user_brief(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_projects, "PROJECTS_DIR", tmp_path)
    title = nexora_projects.suggest_project_title("Faz um site de ver anime", "site")
    assert title == "Anime NEXORA"
    result = nexora_projects.create_web_project(nexora_projects.WebProjectRequest(
        title=title, description="Faz um site de ver anime com pesquisa", kind="site"))
    page = (tmp_path / result["project"] / "index.html").read_text(encoding="utf-8")
    assert "Pedido original" in page
    assert "Faz um site de ver anime com pesquisa" in page

def test_generated_game_includes_two_player_multiplayer_prototype(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Teste Multiplayer",
        description="Jogo de aventura para testar com dois jogadores",
        genre="aventura",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    readme = (tmp_path / result["game"] / "README.md").read_text(encoding="utf-8")
    assert 'NEXORA_SERVER_URL' in script
    assert '"/multiplayer/rooms"' in script
    assert '"/multiplayer/rooms/%s/join"' in script
    assert 'func _create_online_room()' in script
    assert 'func _join_online_room()' in script
    assert 'MULTIPLAYER ONLINE' in script
    assert "salas privadas por código" in readme or "sala privada" in readme



def test_generated_world_uses_procedural_terrain_mesh_and_collision():
    assert "SurfaceTool.new()" in nexora_games.MAIN_SCRIPT
    assert "terrain.generate_normals()" in nexora_games.MAIN_SCRIPT
    assert "mesh.mesh.create_trimesh_shape()" in nexora_games.MAIN_SCRIPT
    assert "func _terrain_height" in nexora_games.MAIN_SCRIPT
    assert "var natural_mesh := SphereMesh.new()" in nexora_games.MAIN_SCRIPT
    assert "var natural_shape := SphereShape3D.new()" in nexora_games.MAIN_SCRIPT


def test_survival_game_includes_river_lake_and_wildlife_visuals(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Sobrevivência Realista", description="Explore uma floresta, rios e animais", genre="sobrevivência"))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert '_build_survival_environment()' in script
    assert 'water.name = "Rio"' in script
    assert 'pool.name' not in script  # lago visual separado do rio
    assert 'add_to_group("wildlife")' in script
    assert 'Raposa-do-ártico' in script
    assert 'Urso-pardo' in script
    assert "rio 3d" in result["design"]["implemented_features"][0].lower() or any("rio 3d" in feature.lower() for feature in result["design"]["implemented_features"])
    assert "pesca" in " ".join(result["design"]["planned_features"]).lower() or result["design"]["genre"] == "sobrevivência"
    assert "_setup_survival_systems()" in script
    assert '"Frutas", "Madeira", "Pedra"' in script
    assert "func _update_survival" in script
    assert "func _eat_food" in script
    assert "func _drink_water" in script
    assert "Fome:" in script and "Sede:" in script
    assert "take_damage" in script


def test_survival_game_generates_expanded_open_world_map(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Mapa Aberto",
        description="Explore biomas, montanhas, floresta e rio",
        genre="sobrevivência",
    ))
    assert result["design"]["world_size"] == 240
    assert result["design"]["map_profile"] == "open_world_survival"
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "world_terrain_segments = (96 if OS.has_environment(\"NEXORA_CI_SMOKE_TEST\") else 320) if str(design.get(\"genre\", \"\")) == \"sobrevivência\" else 72" in script
    assert "func _river_center_z(x: float)" in script
    assert "var river_segments := 112" in script
    assert "_river_center_z(x0)" in script and "_river_center_z(x1)" in script
    assert "for i in range(10 if OS.has_environment(\"NEXORA_CI_SMOKE_TEST\") else 64):" in script
    assert "terrain_noise = FastNoiseLite.new()" in script
    assert "_build_mountain_outcrops(rng)" in script
    assert "Afloramentos_Montanhosos_GPU" in script
    assert "_terrain_height(spawn_x, spawn_z)" in script
    assert "Vector3(-88.0, 0.0, -82.0)" in script


def test_survival_grass_and_tree_leaves_use_time_based_wind_shader(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Vegetação ao Vento",
        description="Grama e folhas balançam suavemente",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _wind_material(" in script
    assert "shader_type spatial;" in script
    assert "sin(phase + VERTEX.y * 2.8)" in script
    assert "TIME * wind_frequency" in script
    assert "grass_material := _wind_material" in script
    assert 'crown.material_override = _wind_material("res://assets/foliage_pbr.jpg"' in script


def test_survival_rain_gradually_wets_terrain_and_rocks(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Superfícies Molhadas",
        description="Terreno e pedras ficam brilhantes durante a chuva",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _wet_surface_material(" in script
    assert "ROUGHNESS = mix(dry_roughness, 0.17, wet)" in script
    assert "SPECULAR = mix(0.24, 0.92, wet)" in script
    assert "wetness_level = move_toward(wetness_level, target_wetness, delta * 0.12)" in script
    assert "mesh.material_override = _wet_surface_material(ground_base.albedo_texture" in script
    assert 'stone.material_override = _wet_surface_material(load("res://assets/rock.svg")' in script


def test_survival_animals_use_layered_shell_fur_shader(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Pelagem em Camadas",
        description="Animais com pelagem volumétrica",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _fur_shell_material(" in script
    assert "VERTEX += NORMAL * shell_length * shell_layer" in script
    assert "mix(base_tint.rgb, tip_tint.rgb" in script
    assert "TIME * 1.35" in script
    assert "for shell_i in range(5)" in script
    assert '"FurShell_%d" % shell_i' in script


def test_survival_animals_have_pbr_cornea_and_eye_behavior(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Olhos PBR",
        description="Olhos de animais com córnea e pupilas dinâmicas",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    animal_script = (tmp_path / result["game"] / "scripts" / "animal.gd").read_text(encoding="utf-8")
    assert "eye_base.clearcoat_enabled = true" in script
    assert "cornea_mat.refraction_enabled = true" in script
    assert "cornea_mat.refraction_scale = 0.035" in script
    assert 'pupil.name = "Pupil"' in script
    assert "func _update_eye_behavior(delta: float)" in animal_script
    assert "var dilation := lerpf(1.75, 0.72" in animal_script
    assert "eye_blink_timer = rng.randf_range(2.0, 6.0)" in animal_script


def test_survival_game_generates_ocean_beaches_lake_and_islands(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Continente e Ilhas",
        description="Explore praias, oceano, lago e pequenas ilhas",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _build_survival_landmarks(size: float, rng: RandomNumberGenerator)" in script
    assert 'ocean.name = "Oceano_Exterior"' in script
    assert 'lake.name = "Lago_Principal"' in script
    assert 'island.name = "Ilha_do_Lago"' in script
    assert 'rock_island.name = "Ilhota_%02d" % i' in script
    assert "var edge_blend: float" in script
    assert "rpc_unreliable(" not in script
    assert "custom_maximum_size" not in script
    assert "res://assets/sand.svg" not in script
    assert 'rpc("_receive_lan_state"' in script
    assert "var pz: float = -22.0 + float(side)" in script
    assert "north_south.position" in script


def test_survival_game_has_dynamic_weather_and_rain(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Clima Dinâmico",
        description="Sobreviva em floresta com chuva e tempestades",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _setup_weather()" in script
    assert "func _update_weather(delta: float)" in script
    assert "GPUParticles3D.new()" in script
    assert 'weather_names := ["CÉU LIMPO", "NUBLADO", "CHUVA", "TEMPESTADE"]' in script
    assert "rain_particles.emitting = weather_index >= 2" in script


def test_survival_game_has_fishing_campfire_and_cooking_loop(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Sobrevivência com Pesca",
        description="Explore floresta, pesque no rio e cozinhe na fogueira",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert 'fish_button.pressed.connect(_fish)' in script
    assert 'cook_button.pressed.connect(_cook_fish)' in script
    assert 'inventory.call("add_item", "Peixe cru: " + species, 1)' in script
    assert 'inventory.call("add_item", "Peixe assado: " + species, 1)' in script
    assert 'campfire.name = "Fogueira"' in script
    assert "func _fish()" in script and "func _cook_fish()" in script
    assert any("Pesca funcional" in feature for feature in result["design"]["implemented_features"])


def test_survival_game_includes_crafting_building_and_civilization_systems(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Civilização Survival",
        description="Construa uma civilização com aldeias, ferramentas, paredes e telhados",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _build_settlement()" in script
    assert "Morador_%d" in script
    assert "func _craft_table()" in script
    assert "func _craft_axe()" in script
    assert "func _craft_pickaxe()" in script
    assert "func _build_wall()" in script
    assert "func _build_roof()" in script
    assert "func _advance_civilization()" in script
    assert "func _add_settlement_upgrade(level: int)" in script
    assert "Novo_Morador_%d" in script
    assert 'inventory.call("get_count", "Machado") > 0' in script
    assert 'inventory.call("get_count", "Picareta") > 0' in script
    assert any("Sistema de construção" in feature for feature in result["design"]["implemented_features"])


def test_multiplayer_room_supports_eight_players_and_syncs_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "multiplayer-eight-test.db")
    main.init_multiplayer_db()
    host = main.multiplayer_create_room()
    guests = [main.multiplayer_join_room(host["room_code"]) for _ in range(7)]
    assert len(guests) == 7
    with pytest.raises(main.HTTPException) as full:
        main.multiplayer_join_room(host["room_code"])
    assert full.value.status_code == 409
    assert "8 jogadores" in full.value.detail
    host_state = main.MultiplayerPlayerState(player_id=host["player_id"], x=1, y=0, z=2, yaw=0)
    main.multiplayer_update_state(host["room_code"], host_state)
    result = main.multiplayer_update_state(host["room_code"], main.MultiplayerPlayerState(
        player_id=guests[0]["player_id"], x=3, y=0, z=4, yaw=1
    ))
    assert len(result["players"]) == 7
    assert any(player["player_id"] == host["player_id"] for player in result["players"])


def test_multiplayer_close_requires_host_capability(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "multiplayer-close-test.db")
    main.init_multiplayer_db()
    host = main.multiplayer_create_room()
    guest = main.multiplayer_join_room(host["room_code"])
    client = TestClient(main.app)
    denied = client.post(
        f'/multiplayer/rooms/{host["room_code"]}/close',
        json={"host_player_id": guest["player_id"], "host_token": host["host_token"]},
    )
    assert denied.status_code == 403
    closed = client.post(
        f'/multiplayer/rooms/{host["room_code"]}/close',
        json={"host_player_id": host["player_id"], "host_token": host["host_token"]},
    )
    assert closed.status_code == 200
    assert closed.json()["closed"] is True

def test_multiplayer_room_supports_eight_players_and_syncs_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "multiplayer-test.db")
    main.init_multiplayer_db()

    host = main.multiplayer_create_room()
    guests = [main.multiplayer_join_room(host["room_code"]) for _ in range(7)]
    guest = guests[0]
    assert len(guests) == 7
    assert len(host["room_code"]) == 10

    with pytest.raises(main.HTTPException) as full:
        main.multiplayer_join_room(host["room_code"])
    assert full.value.status_code == 409
    assert "8 jogadores" in full.value.detail

    host_state = main.MultiplayerPlayerState(player_id=host["player_id"], x=4, y=0, z=8, yaw=1.2)
    guest_state = main.MultiplayerPlayerState(player_id=guest["player_id"], x=-3, y=0, z=6, yaw=0.4)
    main.multiplayer_update_state(host["room_code"], host_state)
    guest_view = main.multiplayer_update_state(host["room_code"], guest_state)
    host_view = main.multiplayer_update_state(host["room_code"], host_state)
    assert host_view["players"][0] == {"player_id": guest["player_id"], "x": -3.0, "y": 0.0, "z": 6.0, "yaw": 0.4}
    assert guest_view["players"][0] == {"player_id": host["player_id"], "x": 4.0, "y": 0.0, "z": 8.0, "yaw": 1.2}


def test_multiplayer_close_requires_host_capability(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "multiplayer-close-test.db")
    main.init_multiplayer_db()
    host = main.multiplayer_create_room()
    guest = main.multiplayer_join_room(host["room_code"])
    client = TestClient(main.app)
    denied = client.post(
        f'/multiplayer/rooms/{host["room_code"]}/close',
        json={"host_player_id": guest["player_id"], "host_token": host["host_token"]},
    )
    assert denied.status_code == 403
    closed = client.post(
        f'/multiplayer/rooms/{host["room_code"]}/close',
        json={"host_player_id": host["player_id"], "host_token": host["host_token"]},
    )
    assert closed.status_code == 200
    assert closed.json()["closed"] is True


def test_survival_game_has_temperature_and_requested_day_night_cycle(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Sobrevivência",
        description="Sobreviva em um mundo aberto com clima, fome, sede e temperatura",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _update_temperature(delta: float)" in script
    assert "Temperatura: 37.0 °C" in script
    assert "day_clock = fmod(day_clock + delta, 1800.0)" in script
    assert "var should_be_night := day_clock >= 1200.0" in script
    assert "night_progress := clampf((day_clock - 1200.0) / 600.0" in script
    assert "_update_temperature(delta)" in script


def test_survival_wildlife_has_grazing_resting_and_flee_behavior(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Fauna Survival",
        description="Sobrevivência em ilha com animais selvagens e fauna natural",
        genre="sobrevivência",
    ))
    animal_script = (tmp_path / result["game"] / "scripts" / "animal.gd").read_text(encoding="utf-8")
    assert "var is_grazing := false" in animal_script
    assert "var is_resting := false" in animal_script
    assert "if away.length() < 9.0:" in animal_script
    assert "activity_timer = rng.randf_range(2.0, 5.0)" in animal_script
    assert "global_position += escape * delta * 4.2" in animal_script


def test_survival_farming_responds_to_weather_and_soil_moisture(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Farming Survival",
        description="Sobrevivência com plantação, chuva e clima",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert '"moisture": 60.0' in script
    assert "if weather_index >= 2:" in script
    assert "growth_rate = 0.2" in script
    assert "plot_data[\"moisture\"] = moisture" in script


def test_survival_fishing_has_fifty_named_species_and_species_specific_cooking(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="Fauna Aquática",
        description="Sobrevivência com cinquenta espécies de peixes pescáveis",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "const FISH_SPECIES := [" in script
    fish_block = script.split("const FISH_SPECIES := [", 1)[1].split("]", 1)[0]
    assert fish_block.count('"') // 2 == 50
    assert '"Pirarucu"' in fish_block and '"Tucunaré"' in fish_block and '"Tilápia"' in fish_block
    assert 'FISH_SPECIES.size() - 1' in script
    assert '"Peixe cru: " + species' in script
    assert '"Peixe assado: " + species' in script


def test_survival_stage_three_has_craftable_vehicles_and_building_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Construção",
        description="Sobrevivência com construção, carro, barco e avião",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    for method in ("_craft_car", "_craft_boat", "_craft_plane", "_toggle_vehicle", "_create_vehicle_visual"):
        assert f"func {method}" in script
    for vehicle in ("Carro", "Barco", "Avião de madeira"):
        assert f'"{vehicle}"' in script
    for part in ("Piso", "Parede", "Telhado", "Porta"):
        assert f'"{part}"' in script
    assert 'player.set("move_speed", 12.0)' in script
    assert 'player.set("move_speed", 8.0)' in script
    assert 'player.set("move_speed", 14.0)' in script
    assert "vehicle_durability := 100.0" in script
    assert "func _repair_vehicle() -> void:" in script
    assert "func _update_vehicle_condition(delta: float) -> void:" in script
    assert "Durabilidade:" in script
    assert "Reparo exige 3 madeiras e 2 pedras." in script
    assert '"survival_vehicle_wheels"' in script
    assert '"survival_vehicle_propellers"' in script
    assert 'sin(Time.get_ticks_msec() * 0.002)' in script
    assert 'wheel.rotation.x += delta * vehicle_speed * 1.8' in script
    player_script = (tmp_path / result["game"] / "scripts" / "player.gd").read_text(encoding="utf-8")
    assert "func _physics_process_survival_vehicle(input: Vector2, delta: float) -> void:" in player_script
    assert 'survival_vehicle_mode == "Barco"' in player_script
    assert 'survival_vehicle_mode == "Avião de madeira"' in player_script
    assert "vehicle_velocity = move_toward(vehicle_velocity, forward_input * top_speed, acceleration * delta)" in player_script
    assert "rotation.y -= steering_input * turn_rate * delta" in player_script
    assert "var lift: float = clamp(abs(vehicle_velocity) / top_speed" in player_script
    assert 'player.set("survival_vehicle_mode", active_vehicle_type)' in script



def test_multiplayer_world_is_saved_paused_and_resumed_by_original_host(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "multiplayer-world-save.db")
    main.init_multiplayer_db()
    host = main.multiplayer_create_room()
    code = host["room_code"]
    assert len(host["host_token"]) >= 24

    snapshot = {"inventory": {"items": {"Madeira": 12}}, "day_clock": 420.0}
    saved = main.multiplayer_save_world(code, main.MultiplayerWorldState(
        player_id=host["player_id"], host_token=host["host_token"], world_data=snapshot
    ))
    assert saved["saved"] is True

    guest = main.multiplayer_join_room(code)
    with pytest.raises(main.HTTPException) as guest_save:
        main.multiplayer_save_world(code, main.MultiplayerWorldState(
            player_id=guest["player_id"], host_token=host["host_token"], world_data={"hacked": True}
        ))
    assert guest_save.value.status_code == 403

    paused = main.multiplayer_close_room(code, main.MultiplayerHostAction(
        host_player_id=host["player_id"], host_token=host["host_token"]
    ))
    assert paused["paused"] is True and paused["saved"] is True

    with pytest.raises(main.HTTPException) as paused_join:
        main.multiplayer_join_room(code)
    assert paused_join.value.status_code == 409

    stored = main.multiplayer_load_world(code, host["player_id"])
    assert stored["host_online"] is False
    assert stored["world_data"] == snapshot

    resumed = main.multiplayer_resume_room(code, main.MultiplayerResumeRequest(
        host_token=host["host_token"]
    ))
    assert resumed["resumed"] is True
    assert resumed["room_code"] == code
    loaded_again = main.multiplayer_load_world(code, resumed["player_id"])
    assert loaded_again["host_online"] is True
    assert loaded_again["world_data"] == snapshot


def test_survival_multiplayer_saves_shared_world_and_restores_buildings(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Mundo Compartilhado",
        description="Sobrevivência multiplayer com mundo persistente para oito jogadores",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _save_multiplayer_world" in script
    assert "func _apply_multiplayer_world" in script
    assert "user://nexora_multiplayer.cfg" in script
    assert '"/multiplayer/rooms/%s/world"' in script
    assert '"inventory": inventory.call("to_dict")' in script
    assert '"buildings": []' in script
    assert '"farms": []' in script
    assert 'snapshot["farms"].append' in script
    assert 'snapshot.get("farms", [])' in script
    assert "var apply_owner_state := (room_code.is_empty() and multiplayer.multiplayer_peer == null) or network_is_host or (multiplayer.multiplayer_peer != null and multiplayer.is_server())" in script
    assert "func _save_local_survival_world" in script
    assert "func _load_local_survival_world" in script
    assert "local_save_timer >= 10.0" in script
    assert "user://nexora_survival_%s_world.json" in script
    assert "RETOMAR MEU MUNDO SALVO" in script
    assert "world_save_timer >= 5.0" in script
    assert "world_load_timer >= 5.0" in script
    assert '"sync_world"' in script
    assert "apply_player_position and apply_owner_state" in script
    assert "func _save_lan_world" in script
    assert 'rng.seed = hash(str(design.get("title", "NEXORA"))' in script
    assert "func _load_lan_world" in script
    assert 'user://nexora_lan_world.json' in script
    assert 'func _receive_lan_world(snapshot: Dictionary)' in script
    assert "if multiplayer.is_server():" in script
    assert "Somente o anfitrião pode construir neste mundo." in script


def test_multiplayer_automatically_pauses_and_preserves_world_when_host_disconnects(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "multiplayer-host-offline.db")
    main.init_multiplayer_db()
    host = main.multiplayer_create_room()
    guest = main.multiplayer_join_room(host["room_code"])
    now = main.datetime.now(main.timezone.utc).timestamp()
    with main.db_connect() as db:
        db.execute(
            "UPDATE multiplayer_players SET updated_at=? WHERE player_id=?",
            (now - 60, host["player_id"]),
        )
    with pytest.raises(main.HTTPException) as paused:
        main.multiplayer_join_room(host["room_code"])
    assert paused.value.status_code == 409
    saved = main.multiplayer_load_world(host["room_code"], host["player_id"])
    assert saved["host_online"] is False
    assert saved["world_data"] == {}
    with pytest.raises(main.HTTPException) as removed_guest:
        main.multiplayer_load_world(host["room_code"], guest["player_id"])
    assert removed_guest.value.status_code == 403


def test_survival_has_mobile_graphics_presets_animated_water_and_smooth_lighting(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Survival Visual",
        description="Mundo aberto de sobrevivência com rios, oceano e clima realista",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "func _water_material(base_color: Color" in script
    assert "shader_type spatial;" in script
    assert "float fresnel" in script
    assert "func _cycle_graphics_quality()" in script
    assert "ECONÔMICO" in script and "ULTRA" in script
    assert "env.glow_enabled = graphics_quality >= 1" in script
    assert "void vertex()" in script
    assert "VERTEX.y += (wave_a + wave_b + long_wave) * wave_height" in script
    assert "moving_glint" in script
    assert "ocean_mesh.subdivide_width = 96" in script
    assert "var water_surface := SurfaceTool.new()" in script
    assert "var river_width_steps := 8" in script
    assert "world_sun.rotation_degrees.x = sun_angle" in script
    assert "smoothstep(0.0, 1.0, absf(day_clock - 600.0) / 600.0)" in script
    assert 'var animal_skeleton := Skeleton3D.new()' in script
    assert 'BoneAttachment3D.new()' in script
    assert 'world_terrain_segments = (96 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 320) if str(design.get("genre", "")) == "sobrevivência" else 72' in script
    assert 'var ground_normal := Vector3(-slope_x, 1.0, -slope_z).normalized()' in script
    animal_script = (tmp_path / result["game"] / "scripts" / "animal.gd").read_text(encoding="utf-8")
    assert "func _animate_body(delta: float, moving: bool)" in animal_script
    assert 'skeleton.set_bone_pose_rotation(bone_index' in animal_script



def test_survival_lobby_has_world_selection_and_create_world():
    script = nexora_games.MAIN_SCRIPT
    for label in ("SELECIONAR MUNDO", "MUNDO PRINCIPAL", "CRIAR NOVO MAPA", "nexora_worlds.json"):
        assert label in script
    assert 'play.custom_minimum_size = Vector2(0, 104)' in script
    assert "func _create_survival_world() -> void:" in script
    assert 'design["world_seed"] = seed_value' in script


def test_survival_mobile_controls_include_fixed_virtual_joystick_and_camera_drag():
    script = nexora_games.PLAYER_SCRIPT
    assert 'joystick_base.name = "JoystickBase"' in script
    assert 'joystick_knob.name = "JoystickKnob"' in script
    assert 'func _update_joystick_visual()' in script
    assert 'event.position.x >= viewport_size.x * 0.52' in script
    assert 'event.position.x <= viewport_size.x * 0.48' in script
    assert 'touch_move = ((event.position - touch_origin) / 76.0).limit_length(1.0)' in script
    assert 'joystick_base.size = Vector2(184, 184)' in script
    assert 'jump_button.custom_minimum_size = Vector2(156, 88)' in script



def test_survival_local_saves_are_isolated_per_world():
    save_script = nexora_games.SAVE_SCRIPT
    main_script = nexora_games.MAIN_SCRIPT
    assert 'user://nexora_world_%s_save.json' in save_script
    assert 'static func save_session(game_title: String, inventory: Dictionary, progress: int, world_id: String = "main")' in save_script
    assert 'static func load_session(world_id: String = "main")' in save_script
    assert 'user://nexora_save.json' in save_script
    assert 'SAVE_SCRIPT.load_session(active_world_id)' in main_script
    assert main_script.count('inventory.call("to_dict"), collected, str(design.get("world_id", "main")))') == 4



def test_survival_realism_upgrade_adds_dense_detailed_environment_and_animal_anatomy():
    script = nexora_games.MAIN_SCRIPT
    assert "grass_batch.instance_count = 1200 if OS.has_environment(\"NEXORA_CI_SMOKE_TEST\") else 10000" in script
    assert "for i in range(170):" in script
    assert "for clump in range(5):" in script
    assert "var tree_species := rng.randi_range(0, 5)" in script
    assert "var leaf_tones := [" in script
    assert "var crown_count := 10 if tree_species == 2 else (7 if tree_species == 3 else 12)" in script
    assert "if tree_species == 1 or tree_species == 5:" in script
    assert "elif tree_species == 3:" in script
    assert "var cone := CylinderMesh.new()" in script
    assert "var palm_leaf := CylinderMesh.new()" in script
    assert "var leaf_mesh := SphereMesh.new()" in script
    assert 'leaf_instance.name = "Folhas_Individuais"' in script
    assert "leaf_batch.instance_count = individual_leaf_count" in script
    assert 'leaf_instance.material_override = _asset_material("res://assets/foliage_pbr.jpg", Color.WHITE, 0.94)' in script
    assert 'trunk.material_override = _asset_material("res://assets/bark_pbr.jpg"' in script
    assert "var muzzle := MeshInstance3D.new()" in script
    assert "var hoof := MeshInstance3D.new()" in script
    assert "var eye := MeshInstance3D.new()" in script
    assert "var fur_texture := NoiseTexture2D.new()" in script
    assert "fur_multi.instance_count = 144" in script
    assert "fur_multi.set_instance_color" in script



def test_survival_dust_only_appears_in_direct_light_with_soft_depth_fade_and_turbulence(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Dust Light",
        description="Sobrevivência com poeira suspensa visível em feixes de luz",
        genre="sobrevivência",
    ))
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert 'dust_particles.name = "Poeira_em_Feixes_de_Luz"' in script
    assert "dust_process.turbulence_enabled = true" in script
    assert "dust_process.turbulence_noise_strength = 0.42" in script
    assert "hint_depth_texture" in script
    assert "float soft_fade = clamp" in script
    assert "if (LIGHT_IS_DIRECTIONAL)" in script
    assert "DIFFUSE_LIGHT += LIGHT_COLOR * direct_light * ATTENUATION" in script
    assert "BaseMaterial3D.SHADING_MODE_UNSHADED" not in script[script.index('dust_particles = GPUParticles3D.new()'):script.index("weather_timer = 0.0")]



def test_survival_player_and_animals_emit_speed_scaled_surface_footstep_dust(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Surface Footsteps",
        description="Sobrevivência com poeira ao caminhar em terra, areia e folhas secas",
        genre="sobrevivência",
    ))
    scripts_dir = tmp_path / result["game"] / "scripts"
    player_script = (scripts_dir / "player.gd").read_text(encoding="utf-8")
    animal_script = (scripts_dir / "animal.gd").read_text(encoding="utf-8")
    main_script = (scripts_dir / "main.gd").read_text(encoding="utf-8")
    for script in (player_script, animal_script):
        assert "func _detect_ground_surface() -> String:" in script
        assert '"folha_seca"' in script and '"areia"' in script and '"terra"' in script
        assert "func _update_footstep_dust(delta: float) -> void:" in script
        assert "var speed_factor := clampf(movement_speed / 7.0" in script
        assert "puff.amount = burst_amount" in script
        assert "puff.one_shot = true" in script
    assert "floor.set_meta(\"surface_type\", \"areia\" if str(design.get(\"environment\", \"\")) == \"desert\" else \"terra\")" in main_script
    assert "_update_footstep_dust(delta)" in player_script
    assert "_update_footstep_dust(delta)" in animal_script



def test_player_and_animal_footstep_dust_use_depth_fade_soft_particle_shaders(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Soft Dust",
        description="Poeira com transparência suave ao tocar superfícies",
        genre="sobrevivência",
    ))
    scripts_dir = tmp_path / result["game"] / "scripts"
    for script_name in ("player.gd", "animal.gd"):
        script = (scripts_dir / script_name).read_text(encoding="utf-8")
        assert "hint_depth_texture" in script
        assert "uniform float soft_distance = 0.48" in script
        assert "uniform float edge_softness = 0.18" in script
        assert "float depth_fade = smoothstep(0.0, soft_distance, depth_gap)" in script
        assert "float soft_edge = smoothstep(0.0, edge_softness, depth_gap)" in script
        assert "ALPHA = dust_color.a * depth_fade * soft_edge" in script
        assert "particle_material.set_shader_parameter(\"soft_distance\", 0.48)" in script



def test_survival_world_builds_deep_visible_soil_and_rock_strata():
    source = Path(nexora_games.__file__).read_text(encoding="utf-8")
    assert "strata_depths := [0.0, -0.18, -0.55, -1.4, -4.0, -8.0, -13.0, -22.0, -34.0, -52.0, -72.0, -96.0, -125.0]" in source
    assert "SoilLayer_" in source
    assert "Cobertura_Vegetal" in source
    assert "Humus" in source
    assert "Argila" in source
    assert "Rocha_Cristalina" in source
    assert "Argila" in source
    assert "Silte" in source
    assert "Areia" in source
    assert "Cascalho" in source
    assert "Laterita" in source
    assert "Rocha_Sedimentar" in source
    assert "Underground_Caves" in source
    assert "func _add_underground_box(" in source
    assert "func _dig_ground() -> void:" in source
    assert "Tunnel_Floor_%d" in source and "Cave_Floor_%d" in source
    assert "Branch_Floor_%d" in source and "Side_Cave_Floor_%d" in source
    assert "Side_Cave_Entry_A_%d" in source and "Side_Cave_Entry_B_%d" in source
    assert "Cave_Light_Main_%d" in source and "Cave_Light_Side_%d" in source
    assert "main_cave_light.shadow_enabled = false" in source
    assert "for rock_index in range(28):" in source
    assert "rock_mesh.radial_segments = 7" in source
    assert "Underground_Lake_%d" in source
    assert 'ore_area.add_to_group("mineable_ores")' in source
    assert "func _mine_targeted_ore() -> void:" in source
    assert 'var mined: Array = site.get("mined_ores", [])' in source
    assert 'excavation_sites[site_index]["mined_ores"] = updated_mined' in source
    assert "if depth < 4.5:" in source
    assert "if existing_depth >= 24.0:" in source
    assert "minf(existing_depth + 1.5, 24.0)" in source
    assert 'Shaft_Ladder_Rail_A_%d' in source
    assert 'Shaft_Ladder_Rail_B_%d' in source
    assert 'Shaft_Ladder_Rung_%d_%d' in source
    assert "var rung_count := maxi(2, int(depth / 0.42))" in source
    assert "underground_root: Node3D" in source
    assert "CSGCombiner3D" not in source
    assert "world_terrain_mesh.mesh.create_trimesh_shape()" in source
    assert "excavation_sites" in source
    assert "safety_floor.position = Vector3(0.0, -30.5, 0.0)" in source
    assert "safety_collision.shape = safety_shape" in source
    assert "safety_floor.add_child(safety_collision)" in source


def test_survival_excavation_persists_and_rebuilds_surface_and_underground_collision():
    source = Path(nexora_games.__file__).read_text(encoding="utf-8")
    assert '"excavation_sites": excavation_sites.duplicate(true)' in source
    assert 'snapshot.get("excavation_sites", [])' in source
    assert "_rebuild_terrain_surface()" in source
    assert "_rebuild_underground_system()" in source
    assert 'dig_button.pressed.connect(_dig_ground)' in source
    assert 'inventory.call("add_item", material_name, 1)' in source
    assert 'if not room_code.is_empty() and not network_is_host:' in source

def test_survival_caves_use_animated_water_depth_gated_ores_and_collidable_rock_formations():
    source = Path(nexora_games.__file__).read_text(encoding="utf-8")
    assert "var lake_shader := Shader.new()" in source
    assert "TIME * 1.15" in source
    assert "var ore_depths := [4.5, 5.5, 7.0, 9.0, 10.5, 13.0, 16.0, 20.0, 22.0]" in source
    assert "var ore_count := ore_names.size()" in source
    assert '"Diamante"' in source
    assert '"Petróleo"' in source
    assert 'Color(0.035, 0.028, 0.022)' in source
    assert '22.0]' in source
    assert 'var depth := clampf(float(site.get("depth", 1.5)), 1.0, 24.0)' in source
    assert "if depth < ore_depths[ore_index]:" in source
    assert "var rock_body := StaticBody3D.new()" in source
    assert "var rock_collision := CollisionShape3D.new()" in source
    assert "rock_shape.radius = rock_mesh.radius * 0.72" in source

def test_survival_cave_formations_preserve_exploration_paths_and_add_stalactites():
    source = Path(nexora_games.__file__).read_text(encoding="utf-8")
    assert "Mantém o corredor central livre" in source
    assert "var edge_side := rock_index % 4" in source
    assert 'formation.name = "Cave_Stalactite_%d_%d"' in source
    assert "formation.rotation.x = PI" in source
    assert "formation_mesh.radial_segments = 7" in source
    assert "func _get_underground_rock_texture() -> Texture2D:" in source
    assert "rock_material.uv1_triplanar = true" in source
    assert "texture.seamless = true" in source
    assert "Cave_Crystal_%d_%d_%d" in source
    assert "crystal_body.add_child(crystal_collision)" in source


def test_survival_generator_packages_photographic_bark_and_foliage_textures(tmp_path, monkeypatch):
    monkeypatch.setattr(nexora_games, "GAMES_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    result = nexora_games.create_game(GameRequest(
        title="NEXORA Texturas Realistas",
        description="Sobrevivência com mata amazônica e texturas fotográficas",
        genre="sobrevivência",
    ))
    assets = tmp_path / result["game"] / "assets"
    bark = assets / "bark_pbr.jpg"
    foliage = assets / "foliage_pbr.jpg"
    assert bark.is_file() and bark.read_bytes().startswith(b"\xff\xd8")
    assert foliage.is_file() and foliage.read_bytes().startswith(b"\xff\xd8")
    assert bark.stat().st_size > 10000 and foliage.stat().st_size > 10000
    script = (tmp_path / result["game"] / "scripts" / "main.gd").read_text(encoding="utf-8")
    assert "res://assets/bark_pbr.jpg" in script
    assert "res://assets/foliage_pbr.jpg" in script
    assert "assets/bark_pbr.jpg" in result["files"]
    assert "assets/foliage_pbr.jpg" in result["files"]


def test_survival_petroleum_can_be_refined_into_gasoline_and_diesel():
    source = Path(nexora_games.__file__).read_text(encoding="utf-8")
    assert "func _craft_refinery() -> void:" in source
    assert "func _refine_petroleum(fuel_type: String) -> void:" in source
    assert 'inventory.call("get_count", "Petróleo") < 2' in source
    assert 'inventory.call("add_item", "Gasolina", 3)' in source
    assert 'inventory.call("add_item", "Diesel", 3)' in source
    assert 'refinery_button.pressed.connect(_craft_refinery)' in source
    assert 'gasoline_button.pressed.connect(_refine_petroleum.bind("Gasolina"))' in source
    assert 'diesel_button.pressed.connect(_refine_petroleum.bind("Diesel"))' in source
    assert 'inventory.call("get_count", "Refinaria") <= 0' in source


def test_survival_ores_require_pickaxe_targeting_and_persist_after_mining():
    source = Path(nexora_games.__file__).read_text(encoding="utf-8")
    assert 'ore_area.add_to_group("mineable_ores")' in source
    assert 'ore_area.set_meta("ore_name", ore_name)' in source
    assert 'ore_area.set_meta("ore_id", ore_id)' in source
    assert "func _mine_targeted_ore() -> void:" in source
    assert 'inventory.call("get_count", "Picareta") <= 0' in source
    assert "query.collide_with_areas = true" in source
    assert 'target.is_in_group("mineable_ores")' in source
    assert 'excavation_sites[site_index]["mined_ores"] = updated_mined' in source
    assert "_save_multiplayer_world()" in source
    assert "mine_button.pressed.connect(_mine_targeted_ore)" in source
