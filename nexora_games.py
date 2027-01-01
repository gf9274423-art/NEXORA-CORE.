import base64
import json
import os
import re
import zipfile
from datetime import datetime, timezone
import httpx
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from nexora_evolution import apply_safe_profile
from nexora_accounts import current_user, connect

try:
    from google import genai
except ImportError:
    genai = None

router = APIRouter(tags=["games"])
ROOT = Path(__file__).resolve().parent
GAMES_DIR = ROOT / "nexora_projects" / "games"


class GameRequest(BaseModel):
    title: str = Field(default="Meu Jogo", min_length=1, max_length=60)
    description: str = Field(min_length=8, max_length=3000)
    genre: str = Field(default="aventura", max_length=40, pattern="^(corrida|mundo aberto|rpg|tiro|terror|sobrevivência|aventura|simulador|estratégia|plataforma|esportes|puzzle)$")


def safe_slug(value):
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_").lower()
    return slug[:48] or "jogo_nexora"


def make_design(data):
    genre_profiles = {
        "corrida": {
            "world": "Pista de corrida com retas, curvas largas e obstáculos laterais",
            "objective": "Complete voltas e alcance a linha de chegada",
            "environment": "city", "obstacles": 8, "player_speed": 9.0,
            "gameplay_systems": ["circuito", "cronômetro", "pontos de controle"],
        },
        "mundo aberto": {
            "world": "Região aberta com áreas de exploração e pontos de interesse",
            "objective": "Explore o mapa e descubra locais",
            "environment": "nature", "obstacles": 16, "player_speed": 7.0,
            "gameplay_systems": ["exploração", "pontos de interesse", "mapa expansível"],
        },
        "rpg": {
            "world": "Vale de fantasia com ruínas e áreas de aventura",
            "objective": "Explore o vale e encontre cristais",
            "environment": "nature", "obstacles": 14, "player_speed": 6.5,
            "gameplay_systems": ["exploração", "objetivo principal", "base para inventário"],
        },
        "tiro": {
            "world": "Arena de combate com cobertura e zonas abertas",
            "objective": "Atravesse a arena e alcance o objetivo",
            "environment": "city", "obstacles": 18, "player_speed": 7.5,
            "gameplay_systems": ["arena", "coberturas", "base para combate"],
        },
        "terror": {
            "world": "Instalação abandonada com áreas escuras e obstáculos",
            "objective": "Explore o local e encontre uma saída",
            "environment": "city", "obstacles": 12, "player_speed": 6.0,
            "gameplay_systems": ["exploração", "atmosfera", "objetivo de fuga"],
        },
        "sobrevivência": {
            "world": "Ilha selvagem com áreas abertas e recursos para explorar",
            "objective": "Explore a ilha e encontre pontos seguros",
            "environment": "nature", "obstacles": 18, "player_speed": 7.0,
            "gameplay_systems": ["exploração", "coleta futura", "base para criação"],
        },
        "aventura": {
            "world": "Ilha de aventura com montanhas, árvores e ruínas",
            "objective": "Explore o cenário e encontre os cristais",
            "environment": "nature", "obstacles": 12, "player_speed": 7.0,
            "gameplay_systems": ["exploração", "coletáveis", "objetivo"],
        },
        "simulador": {
            "world": "Área de simulação urbana com estruturas e zonas de atividade",
            "objective": "Explore a área e complete atividades de simulação",
            "environment": "city", "obstacles": 14, "player_speed": 6.5,
            "gameplay_systems": ["área de simulação", "interação futura", "objetivos"],
        },
        "estratégia": {
            "world": "Campo estratégico dividido em zonas",
            "objective": "Explore as zonas e alcance os pontos de controle",
            "environment": "nature", "obstacles": 10, "player_speed": 6.0,
            "gameplay_systems": ["zonas", "pontos de controle", "base para unidades"],
        },
        "plataforma": {
            "world": "Cenário de plataformas com áreas elevadas",
            "objective": "Atravesse o cenário e alcance o final",
            "environment": "sci_fi", "obstacles": 14, "player_speed": 7.5,
            "gameplay_systems": ["plataformas", "movimento", "objetivo de fase"],
        },
        "esportes": {
            "world": "Arena esportiva com área central e limites",
            "objective": "Atravesse a arena e alcance a meta",
            "environment": "nature", "obstacles": 8, "player_speed": 8.0,
            "gameplay_systems": ["arena", "movimentação", "objetivo"],
        },
        "puzzle": {
            "world": "Complexo de salas com estruturas e caminhos",
            "objective": "Explore as salas e encontre a saída",
            "environment": "sci_fi", "obstacles": 10, "player_speed": 6.0,
            "gameplay_systems": ["exploração", "salas", "desafios futuros"],
        },
    }
    profile = genre_profiles.get(data.genre, genre_profiles["aventura"])
    goal_profiles = {
        "corrida": ("Pontos de controle", "#ffd166", "touch"),
        "mundo aberto": ("Marcos descobertos", "#5eead4", "touch"),
        "rpg": ("Fragmentos mágicos", "#a78bfa", "touch"),
        "tiro": ("Alvos de treino", "#ff6b6b", "tap"),
        "terror": ("Chaves da saída", "#f4d35e", "touch"),
        "sobrevivência": ("Suprimentos", "#90be6d", "touch"),
        "aventura": ("Cristais", "#55d6ff", "touch"),
        "simulador": ("Atividades concluídas", "#f4a261", "touch"),
        "estratégia": ("Zonas controladas", "#e9c46a", "touch"),
        "plataforma": ("Marcos de fase", "#c77dff", "touch"),
        "esportes": ("Bolas coletadas", "#fca311", "touch"),
        "puzzle": ("Peças do enigma", "#80ed99", "touch"),
    }
    goal_label, goal_color, goal_interaction = goal_profiles.get(data.genre, goal_profiles["aventura"])
    design = {
        "title": data.title, "genre": data.genre,
        **profile,
        "goal_label": goal_label,
        "goal_color": goal_color,
        "goal_interaction": goal_interaction,
        "goal_count": 5,
        "world_size": 100,
        "quality_profile": "high_mobile",
        "performance_profile": "balanced",
        "shadows": True, "target_fps": 60,
        "generator_version": "1.5.0",
        "implemented_features": [
            "Cenário 3D procedural", "Personagem com colisão e gravidade",
            "Câmera fixa em primeira pessoa", "Controles básicos para celular",
            "Objetivos específicos por gênero com condição de vitória",
            "Personagem articulado com animação procedural de caminhada e inércia amortecida nos braços e pernas",
            "Cabelo procedural no personagem e vestiário no lobby com quatro conjuntos selecionáveis",
            "Botão de salto para tela sensível ao toque",
            "Pausa e retomada da partida por botão na interface",
            "Inventário funcional para itens coletados",
            "Gerenciador de missões com progresso e conclusão",
            "Salvamento local de inventário e progresso da sessão",
            "Inimigos perseguidores com ataque e sistema de vida do jogador",
            "Veículo dirigível com aceleração, ré, direção, colisão e controles touch para corrida",
            "No gênero sobrevivência: rio 3D, margens rochosas, lago e modelos visuais de animais selvagens",
            "Terreno 3D com relevo procedural e colisão de malha",
            "No gênero sobrevivência: coleta funcional de frutas, madeira e pedra; fome e sede diminuem com o tempo; comer frutas recupera fome e beber perto do rio recupera sede",
            "No gênero sobrevivência: temperatura corporal dinâmica afetada por bioma, noite, chuva, fogueira e proximidade da aldeia; frio e calor extremos causam dano",
            "Ciclo de tempo realista: 20 minutos de dia e 10 minutos de noite",
            "Pesca funcional no rio com 50 espécies identificáveis no inventário e preparo individual de cada espécie na fogueira",
            "Fogueira visual com ponto de preparo: consome madeira e transforma peixe cru em peixe assado",
            "Aldeia inicial com casas simples e moradores decorativos",
            "Sistema de construção: mesa de trabalho, paredes e telhados colocáveis",
            "Sistema de criação: machado e picareta fabricáveis com recursos",
            "Evolução de civilização por etapas usando recursos coletados"
        ],
        "planned_features": profile["gameplay_systems"],
    }
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key and genai is not None:
        prompt = f"""Aprimore somente o cenário deste jogo mobile.
Pedido: {data.description}
Gênero: {data.genre}. Responda JSON válido com world, objective, environment,
obstacles, player_speed e world_size. environment: nature, desert, sci_fi ou city.
Não altere o gênero nem invente sistemas já implementados."""
        try:
            response = genai.Client(api_key=api_key).models.generate_content(
                model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
                contents=prompt,
                config={"response_mime_type": "application/json"}
            )
            proposed = json.loads(response.text or "{}")
            if proposed.get("environment") in {"nature", "desert", "sci_fi", "city"}:
                design["environment"] = proposed["environment"]
            for key in ("world", "objective"):
                if isinstance(proposed.get(key), str) and proposed[key].strip():
                    design[key] = proposed[key][:240]
            design["obstacles"] = max(6, min(24, int(proposed.get("obstacles", design["obstacles"]))))
            design["player_speed"] = max(4.0, min(10.0, float(proposed.get("player_speed", design["player_speed"]))))
            design["world_size"] = max(60, min(140, int(proposed.get("world_size", design["world_size"]))))
        except Exception:
            pass
    final_design = apply_safe_profile(data.description, design)
    if data.genre.strip().lower() in ("sobrevivência", "sobrevivencia"):
        # Mapa de sobrevivência maior que os mapas rápidos dos outros gêneros.
        final_design["world_size"] = 240
        final_design["obstacles"] = 18
        final_design["map_profile"] = "open_world_survival"
        final_design["implemented_features"].extend([
            "Escavação com poços em camadas de solo e rocha, túneis e câmaras subterrâneas conectadas",
            "Galeria lateral com segunda câmara de dimensões variáveis e formações rochosas distribuídas por semente do mundo",
            "Minérios coletáveis com persistência no estado compartilhado do mundo",
            "Lago subterrâneo visual e iluminação ambiente econômica nas galerias"
        ])
    return final_design

PROJECT_GODOT = '''config_version=5

[application]
config/name="NEXORA Game"
run/main_scene="res://Main.tscn"

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/handheld/orientation=0

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
textures/vram_compression/import_etc2_astc=true
environment/defaults/default_clear_color=Color(0.035, 0.045, 0.07, 1)
'''

MAIN_SCENE = '''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main.gd" id="1"]

[node name="Main" type="Node3D"]
script = ExtResource("1")
'''

MAIN_SCRIPT = r'''extends Node3D

const NEXORA_SERVER_URL := "https://nexora-core-production-d086e18c.up.railway.app"
const PLAYER_SCRIPT = preload("res://scripts/player.gd")
const VEHICLE_SCRIPT = preload("res://scripts/vehicle.gd")
const ENEMY_SCRIPT = preload("res://scripts/enemy.gd")
const INVENTORY_SCRIPT = preload("res://scripts/inventory.gd")
const QUEST_SCRIPT = preload("res://scripts/quest_manager.gd")
const SAVE_SCRIPT = preload("res://scripts/save_manager.gd")
const ANIMAL_SCRIPT = preload("res://scripts/animal.gd")
const FISH_SPECIES := [
    "Tilápia", "Tucunaré", "Pacu", "Piranha", "Tambaqui",
    "Pirarucu", "Matrinxã", "Jaraqui", "Curimatã", "Surubim",
    "Dourado", "Pintado", "Cachara", "Jaú", "Traíra",
    "Lambari", "Piau", "Piapara", "Barbado", "Cascudo",
    "Acará", "Apaiari", "Aracu", "Bicuda", "Branquinha",
    "Jatuarana", "Mandi", "Mapará", "Pescada", "Robalo",
    "Tainha", "Sardinha", "Anchova", "Corvina", "Garoupa",
    "Badejo", "Cioba", "Carapau", "Agulhinha", "Peixe-galo",
    "Linguado", "Pargo", "Cavala", "Bonito", "Atum",
    "Peixe-espada", "Pampo", "Sargo", "Bagre", "Aruanã"
]
var design: Dictionary = {}
var inventory: Node
var quest_manager: Node
var player: CharacterBody3D
var collected := 0
var goal_label := "Cristais"
var goal_interaction := "touch"
var score_label: Label
var win_label: Label
var health_label: Label
var pause_button: Button
var network_status: Label
var address_input: LineEdit
var remote_players: Dictionary = {}
var network_sync_timer := 0.0
var network_http: HTTPRequest
var network_action := ""
var room_code := ""
var network_player_id := ""
var network_is_host := false
var network_host_token := ""
var world_save_timer := 0.0
var world_load_timer := 0.0
var local_save_timer := 0.0
var resume_world_button: Button
var close_room_button: Button
var survival_enabled := false
var hunger := 100.0
var thirst := 100.0
var survival_tick := 0.0
var survival_damage_tick := 0.0
var body_temperature := 37.0
var temperature_tick := 0.0
var temperature_damage_tick := 0.0
var survival_label: Label
var temperature_label: Label
var eat_button: Button
var drink_button: Button
var fish_button: Button
var cook_button: Button
var craft_table_button: Button
var axe_button: Button
var pickaxe_button: Button
var wall_button: Button
var roof_button: Button
var floor_button: Button
var door_button: Button
var car_button: Button
var boat_button: Button
var plane_button: Button
var vehicle_button: Button
var active_vehicle: Node3D
var active_vehicle_type := ""
var original_player_speed := 7.0
var vehicle_durability := 100.0
var vehicle_wear_timer := 0.0
var vehicle_status_label: Label
var repair_vehicle_button: Button
var civilization_button: Button
var civilization_label: Label
var civilization_level := 0
var settlement_root: Node3D
var inventory_panel: PanelContainer
var inventory_label: Label
var inventory_grid: GridContainer
var inventory_slots: Array[Button] = []
var armor_slot_buttons: Dictionary = {}
var world_sun: DirectionalLight3D
var world_environment: WorldEnvironment
var graphics_button: Button
var graphics_quality := 1
var day_clock := 0.0
var night_state := false
var zombie_nodes: Array[Node3D] = []
var day_night_label: Label
var lobby_layer: CanvasLayer
var multiplayer_panel: PanelContainer
var multiplayer_shade: ColorRect
var farm_plots: Array = []
var seed_button: Button
var plant_button: Button
var harvest_button: Button
var biome_label: Label
var biome_refresh := 0.0
var multiplayer_start_button: Button
var room_code_display: Label
var lan_ip_input: LineEdit
var lan_status: Label
var lan_start_button: Button
var lan_sync_timer := 0.0
var lan_world_save_timer := 0.0
var weather_timer := 0.0
var weather_index := 0
var wetness_level := 0.0
var wet_surface_materials: Array[ShaderMaterial] = []
var weather_label: Label
var rain_particles: GPUParticles3D
var leaf_particles: GPUParticles3D
var dust_particles: GPUParticles3D
var weather_names := ["CÉU LIMPO", "NUBLADO", "CHUVA", "TEMPESTADE"]
var prepared_ground: Array[Vector2i] = []
var cleared_vegetation := 0
var game_world_ready := false
var pending_world_entry := false
var excavation_sites: Array[Dictionary] = []
var world_floor_body: StaticBody3D
var world_terrain_mesh: MeshInstance3D
var world_terrain_material: Material
var world_terrain_size := 90.0
var world_terrain_segments := 320
var underground_root: Node3D
var underground_rock_texture: Texture2D
var terrain_noise: FastNoiseLite

func _ready() -> void:
    # O lobby sempre aparece ao abrir o aplicativo. O mundo é preparado
    # em segundo plano e fica pronto antes de o jogador escolher "JOGAR".
    var file := FileAccess.open("res://game_design.json", FileAccess.READ)
    if file:
        design = JSON.parse_string(file.get_as_text()) as Dictionary
    if FileAccess.file_exists("user://nexora_selected_world.json"):
        var selected_file := FileAccess.open("user://nexora_selected_world.json", FileAccess.READ)
        if selected_file:
            var selected_world = JSON.parse_string(selected_file.get_as_text())
            if selected_world is Dictionary:
                design["world_id"] = str(selected_world.get("world_id", "main"))
                design["world_seed"] = int(selected_world.get("world_seed", 0))
    goal_label = str(design.get("goal_label", "Cristais"))
    goal_interaction = str(design.get("goal_interaction", "touch"))
    # Mostra o lobby no início; após escolher um mundo, entra direto no jogo.
    _build_network_panel()
    _build_lobby()
    call_deferred("_initialize_game_world")

func _initialize_game_world() -> void:
    _build_world()
    survival_enabled = str(design.get("genre", "")) == "sobrevivência"
    if survival_enabled:
        _build_survival_environment()
        _setup_weather()
        _build_settlement()
    _spawn_player()
    _setup_gameplay_systems()
    if survival_enabled:
        _setup_survival_systems()
    _build_hud()
    _apply_graphics_quality()
    _build_inventory_ui()
    _spawn_enemies()
    game_world_ready = true
    if survival_enabled:
        _load_local_survival_world()
    if pending_world_entry and is_instance_valid(lobby_layer):
        lobby_layer.hide()

func _process(delta: float) -> void:
    if survival_enabled:
        local_save_timer += delta
        if local_save_timer >= 10.0:
            local_save_timer = 0.0
            _save_local_survival_world()
        _update_survival(delta)
        _update_temperature(delta)
        _update_farms(delta)
        _update_day_night(delta)
        _update_weather(delta)
        _update_vehicle_condition(delta)
        biome_refresh += delta
        if biome_refresh >= 0.5:
            biome_refresh = 0.0
            _update_biome_hud()
    if multiplayer.multiplayer_peer != null and multiplayer.get_peers().size() > 0 and is_instance_valid(player):
        lan_sync_timer += delta
        if lan_sync_timer >= 0.10:
            lan_sync_timer = 0.0
            rpc("_receive_lan_state", multiplayer.get_unique_id(), player.global_position.x, player.global_position.y, player.global_position.z, player.rotation.y)
        if multiplayer.is_server():
            lan_world_save_timer += delta
            if lan_world_save_timer >= 5.0:
                lan_world_save_timer = 0.0
                _save_lan_world()
                rpc("_receive_lan_world", _capture_multiplayer_world())
    if room_code.is_empty() or network_player_id.is_empty() or not is_instance_valid(player):
        return
    network_sync_timer += delta
    if network_sync_timer >= 0.20 and not network_http.is_requesting():
        network_sync_timer = 0.0
        var state := {
            "player_id": network_player_id,
            "x": player.global_position.x,
            "y": player.global_position.y,
            "z": player.global_position.z,
            "yaw": player.rotation.y
        }
        _network_request("/multiplayer/rooms/%s/state" % room_code, HTTPClient.METHOD_POST, state, "sync")
    if network_is_host:
        world_save_timer += delta
        if world_save_timer >= 5.0 and not network_http.is_requesting():
            world_save_timer = 0.0
            _save_multiplayer_world()
    else:
        world_load_timer += delta
        if world_load_timer >= 5.0 and not network_http.is_requesting():
            world_load_timer = 0.0
            _network_request("/multiplayer/rooms/%s/world?player_id=%s" % [room_code, network_player_id], HTTPClient.METHOD_GET, {}, "sync_world")

func _build_network_panel() -> void:
    network_http = HTTPRequest.new()
    network_http.timeout = 8.0
    network_http.process_mode = Node.PROCESS_MODE_ALWAYS
    network_http.request_completed.connect(_on_network_request_completed)
    add_child(network_http)
    var layer := CanvasLayer.new()
    layer.layer = 30
    layer.process_mode = Node.PROCESS_MODE_ALWAYS
    add_child(layer)
    multiplayer_shade = ColorRect.new()
    multiplayer_shade.color = Color(0.015, 0.025, 0.035, 0.82)
    multiplayer_shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    multiplayer_shade.visible = false
    layer.add_child(multiplayer_shade)
    var center := CenterContainer.new()
    center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    # O container ocupa a tela toda mesmo com o painel fechado.
    # Ignorar o toque aqui permite clicar nos botões do lobby abaixo.
    center.mouse_filter = Control.MOUSE_FILTER_IGNORE
    layer.add_child(center)
    var panel := PanelContainer.new()
    multiplayer_panel = panel
    panel.custom_minimum_size = Vector2(420, 0)
    panel.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
    center.add_child(panel)
    panel.visible = false
    var column := VBoxContainer.new()
    column.add_theme_constant_override("separation", 5)
    panel.add_child(column)
    var heading := Label.new()
    heading.text = "MULTIPLAYER ONLINE • SALA PRIVADA"
    heading.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    heading.add_theme_font_size_override("font_size", 22)
    column.add_child(heading)
    var subheading := Label.new()
    subheading.text = "Jogue com amigos • até 8 jogadores"
    subheading.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    subheading.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    column.add_child(subheading)
    var lan_heading := Label.new()
    lan_heading.text = "MESMO WI-FI"
    lan_heading.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    lan_heading.add_theme_font_size_override("font_size", 18)
    column.add_child(lan_heading)
    var lan_host_button := Button.new()
    lan_host_button.text = "CRIAR MUNDO NA REDE LOCAL"
    lan_host_button.custom_minimum_size.y = 42
    lan_host_button.pressed.connect(_start_lan_host)
    column.add_child(lan_host_button)
    lan_ip_input = LineEdit.new()
    lan_ip_input.placeholder_text = "IP do celular que criou o mundo"
    lan_ip_input.max_length = 45
    lan_ip_input.alignment = HORIZONTAL_ALIGNMENT_CENTER
    column.add_child(lan_ip_input)
    var lan_join_button := Button.new()
    lan_join_button.text = "ENTRAR PELO WI-FI"
    lan_join_button.custom_minimum_size.y = 40
    lan_join_button.pressed.connect(_join_lan_game)
    column.add_child(lan_join_button)
    lan_status = Label.new()
    lan_status.text = "Até 8 celulares na mesma rede Wi-Fi."
    lan_status.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    lan_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    column.add_child(lan_status)
    lan_start_button = Button.new()
    lan_start_button.text = "INICIAR MUNDO LOCAL"
    lan_start_button.disabled = true
    lan_start_button.pressed.connect(_start_lan_game)
    column.add_child(lan_start_button)
    var online_heading := Label.new()
    online_heading.text = "AMIGOS ONLINE • CONVITE POR CÓDIGO"
    online_heading.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    column.add_child(online_heading)
    address_input = LineEdit.new()
    address_input.placeholder_text = "Digite o código de 10 caracteres"
    address_input.max_length = 10
    address_input.alignment = HORIZONTAL_ALIGNMENT_CENTER
    column.add_child(address_input)
    var join_button := Button.new()
    join_button.text = "ENTRAR NA SALA"
    join_button.custom_minimum_size.y = 38
    join_button.pressed.connect(_join_online_room)
    column.add_child(join_button)
    resume_world_button = Button.new()
    resume_world_button.text = "RETOMAR MEU MUNDO SALVO"
    resume_world_button.custom_minimum_size.y = 38
    resume_world_button.pressed.connect(_resume_saved_world)
    column.add_child(resume_world_button)
    network_status = Label.new()
    network_status.text = "Crie uma sala ou digite o código do seu amigo."
    network_status.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    network_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    column.add_child(network_status)
    room_code_display = Label.new()
    room_code_display.text = "SEU CÓDIGO VAI APARECER AQUI"
    room_code_display.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    room_code_display.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    room_code_display.add_theme_font_size_override("font_size", 23)
    room_code_display.custom_minimum_size.y = 52
    column.add_child(room_code_display)
    multiplayer_start_button = Button.new()
    multiplayer_start_button.text = "INICIAR PARTIDA"
    multiplayer_start_button.disabled = true
    multiplayer_start_button.custom_minimum_size.y = 38
    multiplayer_start_button.pressed.connect(_start_multiplayer_game)
    column.add_child(multiplayer_start_button)
    close_room_button = Button.new()
    close_room_button.text = "SALVAR E PAUSAR MUNDO"
    close_room_button.custom_minimum_size.y = 36
    close_room_button.visible = false
    close_room_button.pressed.connect(_close_online_room)
    column.add_child(close_room_button)
    var back_button := Button.new()
    back_button.text = "VOLTAR AO LOBBY"
    back_button.custom_minimum_size.y = 34
    back_button.pressed.connect(func():
        multiplayer_panel.hide()
        multiplayer_shade.hide()
        lobby_layer.show()
    )
    column.add_child(back_button)

func _network_request(path: String, method: int, payload: Dictionary, action: String) -> void:
    if network_http.is_requesting():
        return
    network_action = action
    var headers := PackedStringArray(["Content-Type: application/json"])
    var body := JSON.stringify(payload)
    var error := network_http.request(NEXORA_SERVER_URL + path, headers, method, body)
    if error != OK:
        network_status.text = "Falha ao iniciar conexão. Tente novamente."

func _start_lan_host() -> void:
    var peer := ENetMultiplayerPeer.new()
    var error := peer.create_server(24567, 7)
    if error != OK:
        lan_status.text = "Não foi possível abrir a rede local neste celular."
        return
    multiplayer.multiplayer_peer = peer
    _load_lan_world()
    var addresses := IP.get_local_addresses()
    var local_ip := ""
    for address in addresses:
        if address.begins_with("192.168.") or address.begins_with("10.") or address.begins_with("172."):
            local_ip = address
            break
    lan_status.text = "Mundo aberto! IP para seu amigo: %s • porta 24567" % (local_ip if not local_ip.is_empty() else "veja o IP do Wi-Fi nas configurações")
    lan_start_button.disabled = true

func _join_lan_game() -> void:
    var host_ip := lan_ip_input.text.strip_edges()
    if host_ip.is_empty():
        lan_status.text = "Digite o IP do celular que criou o mundo."
        return
    var peer := ENetMultiplayerPeer.new()
    var error := peer.create_client(host_ip, 24567)
    if error != OK:
        lan_status.text = "Não foi possível conectar. Confira o IP e o mesmo Wi-Fi."
        return
    multiplayer.multiplayer_peer = peer
    lan_status.text = "Conectando ao mundo local..."
    multiplayer.connected_to_server.connect(func():
        lan_status.text = "Conectado! O mundo local está pronto."
        lan_start_button.disabled = false
    , CONNECT_ONE_SHOT)
    multiplayer.connection_failed.connect(func():
        lan_status.text = "Conexão falhou. Confira o IP e a rede Wi-Fi."
    , CONNECT_ONE_SHOT)

func _start_lan_game() -> void:
    if multiplayer.multiplayer_peer == null or multiplayer.get_peers().is_empty():
        lan_status.text = "Espere o outro celular se conectar."
        return
    multiplayer_panel.hide()
    multiplayer_shade.hide()
    lobby_layer.hide()

@rpc("authority", "call_remote", "reliable")
func _receive_lan_world(snapshot: Dictionary) -> void:
    _apply_multiplayer_world(snapshot, false)

func _save_lan_world() -> void:
    var file := FileAccess.open("user://nexora_lan_world.json", FileAccess.WRITE)
    if file:
        file.store_string(JSON.stringify(_capture_multiplayer_world()))

func _load_lan_world() -> void:
    if not FileAccess.file_exists("user://nexora_lan_world.json"):
        return
    var file := FileAccess.open("user://nexora_lan_world.json", FileAccess.READ)
    if file == null:
        return
    var parsed = JSON.parse_string(file.get_as_text())
    if parsed is Dictionary:
        _apply_multiplayer_world(parsed)

func _capture_multiplayer_world() -> Dictionary:
    var snapshot: Dictionary = {
        "player_position": [player.global_position.x, player.global_position.y, player.global_position.z] if is_instance_valid(player) else [0.0, 0.0, 0.0],
        "player_yaw": player.rotation.y if is_instance_valid(player) else 0.0,
        "inventory": inventory.call("to_dict") if is_instance_valid(inventory) else {},
        "hunger": hunger,
        "thirst": thirst,
        "body_temperature": body_temperature,
        "day_clock": day_clock,
        "weather_index": weather_index,
        "wetness_level": wetness_level,
        "night_state": night_state,
        "collected": collected,
        "cleared_vegetation": cleared_vegetation,
        "civilization_level": civilization_level,
        "buildings": [],
        "farms": [],
        "prepared_ground": prepared_ground.map(func(cell): return [cell.x, cell.y]),
        "excavation_sites": excavation_sites.duplicate(true)
    }
    for plot_data in farm_plots:
        var farm_root: Node3D = plot_data.get("root")
        if is_instance_valid(farm_root):
            snapshot["farms"].append({
                "position": [farm_root.global_position.x, farm_root.global_position.y, farm_root.global_position.z],
                "timer": float(plot_data.get("timer", 0.0)),
                "moisture": float(plot_data.get("moisture", 60.0)),
                "grown": bool(plot_data.get("grown", false))
            })
    for piece in get_tree().get_nodes_in_group("survival_buildings"):
        if not is_instance_valid(piece):
            continue
        var visual := piece.get_node_or_null("MeshInstance3D") as MeshInstance3D
        var box: BoxMesh = null
        if is_instance_valid(visual):
            box = visual.mesh as BoxMesh
        if box:
            snapshot["buildings"].append({
                "name": piece.name,
                "position": [piece.global_position.x, piece.global_position.y, piece.global_position.z],
                "rotation": piece.rotation.y,
                "size": [box.size.x, box.size.y, box.size.z]
            })
    return snapshot

@rpc("any_peer", "call_remote", "unreliable")
func _receive_lan_state(peer_id: int, x: float, y: float, z: float, yaw: float) -> void:
    if peer_id == multiplayer.get_unique_id():
        return
    var avatar: Node3D = remote_players.get(peer_id)
    if not is_instance_valid(avatar):
        avatar = Node3D.new()
        avatar.name = "JogadorLocal_%d" % peer_id
        var body := MeshInstance3D.new()
        var capsule := CapsuleMesh.new()
        capsule.radius = 0.42
        capsule.height = 1.8
        body.mesh = capsule
        var material := StandardMaterial3D.new()
        material.albedo_color = Color(0.72, 0.72, 0.72)
        body.material_override = material
        body.position.y = 0.9
        avatar.add_child(body)
        add_child(avatar)
        remote_players[peer_id] = avatar
    avatar.global_position = avatar.global_position.lerp(Vector3(x, y, z), 0.65)
    avatar.rotation.y = yaw

func _start_multiplayer_game() -> void:
    if room_code.is_empty() or remote_players.is_empty():
        network_status.text = "Espere seu amigo entrar na sala antes de começar."
        return
    multiplayer_panel.hide()
    multiplayer_shade.hide()
    lobby_layer.hide()

func _create_online_room() -> void:
    _network_request("/multiplayer/rooms", HTTPClient.METHOD_POST, {}, "create")

func _join_online_room() -> void:
    var code := address_input.text.strip_edges().to_upper()
    if code.length() != 10:
        network_status.text = "Digite o código de 10 caracteres."
        return
    _network_request("/multiplayer/rooms/%s/join" % code, HTTPClient.METHOD_POST, {}, "join")

func _on_network_request_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
    if result != HTTPRequest.RESULT_SUCCESS:
        network_status.text = "Falha na conexão. Confira a internet e tente criar a sala novamente."
        room_code_display.text = "CÓDIGO DA SALA:\nNÃO FOI POSSÍVEL CRIAR"
        return
    var parsed = JSON.parse_string(body.get_string_from_utf8())
    if response_code < 200 or response_code >= 300 or not parsed is Dictionary:
        var detail := str(parsed.get("detail", "Não foi possível conectar.")) if parsed is Dictionary else "Servidor indisponível."
        network_status.text = detail
        room_code_display.text = "CÓDIGO DA SALA:\nERRO AO CRIAR"
        return
    if network_action == "create" or network_action == "join" or network_action == "resume":
        room_code = str(parsed.get("room_code", ""))
        network_player_id = str(parsed.get("player_id", ""))
        network_is_host = bool(parsed.get("is_host", network_action == "create" or network_action == "resume"))
        if network_is_host and parsed.has("host_token"):
            network_host_token = str(parsed.get("host_token", ""))
            var host_config := ConfigFile.new()
            host_config.set_value("multiplayer", "room_code", room_code)
            host_config.set_value("multiplayer", "host_token", network_host_token)
            host_config.save("user://nexora_multiplayer.cfg")
        close_room_button.visible = network_is_host
        resume_world_button.visible = false
        address_input.text = room_code
        if room_code.is_empty():
            room_code_display.text = "CÓDIGO DA SALA:\nNÃO RECEBIDO"
            network_status.text = "O servidor respondeu sem enviar o código. Tente novamente."
            return
        room_code_display.text = "SEU CÓDIGO DA SALA:\n%s" % room_code
        network_status.text = "Compartilhe o código com seus amigos. Até 8 jogadores."
        _network_request("/multiplayer/rooms/%s/world?player_id=%s" % [room_code, network_player_id], HTTPClient.METHOD_GET, {}, "load_world")
        return
    if network_action == "load_world" or network_action == "sync_world":
        var saved_world: Dictionary = parsed.get("world_data", {})
        _apply_multiplayer_world(saved_world)
        if network_action == "load_world":
            network_status.text = "Mundo compartilhado carregado e sincronizado."
        return
    if network_action == "save_world":
        network_status.text = "Mundo salvo na nuvem."
        return
    if network_action == "save_before_pause":
        _network_request("/multiplayer/rooms/%s/close" % room_code, HTTPClient.METHOD_POST,
            {"host_player_id": network_player_id, "host_token": network_host_token}, "close")
        return
    if network_action == "sync":
        var players: Array = parsed.get("players", [])
        var active_ids: Array[String] = []
        for player_data in players:
            var remote_id := str(player_data.get("player_id", ""))
            if remote_id.is_empty():
                continue
            active_ids.append(remote_id)
            _update_online_avatar(player_data)
        for existing_id in remote_players.keys():
            if not active_ids.has(str(existing_id)):
                var stale_avatar: Node3D = remote_players[existing_id]
                if is_instance_valid(stale_avatar):
                    stale_avatar.queue_free()
                remote_players.erase(existing_id)
        var player_count := players.size() + 1
        network_status.text = "Sala %s • %d/8 jogadores conectados." % [room_code, player_count]
        multiplayer_start_button.disabled = players.is_empty()
        return
    if network_action == "close":
        room_code = ""
        network_player_id = ""
        network_is_host = false
        close_room_button.visible = false
        multiplayer_start_button.disabled = true
        network_status.text = "Mundo salvo e pausado. O anfitrião pode retomá-lo depois."
        room_code_display.text = "MUNDO SALVO"
        resume_world_button.visible = true
        return

func _close_online_room() -> void:
    if not network_is_host or room_code.is_empty() or network_player_id.is_empty():
        network_status.text = "Somente o anfitrião pode pausar o mundo."
        return
    _save_local_survival_world()
    _save_multiplayer_world("save_before_pause")

func _resume_saved_world() -> void:
    var host_config := ConfigFile.new()
    var load_error := host_config.load("user://nexora_multiplayer.cfg")
    if load_error != OK:
        network_status.text = "Nenhum mundo salvo neste aparelho."
        return
    var saved_code := str(host_config.get_value("multiplayer", "room_code", ""))
    network_host_token = str(host_config.get_value("multiplayer", "host_token", ""))
    if saved_code.is_empty() or network_host_token.is_empty():
        network_status.text = "Dados do mundo salvo não encontrados."
        return
    room_code = saved_code
    _network_request("/multiplayer/rooms/%s/resume" % room_code, HTTPClient.METHOD_POST,
        {"host_token": network_host_token}, "resume")

func _save_multiplayer_world(next_action: String = "save_world") -> void:
    if not network_is_host or room_code.is_empty() or network_player_id.is_empty():
        return
    var snapshot: Dictionary = _capture_multiplayer_world()
    snapshot["schema_version"] = 2
    snapshot["saved_at"] = Time.get_unix_time_from_system()
    _network_request("/multiplayer/rooms/%s/world" % room_code, HTTPClient.METHOD_POST,
        {"player_id": network_player_id, "host_token": network_host_token, "world_data": snapshot}, next_action)

func _apply_multiplayer_world(snapshot: Dictionary, apply_player_position: bool = true) -> void:
    if snapshot.is_empty():
        return
    var apply_owner_state := (room_code.is_empty() and multiplayer.multiplayer_peer == null) or network_is_host or (multiplayer.multiplayer_peer != null and multiplayer.is_server())
    var position_data: Array = snapshot.get("player_position", [])
    if apply_player_position and apply_owner_state and is_instance_valid(player) and position_data.size() >= 3:
        player.global_position = Vector3(float(position_data[0]), float(position_data[1]), float(position_data[2]))
        player.rotation.y = float(snapshot.get("player_yaw", 0.0))
    if apply_owner_state:
        if is_instance_valid(inventory):
            inventory.call("load_items", snapshot.get("inventory", {}))
            _refresh_inventory_ui()
        hunger = float(snapshot.get("hunger", hunger))
        thirst = float(snapshot.get("thirst", thirst))
        body_temperature = float(snapshot.get("body_temperature", body_temperature))
    prepared_ground.clear()
    for cell_data in snapshot.get("prepared_ground", []):
        if cell_data is Array and cell_data.size() >= 2:
            prepared_ground.append(Vector2i(int(cell_data[0]), int(cell_data[1])))
    excavation_sites.clear()
    for excavation_data in snapshot.get("excavation_sites", []):
        if excavation_data is Dictionary:
            excavation_sites.append(excavation_data.duplicate(true))
    _rebuild_terrain_surface()
    _rebuild_underground_system()
    day_clock = float(snapshot.get("day_clock", day_clock))
    weather_index = int(snapshot.get("weather_index", weather_index))
    wetness_level = float(snapshot.get("wetness_level", wetness_level))
    night_state = bool(snapshot.get("night_state", night_state))
    collected = int(snapshot.get("collected", collected))
    cleared_vegetation = int(snapshot.get("cleared_vegetation", cleared_vegetation))
    civilization_level = int(snapshot.get("civilization_level", civilization_level))
    for old_piece in get_tree().get_nodes_in_group("survival_buildings"):
        old_piece.queue_free()
    for building in snapshot.get("buildings", []):
        var size_data: Array = building.get("size", [3.0, 2.0, 0.2])
        var pos_data: Array = building.get("position", [0.0, 0.0, 0.0])
        if size_data.size() < 3 or pos_data.size() < 3:
            continue
        var piece := StaticBody3D.new()
        piece.name = str(building.get("name", "Construção"))
        var visual := MeshInstance3D.new()
        var box := BoxMesh.new()
        box.size = Vector3(float(size_data[0]), float(size_data[1]), float(size_data[2]))
        visual.mesh = box
        visual.material_override = _material(Color(0.40, 0.25, 0.14))
        piece.add_child(visual)
        var collision := CollisionShape3D.new()
        var shape := BoxShape3D.new()
        shape.size = box.size
        collision.shape = shape
        piece.add_child(collision)
        piece.global_position = Vector3(float(pos_data[0]), float(pos_data[1]), float(pos_data[2]))
        piece.rotation.y = float(building.get("rotation", 0.0))
        piece.add_to_group("survival_buildings")
        if piece.name == "Parede":
            piece.add_to_group("survival_walls")
        add_child(piece)
    for old_farm in farm_plots:
        var old_root: Node3D = old_farm.get("root")
        if is_instance_valid(old_root):
            old_root.queue_free()
    farm_plots.clear()
    for farm_data in snapshot.get("farms", []):
        var farm_position: Array = farm_data.get("position", [0.0, 0.0, 0.0])
        if farm_position.size() < 3:
            continue
        var farm_root := Node3D.new()
        farm_root.name = "Canteiro"
        var soil := MeshInstance3D.new()
        var soil_mesh := BoxMesh.new()
        soil_mesh.size = Vector3(2.2, 0.18, 2.2)
        soil.mesh = soil_mesh
        soil.position.y = 0.09
        soil.material_override = _material(Color(0.25, 0.16, 0.09))
        farm_root.add_child(soil)
        var crop := MeshInstance3D.new()
        var crop_mesh := SphereMesh.new()
        crop_mesh.radius = 0.22
        crop_mesh.height = 0.5
        crop.mesh = crop_mesh
        crop.material_override = _material(Color(0.72, 0.68, 0.20) if bool(farm_data.get("grown", false)) else Color(0.25, 0.55, 0.18))
        farm_root.add_child(crop)
        farm_root.global_position = Vector3(float(farm_position[0]), float(farm_position[1]), float(farm_position[2]))
        add_child(farm_root)
        var timer := float(farm_data.get("timer", 0.0))
        var progress := clampf(timer / 30.0, 0.0, 1.0)
        crop.scale = Vector3.ONE * (0.35 + progress * 1.4)
        crop.position.y = 0.25 + progress * 0.75
        farm_plots.append({
            "root": farm_root,
            "crop": crop,
            "timer": timer,
            "moisture": float(farm_data.get("moisture", 60.0)),
            "grown": bool(farm_data.get("grown", false))
        })

func _update_online_avatar(data: Dictionary) -> void:
    var remote_id := str(data.get("player_id", ""))
    if remote_id.is_empty():
        return
    var avatar: Node3D = remote_players.get(remote_id)
    if not is_instance_valid(avatar):
        avatar = Node3D.new()
        avatar.name = "AmigoOnline_" + remote_id.left(8)
        var body := MeshInstance3D.new()
        var capsule := CapsuleMesh.new()
        capsule.radius = 0.42
        capsule.height = 1.8
        body.mesh = capsule
        var material := StandardMaterial3D.new()
        material.albedo_color = Color(0.25, 0.62, 0.95)
        body.material_override = material
        body.position.y = 0.9
        avatar.add_child(body)
        add_child(avatar)
        remote_players[remote_id] = avatar
    var target_position := Vector3(float(data.get("x", 0.0)), float(data.get("y", 0.0)), float(data.get("z", 0.0)))
    avatar.global_position = avatar.global_position.lerp(target_position, 0.65)
    avatar.rotation.y = float(data.get("yaw", 0.0))

func _build_lobby() -> void:
    lobby_layer = CanvasLayer.new()
    lobby_layer.layer = 20
    lobby_layer.process_mode = Node.PROCESS_MODE_ALWAYS
    add_child(lobby_layer)

    # Lobby cinematográfico monocromático, leve e adaptável ao celular.
    var shade := ColorRect.new()
    shade.color = Color(0.018, 0.022, 0.024, 1.0)
    shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    lobby_layer.add_child(shade)

    var backdrop := ColorRect.new()
    backdrop.color = Color(0.055, 0.064, 0.065, 0.72)
    backdrop.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    backdrop.offset_left = 12.0
    backdrop.offset_top = 12.0
    backdrop.offset_right = -12.0
    backdrop.offset_bottom = -12.0
    lobby_layer.add_child(backdrop)

    var root := VBoxContainer.new()
    root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    root.offset_left = 22.0
    root.offset_top = 24.0
    root.offset_right = -22.0
    root.offset_bottom = -24.0
    root.add_theme_constant_override("separation", 12)
    lobby_layer.add_child(root)

    var top_line := HBoxContainer.new()
    top_line.alignment = BoxContainer.ALIGNMENT_CENTER
    root.add_child(top_line)

    var brand := Label.new()
    brand.text = "N E X O R A"
    brand.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    brand.add_theme_font_size_override("font_size", 22)
    brand.add_theme_color_override("font_color", Color(0.94, 0.95, 0.93))
    top_line.add_child(brand)

    var spacer_top := Control.new()
    spacer_top.size_flags_vertical = Control.SIZE_EXPAND_FILL
    root.add_child(spacer_top)

    var center := CenterContainer.new()
    center.size_flags_vertical = Control.SIZE_EXPAND_FILL
    root.add_child(center)

    var panel := PanelContainer.new()
    var screen_width := get_viewport().get_visible_rect().size.x
    panel.custom_minimum_size = Vector2(minf(520.0, screen_width - 36.0), 0)
    var panel_style := StyleBoxFlat.new()
    panel_style.bg_color = Color(0.035, 0.043, 0.045, 0.98)
    panel_style.border_color = Color(0.31, 0.34, 0.34, 1.0)
    panel_style.set_border_width_all(1)
    panel_style.set_corner_radius_all(18)
    panel_style.content_margin_left = 22.0
    panel_style.content_margin_right = 22.0
    panel_style.content_margin_top = 25.0
    panel_style.content_margin_bottom = 22.0
    panel.add_theme_stylebox_override("panel", panel_style)
    center.add_child(panel)

    var pages := VBoxContainer.new()
    pages.add_theme_constant_override("separation", 13)
    panel.add_child(pages)

    var eyebrow := Label.new()
    eyebrow.text = "SOBREVIVÊNCIA • MUNDO ABERTO"
    eyebrow.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    eyebrow.add_theme_font_size_override("font_size", 11)
    eyebrow.add_theme_color_override("font_color", Color(0.62, 0.66, 0.65))
    pages.add_child(eyebrow)

    var title := Label.new()
    title.text = str(design.get("title", "NEXORA SURVIVAL")).to_upper()
    title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    title.add_theme_font_size_override("font_size", 31)
    title.add_theme_color_override("font_color", Color(0.97, 0.97, 0.94))
    pages.add_child(title)

    var subtitle := Label.new()
    subtitle.text = "EXPLORE. CONSTRUA. SOBREVIVA."
    subtitle.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    subtitle.add_theme_font_size_override("font_size", 12)
    subtitle.add_theme_color_override("font_color", Color(0.69, 0.72, 0.70))
    pages.add_child(subtitle)
    pages.add_child(HSeparator.new())

    var home := VBoxContainer.new()
    home.add_theme_constant_override("separation", 10)
    pages.add_child(home)

    var play := Button.new()
    play.text = "JOGAR"
    play.custom_minimum_size = Vector2(0, 104)
    play.add_theme_font_size_override("font_size", 27)
    _style_lobby_button(play, true)
    home.add_child(play)

    var wardrobe := Button.new()
    wardrobe.text = "VESTIÁRIO"
    wardrobe.custom_minimum_size.y = 52
    wardrobe.add_theme_font_size_override("font_size", 17)
    _style_lobby_button(wardrobe, false)
    wardrobe.pressed.connect(_open_outfit_menu)
    home.add_child(wardrobe)

    var friends := Button.new()
    friends.text = "MULTIPLAYER"
    friends.custom_minimum_size.y = 52
    friends.add_theme_font_size_override("font_size", 17)
    _style_lobby_button(friends, false)
    home.add_child(friends)

    var worlds := VBoxContainer.new()
    worlds.add_theme_constant_override("separation", 9)
    worlds.visible = false
    pages.add_child(worlds)

    var world_title := Label.new()
    world_title.text = "SELECIONAR MUNDO"
    world_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    world_title.add_theme_font_size_override("font_size", 22)
    world_title.add_theme_color_override("font_color", Color(0.95, 0.96, 0.93))
    worlds.add_child(world_title)

    var world_hint := Label.new()
    world_hint.text = "Continue sua aventura ou crie um novo mapa."
    world_hint.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    world_hint.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    world_hint.add_theme_color_override("font_color", Color(0.68, 0.71, 0.69))
    worlds.add_child(world_hint)

    var main_world := Button.new()
    main_world.text = "MUNDO PRINCIPAL\nContinuar aventura"
    main_world.custom_minimum_size.y = 68
    main_world.add_theme_font_size_override("font_size", 17)
    _style_lobby_button(main_world, true)
    main_world.pressed.connect(func(): _select_survival_world("main", 0))
    worlds.add_child(main_world)

    for saved_world in _load_survival_world_catalog():
        if not saved_world is Dictionary or str(saved_world.get("id", "main")) == "main":
            continue
        var saved_id := str(saved_world.get("id", ""))
        var saved_seed := int(saved_world.get("seed", 0))
        var saved_button := Button.new()
        saved_button.text = str(saved_world.get("name", "Mundo salvo"))
        saved_button.custom_minimum_size.y = 58
        saved_button.add_theme_font_size_override("font_size", 16)
        _style_lobby_button(saved_button, false)
        saved_button.pressed.connect(_select_survival_world.bind(saved_id, saved_seed))
        worlds.add_child(saved_button)

    var create_world := Button.new()
    create_world.text = "+  CRIAR NOVO MAPA"
    create_world.custom_minimum_size.y = 58
    create_world.add_theme_font_size_override("font_size", 17)
    _style_lobby_button(create_world, false)
    create_world.pressed.connect(_create_survival_world)
    worlds.add_child(create_world)

    var world_status := Label.new()
    world_status.text = "Seu mundo principal permanece salvo."
    world_status.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    world_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    world_status.add_theme_font_size_override("font_size", 11)
    world_status.add_theme_color_override("font_color", Color(0.62, 0.66, 0.64))
    worlds.add_child(world_status)

    var modes := VBoxContainer.new()
    modes.add_theme_constant_override("separation", 10)
    modes.visible = false
    pages.add_child(modes)

    var multiplayer_title := Label.new()
    multiplayer_title.text = "JOGAR COM AMIGOS"
    multiplayer_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    multiplayer_title.add_theme_font_size_override("font_size", 22)
    multiplayer_title.add_theme_color_override("font_color", Color(0.95, 0.96, 0.93))
    modes.add_child(multiplayer_title)

    var host := Button.new()
    host.text = "CRIAR MUNDO MULTIPLAYER"
    host.custom_minimum_size.y = 60
    _style_lobby_button(host, true)
    host.pressed.connect(func():
        lobby_layer.show()
        multiplayer_shade.show()
        multiplayer_panel.show()
        network_status.text = "Escolha Wi-Fi local ou convite online."
        room_code_display.text = "SEU CÓDIGO VAI APARECER AQUI"
        multiplayer_start_button.disabled = true
        lan_start_button.disabled = true
        _create_online_room()
    )
    modes.add_child(host)

    var join := Button.new()
    join.text = "ENTRAR COM CÓDIGO"
    join.custom_minimum_size.y = 56
    _style_lobby_button(join, false)
    join.pressed.connect(func():
        lobby_layer.show()
        multiplayer_shade.show()
        multiplayer_panel.show()
        network_status.text = "Digite o código do mundo do seu amigo."
        room_code_display.text = "AGUARDANDO CÓDIGO DA SALA"
        address_input.text = ""
        multiplayer_start_button.disabled = true
    )
    modes.add_child(join)

    var back_modes := Button.new()
    back_modes.text = "VOLTAR"
    _style_lobby_button(back_modes, false)
    back_modes.pressed.connect(func(): modes.hide(); home.show())
    modes.add_child(back_modes)

    var back_worlds := Button.new()
    back_worlds.text = "VOLTAR"
    _style_lobby_button(back_worlds, false)
    back_worlds.pressed.connect(func(): worlds.hide(); home.show())
    worlds.add_child(back_worlds)

    play.pressed.connect(_switch_lobby_page.bind(home, worlds))
    friends.pressed.connect(_switch_lobby_page.bind(home, modes))

    var footer := Label.new()
    footer.text = "NEXORA SURVIVAL  •  SOBREVIVA AO SEU MUNDO"
    footer.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    footer.add_theme_font_size_override("font_size", 10)
    footer.add_theme_color_override("font_color", Color(0.48, 0.52, 0.51))
    root.add_child(footer)


func _style_lobby_button(button: Button, primary: bool) -> void:
    var normal := StyleBoxFlat.new()
    normal.bg_color = Color(0.88, 0.89, 0.86, 1.0) if primary else Color(0.09, 0.105, 0.105, 1.0)
    normal.border_color = Color(0.96, 0.97, 0.94, 1.0) if primary else Color(0.28, 0.31, 0.30, 1.0)
    normal.set_border_width_all(1)
    normal.set_corner_radius_all(11)
    normal.content_margin_left = 16.0
    normal.content_margin_right = 16.0
    var hover := normal.duplicate() as StyleBoxFlat
    hover.bg_color = Color(1.0, 1.0, 0.97, 1.0) if primary else Color(0.16, 0.18, 0.18, 1.0)
    var pressed := normal.duplicate() as StyleBoxFlat
    pressed.bg_color = Color(0.70, 0.73, 0.70, 1.0) if primary else Color(0.055, 0.065, 0.065, 1.0)
    button.add_theme_stylebox_override("normal", normal)
    button.add_theme_stylebox_override("hover", hover)
    button.add_theme_stylebox_override("pressed", pressed)
    button.add_theme_color_override("font_color", Color(0.045, 0.052, 0.05) if primary else Color(0.93, 0.94, 0.91))
    button.add_theme_color_override("font_hover_color", Color(0.025, 0.03, 0.03) if primary else Color.WHITE)
    button.add_theme_color_override("font_pressed_color", Color(0.08, 0.09, 0.08) if primary else Color(0.82, 0.84, 0.81))


func _switch_lobby_page(current_page: Control, next_page: Control) -> void:
    if not is_instance_valid(current_page) or not is_instance_valid(next_page):
        return
    current_page.hide()
    next_page.show()
    next_page.queue_redraw()


func _load_survival_world_catalog() -> Array:
    if not FileAccess.file_exists("user://nexora_worlds.json"):
        return [{"id": "main", "name": "Mundo Principal", "seed": 0}]
    var file := FileAccess.open("user://nexora_worlds.json", FileAccess.READ)
    if file == null:
        return [{"id": "main", "name": "Mundo Principal", "seed": 0}]
    var parsed = JSON.parse_string(file.get_as_text())
    if parsed is Array:
        var worlds: Array = parsed
        var found_main := false
        for item in worlds:
            if item is Dictionary and str(item.get("id", "")) == "main":
                found_main = true
        if not found_main:
            worlds.push_front({"id": "main", "name": "Mundo Principal", "seed": 0})
        return worlds
    return [{"id": "main", "name": "Mundo Principal", "seed": 0}]


func _save_survival_world_catalog(worlds: Array) -> void:
    var file := FileAccess.open("user://nexora_worlds.json", FileAccess.WRITE)
    if file:
        file.store_string(JSON.stringify(worlds))


func _create_survival_world() -> void:
    var worlds := _load_survival_world_catalog()
    var world_id := "world_%d_%d" % [Time.get_unix_time_from_system(), randi_range(1000, 9999)]
    var seed_value := randi()
    worlds.append({"id": world_id, "name": "Novo Mundo %d" % worlds.size(), "seed": seed_value})
    _save_survival_world_catalog(worlds)
    _select_survival_world(world_id, seed_value)


func _select_survival_world(world_id: String, seed_value: int) -> void:
    design["world_id"] = world_id
    design["world_seed"] = seed_value
    var file := FileAccess.open("user://nexora_selected_world.json", FileAccess.WRITE)
    if file:
        file.store_string(JSON.stringify({"world_id": world_id, "world_seed": seed_value}))
    # A seleção pode acontecer enquanto o mapa ainda está sendo montado.
    # Nesse caso, aguarda a inicialização terminar antes de revelar a partida.
    pending_world_entry = true
    if game_world_ready and is_instance_valid(lobby_layer):
        lobby_layer.hide()


func _open_outfit_menu() -> void:
    var menu := AcceptDialog.new()
    menu.title = "VESTIÁRIO • ESCOLHA SUA ROUPA"
    menu.dialog_text = "Escolha um conjunto para seu personagem:"
    menu.ok_button_text = "FECHAR"
    var list := VBoxContainer.new()
    menu.add_child(list)
    var outfits := [
        {"name": "AVENTUREIRO", "top": Color(0.20, 0.34, 0.24), "legs": Color(0.12, 0.15, 0.18), "hair": Color(0.12, 0.075, 0.045)},
        {"name": "EXPLORADOR", "top": Color(0.68, 0.48, 0.25), "legs": Color(0.25, 0.22, 0.17), "hair": Color(0.20, 0.12, 0.07)},
        {"name": "SOBREVIVENTE", "top": Color(0.24, 0.30, 0.40), "legs": Color(0.08, 0.09, 0.12), "hair": Color(0.055, 0.045, 0.035)},
        {"name": "TRILHEIRO", "top": Color(0.48, 0.18, 0.14), "legs": Color(0.18, 0.16, 0.14), "hair": Color(0.32, 0.20, 0.11)}
    ]
    for outfit in outfits:
        var choice := Button.new()
        choice.text = str(outfit["name"])
        choice.custom_minimum_size.y = 44
        choice.pressed.connect(func():
            if is_instance_valid(player):
                player.call("set_outfit", outfit["top"], outfit["legs"], outfit["hair"])
            menu.hide()
        )
        list.add_child(choice)
    add_child(menu)
    menu.popup_centered(Vector2i(340, 320))

func _build_inventory_ui() -> void:
    var layer := CanvasLayer.new()
    layer.layer = 20
    add_child(layer)

    var toggle := Button.new()
    toggle.text = "INVENTÁRIO"
    toggle.position = Vector2(18, 205)
    toggle.custom_minimum_size = Vector2(126, 46)
    layer.add_child(toggle)

    var backdrop := ColorRect.new()
    backdrop.color = Color(0.015, 0.02, 0.025, 0.88)
    backdrop.anchor_right = 1.0
    backdrop.anchor_bottom = 1.0
    backdrop.visible = false
    layer.add_child(backdrop)

    inventory_panel = PanelContainer.new()
    inventory_panel.anchor_right = 1.0
    inventory_panel.anchor_bottom = 1.0
    inventory_panel.offset_left = 10.0
    inventory_panel.offset_top = 10.0
    inventory_panel.offset_right = -10.0
    inventory_panel.offset_bottom = -10.0
    inventory_panel.visible = false
    var panel_style := StyleBoxFlat.new()
    panel_style.bg_color = Color(0.075, 0.085, 0.09, 0.99)
    panel_style.border_color = Color(0.42, 0.45, 0.46, 1.0)
    panel_style.set_border_width_all(2)
    panel_style.set_corner_radius_all(8)
    panel_style.content_margin_left = 12.0
    panel_style.content_margin_right = 12.0
    panel_style.content_margin_top = 10.0
    panel_style.content_margin_bottom = 10.0
    inventory_panel.add_theme_stylebox_override("panel", panel_style)
    layer.add_child(inventory_panel)

    var column := VBoxContainer.new()
    column.add_theme_constant_override("separation", 8)
    inventory_panel.add_child(column)

    var header := HBoxContainer.new()
    column.add_child(header)
    var heading := Label.new()
    heading.text = "INVENTÁRIO"
    heading.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    heading.add_theme_font_size_override("font_size", 24)
    header.add_child(heading)
    var close_button := Button.new()
    close_button.text = "FECHAR  ✕"
    close_button.custom_minimum_size = Vector2(104, 42)
    header.add_child(close_button)

    var divider := HSeparator.new()
    column.add_child(divider)

    var armor_title := Label.new()
    armor_title.text = "EQUIPAMENTO"
    armor_title.add_theme_font_size_override("font_size", 16)
    column.add_child(armor_title)
    var armor_grid := GridContainer.new()
    armor_grid.columns = 4
    armor_grid.add_theme_constant_override("h_separation", 5)
    armor_grid.add_theme_constant_override("v_separation", 5)
    column.add_child(armor_grid)
    for slot in ["Capacete", "Peitoral", "Calças", "Botas"]:
        var armor_button := Button.new()
        armor_button.custom_minimum_size = Vector2(0, 54)
        armor_button.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        armor_button.text = slot + "\nVazio"
        armor_grid.add_child(armor_button)
        armor_slot_buttons[slot] = armor_button

    var items_header := HBoxContainer.new()
    column.add_child(items_header)
    var items_title := Label.new()
    items_title.text = "MOCHILA"
    items_title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    items_title.add_theme_font_size_override("font_size", 17)
    items_header.add_child(items_title)
    var capacity_label := Label.new()
    capacity_label.text = "27 espaços"
    items_header.add_child(capacity_label)

    var grid_scroll := ScrollContainer.new()
    grid_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
    grid_scroll.custom_minimum_size = Vector2(0, 220)
    grid_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
    column.add_child(grid_scroll)

    inventory_grid = GridContainer.new()
    inventory_grid.columns = 6
    inventory_grid.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    inventory_grid.add_theme_constant_override("h_separation", 5)
    inventory_grid.add_theme_constant_override("v_separation", 5)
    grid_scroll.add_child(inventory_grid)
    inventory_slots.clear()
    for i in range(27):
        var item_button := Button.new()
        item_button.custom_minimum_size = Vector2(0, 54)
        item_button.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        item_button.text = " "
        item_button.disabled = true
        inventory_grid.add_child(item_button)
        item_button.pressed.connect(_on_inventory_slot_pressed.bind(i))
        inventory_slots.append(item_button)

    inventory_label = Label.new()
    inventory_label.text = "Selecione um item para ver detalhes ou equipar."
    inventory_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    inventory_label.custom_minimum_size = Vector2(0, 34)
    column.add_child(inventory_label)

    var craft_armor := Button.new()
    craft_armor.text = "FABRICAR CONJUNTO DE COURO"
    craft_armor.custom_minimum_size = Vector2(0, 48)
    craft_armor.pressed.connect(_craft_armor_set)
    column.add_child(craft_armor)

    toggle.pressed.connect(func():
        var opening := not inventory_panel.visible
        inventory_panel.visible = opening
        backdrop.visible = opening
        toggle.visible = not opening
        _refresh_inventory_ui()
    )
    close_button.pressed.connect(func():
        inventory_panel.hide()
        backdrop.hide()
        toggle.show()
    )
    backdrop.gui_input.connect(func(event: InputEvent):
        if event is InputEventScreenTouch and event.pressed:
            inventory_panel.hide()
            backdrop.hide()
            toggle.show()
    )
    _refresh_inventory_ui()

func _refresh_inventory_ui() -> void:
    if not is_instance_valid(inventory_label) or not is_instance_valid(inventory):
        return
    var data: Dictionary = inventory.call("to_dict")
    var items: Dictionary = data.get("items", {})
    var names: Array = items.keys()
    names.sort()
    for i in range(inventory_slots.size()):
        var slot_button: Button = inventory_slots[i]
        if i < names.size():
            var item_name := str(names[i])
            slot_button.text = item_name.left(3) + "\\n" + str(items[item_name])
            slot_button.tooltip_text = item_name
            slot_button.set_meta("item_name", item_name)
            slot_button.disabled = false
        else:
            slot_button.text = "—"
            slot_button.tooltip_text = "Espaço vazio"
            slot_button.set_meta("item_name", "")
            slot_button.disabled = true
    var equipment: Dictionary = data.get("equipment", {})
    for slot in armor_slot_buttons.keys():
        var equipped := str(equipment.get(slot, ""))
        var button: Button = armor_slot_buttons[slot]
        button.text = str(slot) + ": " + (equipped if not equipped.is_empty() else "vazio")

func _on_inventory_slot_pressed(slot_index: int) -> void:
    if slot_index < 0 or slot_index >= inventory_slots.size():
        return
    var item_name := str(inventory_slots[slot_index].get_meta("item_name", ""))
    if item_name.is_empty():
        return
    if inventory.call("equip_item", item_name):
        inventory_label.text = item_name + " equipado!"
        _refresh_inventory_ui()
        _save_inventory_progress()
    else:
        inventory_label.text = item_name + "  •  quantidade: " + str(inventory.call("get_count", item_name))

func _craft_refinery() -> void:
    if inventory.call("get_count", "Refinaria") > 0:
        win_label.text = "Você já possui uma refinaria."
        return
    if inventory.call("get_count", "Ferro") < 8 or inventory.call("get_count", "Pedra") < 12 or inventory.call("get_count", "Madeira") < 6:
        win_label.text = "Para montar a refinaria: 8 ferros, 12 pedras e 6 madeiras."
        return
    inventory.call("add_item", "Ferro", -8)
    inventory.call("add_item", "Pedra", -12)
    inventory.call("add_item", "Madeira", -6)
    inventory.call("add_item", "Refinaria", 1)
    win_label.text = "Refinaria montada! Agora você pode processar petróleo."
    _refresh_inventory_ui()
    _save_inventory_progress()
    _save_multiplayer_world()

func _refine_petroleum(fuel_type: String) -> void:
    if inventory.call("get_count", "Refinaria") <= 0:
        win_label.text = "Monte uma refinaria primeiro."
        return
    if inventory.call("get_count", "Petróleo") < 2:
        win_label.text = "Você precisa de 2 unidades de petróleo."
        return
    inventory.call("add_item", "Petróleo", -2)
    if fuel_type == "Gasolina":
        inventory.call("add_item", "Gasolina", 3)
        win_label.text = "Refino concluído: 3 unidades de gasolina."
    else:
        inventory.call("add_item", "Diesel", 3)
        win_label.text = "Refino concluído: 3 unidades de diesel."
    _refresh_inventory_ui()
    _save_inventory_progress()
    _save_multiplayer_world()

func _craft_armor_set() -> void:
    if inventory.call("get_count", "Pedra") < 8 or inventory.call("get_count", "Madeira") < 4:
        inventory_label.text = "Precisa de 8 pedras e 4 madeiras para fabricar o conjunto."
        return
    inventory.call("add_item", "Pedra", -8)
    inventory.call("add_item", "Madeira", -4)
    for piece in ["Capacete de couro", "Peitoral de couro", "Calças de couro", "Botas de couro"]:
        inventory.call("add_item", piece, 1)
    inventory_label.text = "Conjunto criado! Toque nas peças para equipar."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _setup_gameplay_systems() -> void:
    inventory = Node.new()
    inventory.name = "Inventory"
    inventory.set_script(INVENTORY_SCRIPT)
    add_child(inventory)

    quest_manager = Node.new()
    quest_manager.name = "QuestManager"
    quest_manager.set_script(QUEST_SCRIPT)
    quest_manager.call("configure", int(design.get("goal_count", 5)))
    quest_manager.connect("quest_completed", Callable(self, "_on_quest_completed"))
    add_child(quest_manager)

    var active_world_id := str(design.get("world_id", "main"))
    var previous := SAVE_SCRIPT.load_session(active_world_id)
    if previous.get("game_title", "") == design.get("title", ""):
        inventory.call("load_items", previous.get("inventory", {}))

func _local_survival_save_path() -> String:
    var world_id := str(design.get("world_id", "main")).replace("/", "_").replace("\\", "_")
    return "user://nexora_survival_%s_world.json" % world_id

func _save_local_survival_world() -> void:
    if not survival_enabled or not game_world_ready:
        return
    var snapshot := _capture_multiplayer_world()
    snapshot["world_id"] = str(design.get("world_id", "main"))
    snapshot["game_title"] = str(design.get("title", "NEXORA SURVIVAL"))
    snapshot["saved_at"] = Time.get_unix_time_from_system()
    var file := FileAccess.open(_local_survival_save_path(), FileAccess.WRITE)
    if file:
        file.store_string(JSON.stringify(snapshot))

func _load_local_survival_world() -> void:
    var path := _local_survival_save_path()
    if not FileAccess.file_exists(path):
        return
    var file := FileAccess.open(path, FileAccess.READ)
    if file == null:
        return
    var parsed = JSON.parse_string(file.get_as_text())
    if parsed is Dictionary and str(parsed.get("world_id", "")) == str(design.get("world_id", "main")):
        _apply_multiplayer_world(parsed)

func _spawn_enemies() -> void:
    # Sobrevivência usa fauna natural; não deve gerar zumbis ou inimigos artificiais.
    if not ["rpg", "aventura", "terror"].has(str(design.get("genre", ""))):
        return
    var rng := RandomNumberGenerator.new()
    rng.randomize()
    var zombie_mode := str(design.get("genre", "")) == "terror"
    var enemy_count := 4
    for i in range(enemy_count):
        var enemy := CharacterBody3D.new()
        enemy.name = "Zumbi_%d" % i if zombie_mode else "Enemy_%d" % i
        enemy.set_script(ENEMY_SCRIPT)
        enemy.set("target", player)
        enemy.set("is_zombie", zombie_mode)
        if zombie_mode:
            zombie_nodes.append(enemy)
            enemy.set("night_active", night_state)
        var spawn_x := rng.randf_range(-38.0, 38.0)
        var spawn_z := rng.randf_range(-38.0, 38.0)
        if Vector2(spawn_x, spawn_z).length() < 13.0:
            spawn_x += 22.0 if spawn_x >= 0.0 else -22.0
        enemy.position = Vector3(spawn_x, 1.0, spawn_z)
        add_child(enemy)
        if zombie_mode:
            enemy.call_deferred("set_night_active", night_state)

func _setup_weather() -> void:
    # Chuva local com partículas leves; o clima muda durante a partida.
    rain_particles = GPUParticles3D.new()
    rain_particles.name = "Chuva"
    rain_particles.amount = 420
    rain_particles.lifetime = 1.35
    rain_particles.emitting = false
    rain_particles.visibility_aabb = AABB(Vector3(-28, -18, -28), Vector3(56, 36, 56))
    var process_material := ParticleProcessMaterial.new()
    process_material.direction = Vector3(0.0, -1.0, 0.0)
    process_material.gravity = Vector3(0.0, -24.0, 0.0)
    process_material.initial_velocity_min = 17.0
    process_material.initial_velocity_max = 23.0
    process_material.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
    process_material.emission_box_extents = Vector3(24.0, 0.0, 24.0)
    rain_particles.process_material = process_material
    var rain_mesh := QuadMesh.new()
    rain_mesh.size = Vector2(0.025, 0.42)
    var rain_material := StandardMaterial3D.new()
    rain_material.albedo_color = Color(0.62, 0.76, 0.88, 0.62)
    rain_material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
    rain_material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
    rain_mesh.material = rain_material
    rain_particles.draw_pass_1 = rain_mesh
    add_child(rain_particles)

    # Folhas leves carregadas pelo vento para dar vida às florestas.
    leaf_particles = GPUParticles3D.new()
    leaf_particles.name = "Folhas_ao_Vento"
    leaf_particles.amount = 42
    leaf_particles.lifetime = 7.0
    leaf_particles.emitting = true
    leaf_particles.visibility_aabb = AABB(Vector3(-30, -12, -30), Vector3(60, 24, 60))
    var leaf_process := ParticleProcessMaterial.new()
    leaf_process.direction = Vector3(1.0, -0.12, 0.25)
    leaf_process.spread = 38.0
    leaf_process.gravity = Vector3(0.8, -0.5, 0.0)
    leaf_process.initial_velocity_min = 0.35
    leaf_process.initial_velocity_max = 1.25
    leaf_process.angular_velocity_min = -1.2
    leaf_process.angular_velocity_max = 1.2
    leaf_process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
    leaf_process.emission_box_extents = Vector3(25.0, 7.0, 25.0)
    leaf_particles.process_material = leaf_process
    var leaf_mesh := QuadMesh.new()
    leaf_mesh.size = Vector2(0.12, 0.075)
    var leaf_material := StandardMaterial3D.new()
    leaf_material.albedo_color = Color(0.42, 0.62, 0.22, 0.88)
    leaf_material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
    leaf_material.shading_mode = BaseMaterial3D.SHADING_MODE_PER_PIXEL
    leaf_material.cull_mode = BaseMaterial3D.CULL_DISABLED
    leaf_mesh.material = leaf_material
    leaf_particles.draw_pass_1 = leaf_mesh
    add_child(leaf_particles)

    # Poeira volumétrica: só recebe luz direta; as sombras da copa/estruturas
    # recortam as partículas e simulam feixes de sol e luz entrando por aberturas.
    dust_particles = GPUParticles3D.new()
    dust_particles.name = "Poeira_em_Feixes_de_Luz"
    dust_particles.amount = 180
    dust_particles.lifetime = 12.0
    dust_particles.explosiveness = 0.0
    dust_particles.randomness = 0.72
    dust_particles.emitting = true
    dust_particles.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
    dust_particles.visibility_aabb = AABB(Vector3(-24, -7, -24), Vector3(48, 16, 48))
    var dust_process := ParticleProcessMaterial.new()
    dust_process.direction = Vector3(0.18, 0.12, 0.08)
    dust_process.spread = 32.0
    dust_process.gravity = Vector3(0.0, -0.012, 0.0)
    dust_process.initial_velocity_min = 0.012
    dust_process.initial_velocity_max = 0.055
    dust_process.angular_velocity_min = -0.08
    dust_process.angular_velocity_max = 0.08
    dust_process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
    dust_process.emission_box_extents = Vector3(20.0, 5.0, 20.0)
    # O campo de turbulência do ParticleProcessMaterial gera deriva orgânica
    # em 3D, com influência baixa para manter a poeira lenta e suspensa.
    dust_process.turbulence_enabled = true
    dust_process.turbulence_noise_strength = 0.42
    dust_process.turbulence_noise_scale = 0.34
    dust_process.turbulence_noise_speed = Vector3(0.025, 0.018, 0.021)
    dust_process.turbulence_influence_min = 0.18
    dust_process.turbulence_influence_max = 0.42
    dust_particles.process_material = dust_process
    var dust_mesh := SphereMesh.new()
    dust_mesh.radius = 0.012
    dust_mesh.height = 0.024
    var dust_shader := Shader.new()
    dust_shader.code = """
shader_type spatial;
render_mode blend_mix, depth_draw_never, cull_disabled;
uniform sampler2D depth_texture : hint_depth_texture, repeat_disable, filter_nearest;
uniform float soft_distance = 0.72;
uniform float dust_opacity = 0.22;

void fragment() {
    float scene_depth = textureLod(depth_texture, SCREEN_UV, 0.0).r;
    vec4 scene_view = INV_PROJECTION_MATRIX * vec4(SCREEN_UV * 2.0 - 1.0, scene_depth, 1.0);
    scene_view.xyz /= max(scene_view.w, 0.0001);
    float scene_linear_depth = -scene_view.z;
    float particle_linear_depth = -VERTEX.z;
    float soft_fade = clamp((scene_linear_depth - particle_linear_depth) / soft_distance, 0.0, 1.0);
    ALBEDO = vec3(0.0);
    ALPHA = dust_opacity * soft_fade;
    ROUGHNESS = 1.0;
}

void light() {
    if (LIGHT_IS_DIRECTIONAL) {
        float direct_light = max(dot(normalize(NORMAL), normalize(LIGHT)), 0.0);
        DIFFUSE_LIGHT += LIGHT_COLOR * direct_light * ATTENUATION;
    }
}
"""
    var dust_material := ShaderMaterial.new()
    dust_material.shader = dust_shader
    dust_material.set_shader_parameter("soft_distance", 0.72)
    dust_material.set_shader_parameter("dust_opacity", 0.22)
    dust_mesh.material = dust_material
    dust_particles.draw_pass_1 = dust_mesh
    add_child(dust_particles)

    weather_timer = 0.0
    weather_index = 0

func _update_weather(delta: float) -> void:
    # A superfície demora alguns segundos para molhar e seca gradualmente.
    var target_wetness := 0.0
    if weather_index == 1:
        target_wetness = 0.08
    elif weather_index == 2:
        target_wetness = 0.72
    elif weather_index >= 3:
        target_wetness = 1.0
    wetness_level = move_toward(wetness_level, target_wetness, delta * 0.12)
    for wet_material in wet_surface_materials:
        if is_instance_valid(wet_material):
            wet_material.set_shader_parameter("wetness", wetness_level)
    weather_timer += delta
    if weather_timer >= 150.0:
        weather_timer = 0.0
        weather_index = (weather_index + 1) % weather_names.size()
        if is_instance_valid(weather_label):
            weather_label.text = "CLIMA: " + weather_names[weather_index]
        if is_instance_valid(rain_particles):
            rain_particles.emitting = weather_index >= 2
            rain_particles.amount = 420 if weather_index == 2 else 760
        if is_instance_valid(world_environment):
            var env := world_environment.environment
            env.fog_density = 0.008 if weather_index == 0 else (0.012 if weather_index == 1 else 0.022)
            env.fog_light_color = Color(0.48, 0.57, 0.52) if weather_index < 2 else Color(0.28, 0.34, 0.40)
            env.ambient_light_energy = 1.0 if weather_index == 0 else (0.78 if weather_index == 1 else 0.58)
        if is_instance_valid(world_sun):
            world_sun.light_energy = 1.05 if weather_index == 0 else (0.78 if weather_index == 1 else 0.48)
    if is_instance_valid(player):
        if is_instance_valid(rain_particles) and rain_particles.emitting:
            rain_particles.global_position = player.global_position + Vector3(0.0, 12.0, 0.0)
        if is_instance_valid(leaf_particles):
            leaf_particles.global_position = player.global_position + Vector3(0.0, 5.0, 0.0)
        if is_instance_valid(dust_particles):
            dust_particles.global_position = player.global_position + Vector3(0.0, 0.8, 0.0)

func _update_day_night(delta: float) -> void:
    # Ciclo pedido para o mundo: 20 minutos de dia e 10 minutos de noite.
    day_clock = fmod(day_clock + delta, 1800.0)
    var should_be_night := day_clock >= 1200.0
    if should_be_night != night_state:
        night_state = should_be_night
        for zombie in zombie_nodes:
            if is_instance_valid(zombie) and zombie.has_method("set_night_active"):
                zombie.call("set_night_active", night_state)
    var night_progress := clampf((day_clock - 1200.0) / 600.0, 0.0, 1.0) if night_state else 0.0
    var daylight := 1.0 - smoothstep(0.0, 1.0, absf(day_clock - 600.0) / 600.0)
    if is_instance_valid(world_sun):
        world_sun.light_energy = 1.05 if not night_state else 0.10
        world_sun.light_color = Color(1.0, 0.91, 0.76) if not night_state else Color(0.30, 0.38, 0.58)
    if is_instance_valid(world_environment):
        world_environment.environment.ambient_light_energy = 1.0 if not night_state else 0.28
        world_environment.environment.fog_light_color = Color(0.48, 0.57, 0.52) if not night_state else Color(0.10, 0.14, 0.22)
    if is_instance_valid(day_night_label):
        day_night_label.text = "NOITE" if night_state else "DIA"
    if is_instance_valid(world_sun):
        var sun_angle := lerpf(-8.0, -172.0, day_clock / 1800.0)
        world_sun.rotation_degrees.x = sun_angle
        if night_state:
            world_sun.light_energy = lerpf(0.10, 0.035, night_progress)
        else:
            world_sun.light_energy = lerpf(0.32, 1.18, daylight)
        world_sun.light_color = Color(1.0, 0.72, 0.48).lerp(Color(1.0, 0.96, 0.86), daylight)
    if is_instance_valid(world_environment):
        var sky_env := world_environment.environment
        sky_env.ambient_light_energy = 0.24 if night_state else lerpf(0.62, 1.08, daylight)

func _toggle_pause() -> void:
    get_tree().paused = not get_tree().paused
    pause_button.text = "VOLTAR" if get_tree().paused else "PAUSAR"

func get_armor_defense() -> int:
    if is_instance_valid(inventory):
        return int(inventory.call("get_armor_defense"))
    return 0

func _on_player_health_changed(value: int) -> void:
    health_label.text = "Vida: %d" % value
    if value <= 0:
        win_label.text = "FIM DE JOGO"

func _on_quest_completed() -> void:
    win_label.text = "OBJETIVO CONCLUÍDO! — MISSÃO CONCLUÍDA!"

func _water_material(base_color: Color, opacity: float = 0.88) -> ShaderMaterial:
    var shader := Shader.new()
    shader.code = """
shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_disabled, diffuse_burley, specular_schlick_ggx;
uniform vec4 water_color : source_color = vec4(0.08, 0.34, 0.48, 0.88);
uniform float opacity : hint_range(0.1, 1.0) = 0.88;
uniform float wave_scale = 24.0;
uniform float wave_height = 0.12;
void vertex() {
    float wave_a = sin(UV.x * 34.0 + TIME * 1.25) * 0.55;
    float wave_b = sin(UV.y * 27.0 - TIME * 0.92) * 0.45;
    float long_wave = sin((UV.x + UV.y) * 13.0 + TIME * 0.48) * 0.35;
    VERTEX.y += (wave_a + wave_b + long_wave) * wave_height;
}
void fragment() {
    vec2 uv_a = UV * vec2(wave_scale, wave_scale * 0.72) + vec2(TIME * 0.018, TIME * 0.011);
    vec2 uv_b = UV * vec2(wave_scale * 0.63, wave_scale * 1.2) - vec2(TIME * 0.012, TIME * 0.02);
    float ripple = sin(uv_a.x + sin(uv_a.y)) * 0.5 + sin(uv_b.y + cos(uv_b.x)) * 0.5;
    float highlight = smoothstep(0.28, 0.88, ripple);
    float moving_glint = pow(max(0.0, sin(uv_a.x * 1.7 + uv_b.y * 1.3)), 18.0);
    float fresnel = pow(1.0 - max(dot(normalize(NORMAL), normalize(VIEW)), 0.0), 3.0);
    ALBEDO = water_color.rgb * (0.86 + ripple * 0.075) + vec3(0.16, 0.22, 0.24) * highlight * 0.24 + vec3(0.42, 0.52, 0.56) * moving_glint * 0.12 + vec3(0.10, 0.15, 0.18) * fresnel;
    ROUGHNESS = 0.16 + (1.0 - highlight) * 0.12;
    METALLIC = 0.08;
    SPECULAR = 0.72;
    ALPHA = opacity;
}
"""
    var material := ShaderMaterial.new()
    material.shader = shader
    material.set_shader_parameter("water_color", base_color)
    material.set_shader_parameter("opacity", opacity)
    return material


func _cycle_graphics_quality() -> void:
    graphics_quality = (graphics_quality + 1) % 3
    _apply_graphics_quality()


func _apply_graphics_quality() -> void:
    var labels := ["ECONÔMICO", "ALTO", "ULTRA"]
    if is_instance_valid(graphics_button):
        graphics_button.text = "GRÁFICOS: " + labels[graphics_quality]
    if is_instance_valid(world_sun):
        world_sun.directional_shadow_max_distance = [75.0, 135.0, 180.0][graphics_quality]
        world_sun.shadow_blur = [0.8, 1.5, 2.4][graphics_quality]
        world_sun.light_size = [0.04, 0.10, 0.16][graphics_quality]
    if is_instance_valid(world_environment):
        var env := world_environment.environment
        env.fog_density = [0.006, 0.009, 0.011][graphics_quality]
        env.adjustment_contrast = [1.04, 1.10, 1.15][graphics_quality]
        env.adjustment_saturation = [1.06, 1.14, 1.19][graphics_quality]
        env.glow_enabled = graphics_quality >= 1
        env.glow_intensity = [0.0, 0.28, 0.48][graphics_quality]
        # Névoa volumétrica somente no ULTRA para dar profundidade à mata
        # sem impor esse custo aos modos Econômico e Alto.
        env.volumetric_fog_enabled = graphics_quality >= 2
        env.volumetric_fog_density = [0.0, 0.0, 0.018][graphics_quality]
        env.volumetric_fog_length = [48.0, 72.0, 110.0][graphics_quality]
        env.volumetric_fog_detail_spread = [0.12, 0.08, 0.055][graphics_quality]
        env.volumetric_fog_albedo = Color(0.58, 0.66, 0.52)
    if is_instance_valid(rain_particles):
        rain_particles.amount = [260, 520, 900][graphics_quality]
    if is_instance_valid(leaf_particles):
        leaf_particles.amount = [18, 42, 76][graphics_quality]
    if is_instance_valid(dust_particles):
        dust_particles.amount = [24, 55, 100][graphics_quality]


func _material(color: Color, roughness := 0.85) -> StandardMaterial3D:
    var m := StandardMaterial3D.new()
    m.albedo_color = color
    m.roughness = roughness
    return m

func _asset_material(texture_path: String, color: Color, roughness := 0.92) -> StandardMaterial3D:
    var material := StandardMaterial3D.new()
    material.albedo_color = color
    var texture := load(texture_path) as Texture2D if not texture_path.is_empty() else null
    if texture != null:
        material.albedo_texture = texture
    material.roughness = roughness
    material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
    material.uv1_triplanar = true
    return material

func _wind_material(texture_path: String, tint: Color, amplitude: float, frequency: float) -> ShaderMaterial:
    # Vento procedural: desloca os vértices no eixo X com uma senoide baseada em TIME.
    var shader := Shader.new()
    shader.code = """
shader_type spatial;
render_mode cull_disabled;
uniform sampler2D albedo_texture : source_color;
uniform vec4 tint : source_color = vec4(1.0);
uniform bool use_texture = false;
uniform float wind_amplitude = 0.10;
uniform float wind_frequency = 1.2;
void vertex() {
    float height_weight = clamp((VERTEX.y + 0.24) / 0.48, 0.0, 1.0);
    float phase = TIME * wind_frequency + float(INSTANCE_ID) * 0.17
        + (MODEL_MATRIX[3].x + MODEL_MATRIX[3].z) * 0.035;
    VERTEX.x += sin(phase + VERTEX.y * 2.8) * wind_amplitude * height_weight;
}
void fragment() {
    vec4 texel = use_texture ? texture(albedo_texture, UV) : vec4(1.0);
    ALBEDO = texel.rgb * tint.rgb * COLOR.rgb;
    ALPHA = texel.a * tint.a * COLOR.a;
    ROUGHNESS = 0.96;
}
"""
    var material := ShaderMaterial.new()
    material.shader = shader
    material.set_shader_parameter("tint", tint)
    material.set_shader_parameter("wind_amplitude", amplitude)
    material.set_shader_parameter("wind_frequency", frequency)
    var texture := load(texture_path) as Texture2D if not texture_path.is_empty() else null
    material.set_shader_parameter("use_texture", texture != null)
    if texture != null:
        material.set_shader_parameter("albedo_texture", texture)
    return material

func _fur_shell_material(noise_texture: Texture2D, base_color: Color, tip_color: Color, shell_layer: float, fur_length: float) -> ShaderMaterial:
    # Shell texturing: cada cópia do corpo expande um pouco a superfície;
    # o ruído recorta os fios e a cor clareia progressivamente nas pontas.
    var shader := Shader.new()
    shader.code = """
shader_type spatial;
render_mode cull_disabled, depth_prepass_alpha;
uniform sampler2D fur_noise : source_color;
uniform vec4 base_tint : source_color = vec4(1.0);
uniform vec4 tip_tint : source_color = vec4(1.0);
uniform float shell_layer : hint_range(0.0, 1.0) = 0.2;
uniform float shell_length = 0.09;
uniform float wind_strength = 0.012;
void vertex() {
    float height_mask = clamp((VERTEX.y + 0.5) / 1.0, 0.0, 1.0);
    float wind_phase = TIME * 1.35 + VERTEX.x * 3.1 + VERTEX.z * 2.4;
    float wind = sin(wind_phase) * wind_strength * shell_layer * height_mask;
    VERTEX += NORMAL * shell_length * shell_layer;
    VERTEX.x += wind;
    VERTEX.z += cos(wind_phase * 0.83) * wind_strength * 0.45 * shell_layer * height_mask;
}
void fragment() {
    float noise_value = texture(fur_noise, UV * 18.0).r;
    float strand_mask = smoothstep(shell_layer * 0.72, shell_layer * 0.72 + 0.22, noise_value);
    ALBEDO = mix(base_tint.rgb, tip_tint.rgb, smoothstep(0.25, 1.0, shell_layer));
    ALPHA = strand_mask * (0.72 + noise_value * 0.28);
    ALPHA_SCISSOR_THRESHOLD = 0.34;
    ROUGHNESS = 0.88;
    SPECULAR = 0.28;
}
"""
    var material := ShaderMaterial.new()
    material.shader = shader
    material.set_shader_parameter("fur_noise", noise_texture)
    material.set_shader_parameter("base_tint", base_color)
    material.set_shader_parameter("tip_tint", tip_color)
    material.set_shader_parameter("shell_layer", shell_layer)
    material.set_shader_parameter("shell_length", fur_length)
    return material

func _wet_surface_material(base_texture: Texture2D, tint: Color, dry_roughness: float = 0.96) -> ShaderMaterial:
    # A chuva reduz a aspereza e aumenta o brilho especular de forma contínua.
    var shader := Shader.new()
    shader.code = """
shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;
uniform sampler2D albedo_texture : source_color;
uniform bool has_texture = false;
uniform vec4 tint : source_color = vec4(1.0);
uniform float wetness : hint_range(0.0, 1.0) = 0.0;
uniform float dry_roughness : hint_range(0.0, 1.0) = 0.96;
void fragment() {
    vec4 texel = has_texture ? texture(albedo_texture, UV) : vec4(1.0);
    ALBEDO = texel.rgb * tint.rgb;
    float wet = smoothstep(0.02, 0.95, wetness);
    ROUGHNESS = mix(dry_roughness, 0.17, wet);
    SPECULAR = mix(0.24, 0.92, wet);
    METALLIC = 0.0;
}
"""
    var material := ShaderMaterial.new()
    material.shader = shader
    material.set_shader_parameter("tint", tint)
    material.set_shader_parameter("dry_roughness", dry_roughness)
    material.set_shader_parameter("has_texture", base_texture != null)
    if base_texture != null:
        material.set_shader_parameter("albedo_texture", base_texture)
    material.set_shader_parameter("wetness", wetness_level)
    wet_surface_materials.append(material)
    return material

func _textured_material(color: Color, frequency: float, roughness := 0.92) -> StandardMaterial3D:
    # Reserva o ruído procedural para biomas sem uma textura de arquivo específica.
    var noise := FastNoiseLite.new()
    noise.noise_type = FastNoiseLite.TYPE_SIMPLEX
    noise.frequency = frequency
    noise.fractal_octaves = 3
    var texture := NoiseTexture2D.new()
    texture.width = 1024
    texture.height = 1024
    texture.seamless = true
    texture.noise = noise
    var material := StandardMaterial3D.new()
    material.albedo_color = color
    material.albedo_texture = texture
    material.roughness = roughness
    material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
    return material

func _river_center_z(x: float) -> float:
    return -22.0 + sin(x * 0.025) * 1.6 + sin(x * 0.061 + 0.7) * 0.55

func _terrain_height(x: float, z: float) -> float:
    var rolling := sin(x * 0.075) * cos(z * 0.068) * 1.05 + sin((x + z) * 0.038) * 0.62 + sin(x * 0.31 + cos(z * 0.19)) * 0.11 + cos(z * 0.27 - sin(x * 0.16)) * 0.08
    if str(design.get("genre", "")) == "sobrevivência" and is_instance_valid(terrain_noise):
        rolling += terrain_noise.get_noise_2d(x, z) * 2.35
        rolling += terrain_noise.get_noise_2d(x * 2.7, z * 2.7) * 0.42
    var ridge: float = abs(sin(x * 0.052 + z * 0.031)) * 1.15
    var mountains := 0.0
    var peaks := [Vector3(-36.0, 0.0, -34.0), Vector3(35.0, 0.0, -36.0), Vector3(-37.0, 0.0, 34.0), Vector3(36.0, 0.0, 35.0), Vector3(0.0, 0.0, 41.0), Vector3(-88.0, 0.0, -82.0), Vector3(88.0, 0.0, -78.0), Vector3(-92.0, 0.0, 78.0), Vector3(90.0, 0.0, 88.0)]
    for peak in peaks:
        var dx: float = (x - peak.x) / 10.5
        var dz: float = (z - peak.z) / 13.0
        var peak_noise: float = absf(terrain_noise.get_noise_2d(peak.x + x * 0.22, peak.z + z * 0.22)) if str(design.get("genre", "")) == "sobrevivência" and is_instance_valid(terrain_noise) else 0.0
        mountains += (12.0 + peak_noise * 3.2) * exp(-((dx * dx) + (dz * dz)) * 0.5)
    var river_flatten: float = clampf((abs(z - _river_center_z(x)) - 6.0) / 8.0, 0.0, 1.0)
    var terrain_height: float = (rolling + ridge * 0.28 + mountains) * river_flatten
    # A borda do continente desce suavemente até o nível do mar.
    var half_size: float = float(design.get("world_size", 240.0)) * 0.5
    var edge_distance: float = maxf(absf(x), absf(z))
    var edge_blend: float = clampf((edge_distance - (half_size - 22.0)) / 20.0, 0.0, 1.0)
    edge_blend = edge_blend * edge_blend * (3.0 - 2.0 * edge_blend)
    return maxf(-0.25, terrain_height * (1.0 - edge_blend) + 0.08)

func _rebuild_terrain_surface() -> void:
    if not is_instance_valid(world_terrain_mesh):
        return
    var terrain := SurfaceTool.new()
    terrain.begin(Mesh.PRIMITIVE_TRIANGLES)
    var step_size := world_terrain_size / float(world_terrain_segments)
    for x in range(world_terrain_segments):
        for z in range(world_terrain_segments):
            var x0 := -world_terrain_size * 0.5 + float(x) * step_size
            var x1 := x0 + step_size
            var z0 := -world_terrain_size * 0.5 + float(z) * step_size
            var z1 := z0 + step_size
            var center := Vector2((x0 + x1) * 0.5, (z0 + z1) * 0.5)
            var carved := false
            for site in excavation_sites:
                var site_center := Vector2(float(site.get("x", 0.0)), float(site.get("z", 0.0)))
                var site_radius := float(site.get("radius", 1.4))
                if absf(center.x - site_center.x) < site_radius and absf(center.y - site_center.y) < site_radius:
                    carved = true
                    break
            if carved:
                continue
            var a := Vector3(x0, _terrain_height(x0, z0), z0)
            var b := Vector3(x1, _terrain_height(x1, z0), z0)
            var c := Vector3(x0, _terrain_height(x0, z1), z1)
            var d := Vector3(x1, _terrain_height(x1, z1), z1)
            terrain.set_uv(Vector2(float(x) / world_terrain_segments, float(z) / world_terrain_segments))
            terrain.add_vertex(a)
            terrain.set_uv(Vector2(float(x) / world_terrain_segments, float(z + 1) / world_terrain_segments))
            terrain.add_vertex(c)
            terrain.set_uv(Vector2(float(x + 1) / world_terrain_segments, float(z) / world_terrain_segments))
            terrain.add_vertex(b)
            terrain.set_uv(Vector2(float(x + 1) / world_terrain_segments, float(z) / world_terrain_segments))
            terrain.add_vertex(b)
            terrain.set_uv(Vector2(float(x) / world_terrain_segments, float(z + 1) / world_terrain_segments))
            terrain.add_vertex(c)
            terrain.set_uv(Vector2(float(x + 1) / world_terrain_segments, float(z + 1) / world_terrain_segments))
            terrain.add_vertex(d)
    terrain.generate_normals()
    world_terrain_mesh.mesh = terrain.commit()
    for old_collision in world_floor_body.get_children():
        if old_collision is CollisionShape3D:
            old_collision.queue_free()
    var terrain_collision := CollisionShape3D.new()
    terrain_collision.shape = world_terrain_mesh.mesh.create_trimesh_shape()
    world_floor_body.add_child(terrain_collision)

func _add_underground_box(parent: Node3D, node_name: String, box_size: Vector3, box_position: Vector3, tint: Color) -> StaticBody3D:
    var body := StaticBody3D.new()
    body.name = node_name
    body.position = box_position
    var visual := MeshInstance3D.new()
    var box_mesh := BoxMesh.new()
    box_mesh.size = box_size
    visual.mesh = box_mesh
    var rock_material := StandardMaterial3D.new()
    rock_material.albedo_color = tint
    rock_material.albedo_texture = _get_underground_rock_texture()
    rock_material.roughness = 0.96
    rock_material.uv1_triplanar = true
    visual.material_override = rock_material
    body.add_child(visual)
    var collision := CollisionShape3D.new()
    var box_shape := BoxShape3D.new()
    box_shape.size = box_size
    collision.shape = box_shape
    body.add_child(collision)
    parent.add_child(body)
    return body

func _get_underground_rock_texture() -> Texture2D:
    if is_instance_valid(underground_rock_texture):
        return underground_rock_texture
    var noise := FastNoiseLite.new()
    noise.noise_type = FastNoiseLite.TYPE_SIMPLEX
    noise.frequency = 0.075
    noise.fractal_octaves = 4
    noise.fractal_gain = 0.52
    var texture := NoiseTexture2D.new()
    texture.noise = noise
    texture.width = 256
    texture.height = 256
    texture.seamless = true
    underground_rock_texture = texture
    return underground_rock_texture

func _rebuild_underground_system() -> void:
    if is_instance_valid(underground_root):
        underground_root.queue_free()
    underground_root = Node3D.new()
    underground_root.name = "Underground_Caves"
    add_child(underground_root)
    var layer_depths := [0.0, 0.18, 0.55, 1.4, 4.0, 8.0, 13.0, 22.0, 34.0, 52.0, 72.0, 96.0, 125.0]
    var layer_colors := [
        Color(0.20, 0.30, 0.12), Color(0.16, 0.105, 0.055),
        Color(0.34, 0.22, 0.12), Color(0.48, 0.30, 0.16),
        Color(0.58, 0.39, 0.22), Color(0.62, 0.48, 0.31),
        Color(0.76, 0.65, 0.46), Color(0.48, 0.39, 0.27),
        Color(0.42, 0.31, 0.22), Color(0.48, 0.43, 0.36),
        Color(0.36, 0.34, 0.31), Color(0.23, 0.25, 0.27)
    ]
    for site_index in range(excavation_sites.size()):
        var site: Dictionary = excavation_sites[site_index]
        var center_x := float(site.get("x", 0.0))
        var center_z := float(site.get("z", 0.0))
        var surface_y := float(site.get("surface_y", _terrain_height(center_x, center_z)))
        var depth := clampf(float(site.get("depth", 1.5)), 1.0, 24.0)
        var shaft_width := clampf(float(site.get("radius", 1.4)) * 2.0, 2.6, 3.2)
        var half_shaft := shaft_width * 0.5
        var floor_y := surface_y - depth
        var segment_top := 0.0
        for layer_index in range(layer_colors.size()):
            if segment_top >= depth:
                break
            var segment_bottom := minf(depth, float(layer_depths[layer_index + 1]))
            if segment_bottom <= segment_top:
                continue
            var segment_height := segment_bottom - segment_top
            var segment_y := surface_y - (segment_top + segment_bottom) * 0.5
            var layer_tint: Color = layer_colors[layer_index]
            _add_underground_box(underground_root, "Shaft_Wall_L_%d_%d" % [site_index, layer_index], Vector3(0.24, segment_height, shaft_width + 0.24), Vector3(center_x - half_shaft - 0.12, segment_y, center_z), layer_tint)
            _add_underground_box(underground_root, "Shaft_Wall_R_%d_%d" % [site_index, layer_index], Vector3(0.24, segment_height, shaft_width + 0.24), Vector3(center_x + half_shaft + 0.12, segment_y, center_z), layer_tint)
            _add_underground_box(underground_root, "Shaft_Wall_F_%d_%d" % [site_index, layer_index], Vector3(shaft_width, segment_height, 0.24), Vector3(center_x, segment_y, center_z - half_shaft - 0.12), layer_tint)
            _add_underground_box(underground_root, "Shaft_Wall_B_%d_%d" % [site_index, layer_index], Vector3(shaft_width, segment_height, 0.24), Vector3(center_x, segment_y, center_z + half_shaft + 0.12), layer_tint)
            segment_top = segment_bottom

        # Escada fixa de madeira para entrar e sair do poço com segurança.
        var ladder_x := center_x - half_shaft + 0.34
        var ladder_height := maxf(depth - 0.25, 0.5)
        _add_underground_box(underground_root, "Shaft_Ladder_Rail_A_%d" % site_index, Vector3(0.12, ladder_height, 0.12), Vector3(ladder_x, surface_y - ladder_height * 0.5 - 0.12, center_z - 0.48), Color(0.30, 0.19, 0.10))
        _add_underground_box(underground_root, "Shaft_Ladder_Rail_B_%d" % site_index, Vector3(0.12, ladder_height, 0.12), Vector3(ladder_x, surface_y - ladder_height * 0.5 - 0.12, center_z + 0.48), Color(0.30, 0.19, 0.10))
        var rung_count := maxi(2, int(depth / 0.42))
        for rung_index in range(rung_count):
            var rung_y := surface_y - 0.30 - float(rung_index) * 0.42
            _add_underground_box(underground_root, "Shaft_Ladder_Rung_%d_%d" % [site_index, rung_index], Vector3(0.10, 0.09, 1.02), Vector3(ladder_x + 0.08, rung_y, center_z), Color(0.43, 0.29, 0.16))

        if depth < 4.5:
            _add_underground_box(underground_root, "Shaft_Bottom_%d" % site_index, Vector3(shaft_width, 0.24, shaft_width), Vector3(center_x, floor_y - 0.12, center_z), Color(0.34, 0.29, 0.23))
            continue

        # Túnel de ligação entre o poço e a câmara subterrânea.
        var chamber_x := center_x + 8.0
        var chamber_width := 8.0
        var chamber_depth := 8.0
        var chamber_height := 4.2
        var tunnel_length := 4.0
        var tunnel_center_x := center_x + half_shaft + tunnel_length * 0.5
        var tunnel_y := floor_y + 1.35
        var rock_tint := Color(0.31, 0.29, 0.26)
        _add_underground_box(underground_root, "Tunnel_Floor_%d" % site_index, Vector3(tunnel_length + 0.4, 0.24, shaft_width), Vector3(tunnel_center_x, floor_y - 0.12, center_z), rock_tint)
        _add_underground_box(underground_root, "Tunnel_Roof_%d" % site_index, Vector3(tunnel_length + 0.4, 0.24, shaft_width), Vector3(tunnel_center_x, floor_y + 2.7, center_z), rock_tint)
        _add_underground_box(underground_root, "Tunnel_Wall_A_%d" % site_index, Vector3(tunnel_length, 2.7, 0.22), Vector3(tunnel_center_x, tunnel_y, center_z - half_shaft - 0.11), rock_tint)
        _add_underground_box(underground_root, "Tunnel_Wall_B_%d" % site_index, Vector3(tunnel_length, 2.7, 0.22), Vector3(tunnel_center_x, tunnel_y, center_z + half_shaft + 0.11), rock_tint)

        # Câmara de caverna com entrada aberta para o túnel.
        var chamber_center := Vector3(chamber_x, floor_y + chamber_height * 0.5, center_z)
        var chamber_tint := Color(0.27, 0.26, 0.24)
        _add_underground_box(underground_root, "Cave_Floor_%d" % site_index, Vector3(chamber_width, 0.30, chamber_depth), Vector3(chamber_x, floor_y - 0.15, center_z), Color(0.25, 0.22, 0.18))
        _add_underground_box(underground_root, "Cave_Ceiling_%d" % site_index, Vector3(chamber_width, 0.30, chamber_depth), Vector3(chamber_x, floor_y + chamber_height, center_z), chamber_tint)
        # A parede leste fica dividida para abrir uma passagem até uma segunda galeria.
        _add_underground_box(underground_root, "Cave_Wall_Right_A_%d" % site_index, Vector3(0.28, chamber_height, 2.4), Vector3(chamber_x + chamber_width * 0.5, floor_y + chamber_height * 0.5, center_z - 2.8), chamber_tint)
        _add_underground_box(underground_root, "Cave_Wall_Right_B_%d" % site_index, Vector3(0.28, chamber_height, 2.4), Vector3(chamber_x + chamber_width * 0.5, floor_y + chamber_height * 0.5, center_z + 2.8), chamber_tint)
        _add_underground_box(underground_root, "Cave_Wall_Front_%d" % site_index, Vector3(chamber_width, chamber_height, 0.28), Vector3(chamber_x, floor_y + chamber_height * 0.5, center_z - chamber_depth * 0.5), chamber_tint)
        _add_underground_box(underground_root, "Cave_Wall_Back_%d" % site_index, Vector3(chamber_width, chamber_height, 0.28), Vector3(chamber_x, floor_y + chamber_height * 0.5, center_z + chamber_depth * 0.5), chamber_tint)
        _add_underground_box(underground_root, "Cave_Entry_Left_A_%d" % site_index, Vector3(0.28, chamber_height, 2.4), Vector3(chamber_x - chamber_width * 0.5, floor_y + chamber_height * 0.5, center_z - 2.8), chamber_tint)
        _add_underground_box(underground_root, "Cave_Entry_Left_B_%d" % site_index, Vector3(0.28, chamber_height, 2.4), Vector3(chamber_x - chamber_width * 0.5, floor_y + chamber_height * 0.5, center_z + 2.8), chamber_tint)

        # Galeria lateral conectada: dimensões e desnível variam por mundo.
        var branch_width := 3.2
        var branch_length := 5.0
        var branch_center_x := chamber_x + chamber_width * 0.5 + branch_length * 0.5
        var branch_y := floor_y + 1.25
        var branch_tint := Color(0.29, 0.27, 0.24)
        _add_underground_box(underground_root, "Branch_Floor_%d" % site_index, Vector3(branch_length + 0.3, 0.24, branch_width), Vector3(branch_center_x, floor_y - 0.12, center_z), branch_tint)
        _add_underground_box(underground_root, "Branch_Roof_%d" % site_index, Vector3(branch_length + 0.3, 0.24, branch_width), Vector3(branch_center_x, floor_y + 2.5, center_z), branch_tint)
        _add_underground_box(underground_root, "Branch_Wall_A_%d" % site_index, Vector3(branch_length, 2.5, 0.22), Vector3(branch_center_x, branch_y, center_z - branch_width * 0.5 - 0.11), branch_tint)
        _add_underground_box(underground_root, "Branch_Wall_B_%d" % site_index, Vector3(branch_length, 2.5, 0.22), Vector3(branch_center_x, branch_y, center_z + branch_width * 0.5 + 0.11), branch_tint)

        var side_x := chamber_x + chamber_width * 0.5 + branch_length + 4.0
        var side_width := 7.0 + float(site_index % 3)
        var side_depth := 8.0 + float((site_index + 1) % 3)
        var side_height := 3.8 + float(site_index % 2) * 0.4
        var side_center_y := floor_y + side_height * 0.5
        var side_tint := Color(0.25, 0.25, 0.23)
        _add_underground_box(underground_root, "Side_Cave_Floor_%d" % site_index, Vector3(side_width, 0.30, side_depth), Vector3(side_x, floor_y - 0.15, center_z), Color(0.23, 0.21, 0.18))
        _add_underground_box(underground_root, "Side_Cave_Ceiling_%d" % site_index, Vector3(side_width, 0.30, side_depth), Vector3(side_x, floor_y + side_height, center_z), side_tint)
        _add_underground_box(underground_root, "Side_Cave_Wall_Right_%d" % site_index, Vector3(0.28, side_height, side_depth), Vector3(side_x + side_width * 0.5, side_center_y, center_z), side_tint)
        _add_underground_box(underground_root, "Side_Cave_Wall_Front_%d" % site_index, Vector3(side_width, side_height, 0.28), Vector3(side_x, side_center_y, center_z - side_depth * 0.5), side_tint)
        _add_underground_box(underground_root, "Side_Cave_Wall_Back_%d" % site_index, Vector3(side_width, side_height, 0.28), Vector3(side_x, side_center_y, center_z + side_depth * 0.5), side_tint)
        _add_underground_box(underground_root, "Side_Cave_Entry_A_%d" % site_index, Vector3(0.28, side_height, 2.1), Vector3(side_x - side_width * 0.5, side_center_y, center_z - 2.45), side_tint)
        _add_underground_box(underground_root, "Side_Cave_Entry_B_%d" % site_index, Vector3(0.28, side_height, 2.1), Vector3(side_x - side_width * 0.5, side_center_y, center_z + 2.45), side_tint)

        # Luzes ambientais discretas para tornar as galerias legíveis sem sombras caras.
        var main_cave_light := OmniLight3D.new()
        main_cave_light.name = "Cave_Light_Main_%d" % site_index
        main_cave_light.position = Vector3(chamber_x, floor_y + 2.6, center_z)
        main_cave_light.light_color = Color(0.78, 0.70, 0.53)
        main_cave_light.light_energy = 0.85
        main_cave_light.omni_range = 10.0
        main_cave_light.shadow_enabled = false
        underground_root.add_child(main_cave_light)
        var side_cave_light := OmniLight3D.new()
        side_cave_light.name = "Cave_Light_Side_%d" % site_index
        side_cave_light.position = Vector3(side_x, floor_y + 2.5, center_z)
        side_cave_light.light_color = Color(0.52, 0.68, 0.78)
        side_cave_light.light_energy = 0.72
        side_cave_light.omni_range = 10.0
        side_cave_light.shadow_enabled = false
        underground_root.add_child(side_cave_light)

        # Lago subterrâneo raso, em depressão visual no canto da galeria.
        var lake := MeshInstance3D.new()
        lake.name = "Underground_Lake_%d" % site_index
        var lake_mesh := CylinderMesh.new()
        lake_mesh.top_radius = 1.55
        lake_mesh.bottom_radius = 1.55
        lake_mesh.height = 0.06
        lake.mesh = lake_mesh
        lake.position = Vector3(chamber_x + 1.2, floor_y + 0.035, center_z + 2.0)
        var lake_shader := Shader.new()
        lake_shader.code = """
shader_type spatial;
render_mode blend_mix, cull_disabled;
uniform vec4 deep_water : source_color = vec4(0.025, 0.16, 0.22, 0.82);
void fragment() {
    float wave_a = sin(UV.x * 34.0 + TIME * 1.15 + UV.y * 8.0);
    float wave_b = cos(UV.y * 29.0 - TIME * 0.82 + UV.x * 6.0);
    float ripples = (wave_a + wave_b) * 0.035;
    ALBEDO = deep_water.rgb + vec3(ripples * 0.35, ripples, ripples * 1.2);
    METALLIC = 0.12;
    ROUGHNESS = 0.16;
    ALPHA = deep_water.a;
}
"""
        var lake_material := ShaderMaterial.new()
        lake_material.shader = lake_shader
        lake.material_override = lake_material
        underground_root.add_child(lake)

        # Veios de minério coletáveis; o estado coletado acompanha o mundo salvo.
        var mined: Array = site.get("mined_ores", [])
        var ore_names := ["Carvão", "Ferro", "Cobre", "Ouro", "Cristal", "Prata", "Enxofre", "Diamante", "Petróleo"]
        var ore_colors := [Color(0.12, 0.12, 0.13), Color(0.62, 0.58, 0.52), Color(0.72, 0.34, 0.16), Color(0.92, 0.70, 0.18), Color(0.24, 0.72, 0.88), Color(0.72, 0.76, 0.82), Color(0.88, 0.76, 0.22), Color(0.35, 0.92, 0.95), Color(0.035, 0.028, 0.022)]
        var ore_depths := [4.5, 5.5, 7.0, 9.0, 10.5, 13.0, 16.0, 20.0, 22.0]
        var ore_count := ore_names.size()
        for ore_index in range(ore_count):
            if depth < ore_depths[ore_index]:
                continue
            var ore_id := "%d:%d" % [site_index, ore_index]
            if mined.has(ore_id):
                continue
            var ore_name: String = str(ore_names[mini(ore_index, ore_names.size() - 1)])
            var ore_area := Area3D.new()
            ore_area.name = "Ore_%s_%s" % [site_index, ore_name]
            ore_area.position = Vector3(chamber_x + (1.0 if ore_index % 2 == 0 else -1.0), floor_y + 1.0 + float(ore_index % 3) * 0.55, center_z + (3.1 if ore_index < 3 else -3.1))
            var ore_visual := MeshInstance3D.new()
            var ore_mesh := SphereMesh.new()
            ore_mesh.radius = 0.34
            ore_mesh.height = 0.68
            ore_visual.mesh = ore_mesh
            ore_visual.material_override = _material(ore_colors[ore_index])
            ore_area.add_child(ore_visual)
            var ore_collision := CollisionShape3D.new()
            var ore_shape := SphereShape3D.new()
            ore_shape.radius = 0.85
            ore_collision.shape = ore_shape
            ore_area.add_child(ore_collision)
            ore_area.add_to_group("mineable_ores")
            ore_area.set_meta("ore_name", ore_name)
            ore_area.set_meta("ore_id", ore_id)
            ore_area.set_meta("site_index", site_index)
            underground_root.add_child(ore_area)

        # Formações rochosas irregulares para quebrar a geometria retangular da câmara.
        var cave_rng := RandomNumberGenerator.new()
        cave_rng.seed = int(design.get("world_seed", 731)) + site_index * 7919
        for rock_index in range(28):
            var rock_body := StaticBody3D.new()
            rock_body.name = "Cave_Rock_%d_%d" % [site_index, rock_index]
            var rock := MeshInstance3D.new()
            var rock_mesh := SphereMesh.new()
            rock_mesh.radius = cave_rng.randf_range(0.22, 0.78)
            rock_mesh.height = rock_mesh.radius * cave_rng.randf_range(1.2, 2.2)
            rock_mesh.radial_segments = 7
            rock_mesh.rings = 4
            rock.mesh = rock_mesh
            var in_side_room := rock_index % 2 == 0
            var rock_center_x := chamber_x if not in_side_room else side_x
            var rock_span_x := 3.5 if not in_side_room else side_width * 0.42
            var rock_span_z := 3.5 if not in_side_room else side_depth * 0.42
            # Mantém o corredor central livre para a passagem do jogador.
            var edge_side := rock_index % 4
            var edge_x := -rock_span_x if edge_side == 0 else (rock_span_x if edge_side == 1 else cave_rng.randf_range(-rock_span_x, rock_span_x))
            var edge_z := -rock_span_z if edge_side == 2 else (rock_span_z if edge_side == 3 else cave_rng.randf_range(-rock_span_z, rock_span_z))
            rock_body.position = Vector3(rock_center_x + edge_x, floor_y + cave_rng.randf_range(0.28, minf(3.6, side_height - 0.2)), center_z + edge_z)
            rock.scale = Vector3(cave_rng.randf_range(0.7, 1.6), cave_rng.randf_range(0.65, 1.35), cave_rng.randf_range(0.7, 1.5))
            rock.rotation = Vector3(cave_rng.randf_range(-0.45, 0.45), cave_rng.randf_range(0.0, TAU), cave_rng.randf_range(-0.45, 0.45))
            rock.material_override = _material(Color(0.30, 0.29, 0.27))
            rock_body.add_child(rock)
            var rock_collision := CollisionShape3D.new()
            var rock_shape := SphereShape3D.new()
            rock_shape.radius = rock_mesh.radius * 0.72
            rock_collision.shape = rock_shape
            rock_body.add_child(rock_collision)
            underground_root.add_child(rock_body)

        # Cristais naturais em pequenos agrupamentos, com colisão física.
        for crystal_cluster in range(4):
            var cluster_in_side := crystal_cluster % 2 == 1
            var cluster_x := side_x if cluster_in_side else chamber_x
            var cluster_z := center_z + (-side_depth * 0.34 if crystal_cluster < 2 else side_depth * 0.34)
            for crystal_index in range(5):
                var crystal_body := StaticBody3D.new()
                crystal_body.name = "Cave_Crystal_%d_%d_%d" % [site_index, crystal_cluster, crystal_index]
                crystal_body.position = Vector3(cluster_x + cave_rng.randf_range(-0.65, 0.65), floor_y + 0.48, cluster_z + cave_rng.randf_range(-0.55, 0.55))
                var crystal_visual := MeshInstance3D.new()
                var crystal_mesh := CylinderMesh.new()
                crystal_mesh.top_radius = 0.015
                crystal_mesh.bottom_radius = cave_rng.randf_range(0.10, 0.19)
                crystal_mesh.height = cave_rng.randf_range(0.55, 1.25)
                crystal_mesh.radial_segments = 6
                crystal_visual.mesh = crystal_mesh
                crystal_visual.position.y = crystal_mesh.height * 0.5
                crystal_visual.rotation = Vector3(cave_rng.randf_range(-0.18, 0.18), cave_rng.randf_range(0.0, TAU), cave_rng.randf_range(-0.18, 0.18))
                var crystal_material := StandardMaterial3D.new()
                crystal_material.albedo_color = [Color(0.18, 0.66, 0.82), Color(0.35, 0.48, 0.88), Color(0.24, 0.78, 0.72)][crystal_index % 3]
                crystal_material.metallic = 0.22
                crystal_material.roughness = 0.24
                crystal_material.emission_enabled = true
                crystal_material.emission = crystal_material.albedo_color * 0.16
                crystal_visual.material_override = crystal_material
                crystal_body.add_child(crystal_visual)
                var crystal_collision := CollisionShape3D.new()
                var crystal_shape := CylinderShape3D.new()
                crystal_shape.radius = crystal_mesh.bottom_radius * 0.72
                crystal_shape.height = crystal_mesh.height
                crystal_collision.shape = crystal_shape
                crystal_collision.position.y = crystal_mesh.height * 0.5
                crystal_body.add_child(crystal_collision)
                underground_root.add_child(crystal_body)

        # Estalactites e estalagmites nas bordas das câmaras, sem fechar a rota.
        for formation_index in range(12):
            var in_side_room := formation_index % 2 == 1
            var formation_x := chamber_x if not in_side_room else side_x
            var formation_width := chamber_width if not in_side_room else side_width
            var formation_depth := chamber_depth if not in_side_room else side_depth
            var formation_z := center_z + (-formation_depth * 0.5 + 0.7 if formation_index % 4 < 2 else formation_depth * 0.5 - 0.7)
            var formation := MeshInstance3D.new()
            formation.name = "Cave_Stalactite_%d_%d" % [site_index, formation_index]
            var formation_mesh := CylinderMesh.new()
            formation_mesh.top_radius = 0.025
            formation_mesh.bottom_radius = cave_rng.randf_range(0.16, 0.32)
            formation_mesh.height = cave_rng.randf_range(0.65, 1.35)
            formation_mesh.radial_segments = 7
            formation.mesh = formation_mesh
            formation.position = Vector3(formation_x + cave_rng.randf_range(-formation_width * 0.32, formation_width * 0.32), floor_y + side_height - formation_mesh.height * 0.5 - 0.18, formation_z)
            formation.rotation.x = PI
            formation.material_override = _material(Color(0.38, 0.36, 0.32))
            underground_root.add_child(formation)

func _mine_targeted_ore() -> void:
    if not survival_enabled:
        return
    if inventory.call("get_count", "Picareta") <= 0:
        win_label.text = "Você precisa de uma picareta para minerar."
        return
    if multiplayer.multiplayer_peer != null and not multiplayer.is_server():
        win_label.text = "Somente o anfitrião pode minerar neste mundo."
        return
    if not room_code.is_empty() and not network_is_host:
        win_label.text = "Somente o anfitrião pode minerar neste mundo."
        return
    var active_camera := get_viewport().get_camera_3d()
    if active_camera == null:
        win_label.text = "Câmera indisponível."
        return
    var viewport_size := get_viewport().get_visible_rect().size
    var screen_center := viewport_size * 0.5
    var ray_origin := active_camera.project_ray_origin(screen_center)
    var ray_end := ray_origin + active_camera.project_ray_normal(screen_center) * 4.5
    var query := PhysicsRayQueryParameters3D.create(ray_origin, ray_end)
    query.collide_with_areas = true
    var hit := get_world_3d().direct_space_state.intersect_ray(query)
    var target = hit.get("collider")
    if not (target is Area3D) or not target.is_in_group("mineable_ores"):
        win_label.text = "Mire em um veio de minério próximo para minerar."
        return
    var ore_name := str(target.get_meta("ore_name", "Minério"))
    var ore_id := str(target.get_meta("ore_id", ""))
    var site_index := int(target.get_meta("site_index", -1))
    if site_index < 0 or site_index >= excavation_sites.size():
        win_label.text = "Este veio não pertence mais a uma escavação ativa."
        return
    inventory.call("add_item", ore_name, 1)
    var updated_mined: Array = excavation_sites[site_index].get("mined_ores", [])
    if not updated_mined.has(ore_id):
        updated_mined.append(ore_id)
    excavation_sites[site_index]["mined_ores"] = updated_mined
    target.queue_free()
    win_label.text = "Minério minerado: " + ore_name
    _refresh_inventory_ui()
    _save_multiplayer_world()
func _dig_ground() -> void:
    if not survival_enabled:
        return
    if inventory.call("get_count", "Picareta") <= 0:
        win_label.text = "Fabrique uma picareta na mesa de trabalho para escavar."
        return
    if multiplayer.multiplayer_peer != null and not multiplayer.is_server():
        win_label.text = "Somente o anfitrião pode escavar neste mundo."
        return
    if not room_code.is_empty() and not network_is_host:
        win_label.text = "Somente o anfitrião pode escavar neste mundo."
        return
    var forward := -player.global_transform.basis.z
    var target := player.global_position + forward * 2.6
    var ground_x := snappedf(target.x, 2.8)
    var ground_z := snappedf(target.z, 2.8)
    if absf(ground_x) > world_terrain_size * 0.46 or absf(ground_z) > world_terrain_size * 0.46:
        win_label.text = "Chegue mais para dentro da ilha para escavar."
        return
    var existing_depth := 0.0
    var site_index := -1
    for index in range(excavation_sites.size()):
        var site: Dictionary = excavation_sites[index]
        if Vector2(float(site.get("x", 0.0)), float(site.get("z", 0.0))).distance_to(Vector2(ground_x, ground_z)) < 1.2:
            existing_depth = float(site.get("depth", 0.0))
            site_index = index
            break
    if existing_depth >= 24.0:
        win_label.text = "Esta escavação chegou a 24 m, o limite seguro desta área."
        return
    var surface_y := _terrain_height(ground_x, ground_z)
    if site_index < 0:
        excavation_sites.append({"x": ground_x, "z": ground_z, "surface_y": surface_y, "depth": 1.5, "radius": 1.4, "mined_ores": []})
    else:
        excavation_sites[site_index]["depth"] = minf(existing_depth + 1.5, 24.0)
    inventory.call("add_item", "Terra", 2)
    var layer_depth := existing_depth + 1.5
    var material_name := "Húmus" if layer_depth < 0.55 else ("Terra" if layer_depth < 4.0 else ("Argila" if layer_depth < 8.0 else "Cascalho"))
    inventory.call("add_item", material_name, 1)
    _rebuild_terrain_surface()
    _rebuild_underground_system()
    win_label.text = "Escavação aberta: %.1f m • +2 terra e +1 %s." % [layer_depth, material_name]
    _refresh_inventory_ui()
    _save_multiplayer_world()

func _build_world() -> void:
    var env := WorldEnvironment.new()
    var environment := Environment.new()
    environment.background_mode = Environment.BG_SKY
    var sky := Sky.new()
    var sky_mat := ProceduralSkyMaterial.new()
    sky_mat.sky_top_color = Color(0.12, 0.22, 0.38)
    sky_mat.sky_horizon_color = Color(0.65, 0.76, 0.86)
    sky.sky_material = sky_mat
    environment.sky = sky
    environment.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
    environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
    environment.tonemap_exposure = 0.92
    environment.fog_enabled = true
    environment.fog_light_color = Color(0.48, 0.57, 0.52)
    environment.fog_density = 0.008
    environment.fog_sky_affect = 0.7
    environment.adjustment_enabled = true
    environment.adjustment_contrast = 1.08
    environment.adjustment_saturation = 1.12
    environment.volumetric_fog_enabled = false
    env.environment = environment
    world_environment = env
    add_child(env)

    var sun := DirectionalLight3D.new()
    sun.rotation_degrees = Vector3(-48, -32, 0)
    sun.light_energy = 1.05
    sun.light_color = Color(1.0, 0.91, 0.76)
    sun.shadow_enabled = true
    sun.directional_shadow_mode = DirectionalLight3D.SHADOW_ORTHOGONAL
    sun.directional_shadow_max_distance = 110.0
    sun.shadow_bias = 0.035
    sun.shadow_blur = 1.2
    sun.light_size = 0.08
    world_sun = sun
    world_sun.add_to_group("world_sun")
    add_child(sun)

    var size := float(design.get("world_size", 90))
    world_terrain_size = size
    terrain_noise = FastNoiseLite.new()
    terrain_noise.seed = hash(str(design.get("title", "NEXORA")) + str(design.get("world_seed", 0)))
    terrain_noise.noise_type = FastNoiseLite.TYPE_SIMPLEX
    terrain_noise.frequency = 0.018
    terrain_noise.fractal_octaves = 5
    terrain_noise.fractal_gain = 0.48
    terrain_noise.fractal_lacunarity = 2.05
    world_terrain_segments = (96 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 320) if str(design.get("genre", "")) == "sobrevivência" else 72
    var floor := StaticBody3D.new()
    world_floor_body = floor
    floor.name = "WorldFloor"
    floor.set_meta("surface_type", "areia" if str(design.get("environment", "")) == "desert" else "terra")
    var mesh := MeshInstance3D.new()
    world_terrain_mesh = mesh
    var terrain := SurfaceTool.new()
    terrain.begin(Mesh.PRIMITIVE_TRIANGLES)
    var segments := world_terrain_segments
    var step_size := size / float(segments)
    for x in range(segments):
        for z in range(segments):
            var x0 := -size * 0.5 + float(x) * step_size
            var x1 := x0 + step_size
            var z0 := -size * 0.5 + float(z) * step_size
            var z1 := z0 + step_size
            var a := Vector3(x0, _terrain_height(x0, z0), z0)
            var b := Vector3(x1, _terrain_height(x1, z0), z0)
            var c := Vector3(x0, _terrain_height(x0, z1), z1)
            var d := Vector3(x1, _terrain_height(x1, z1), z1)
            terrain.set_uv(Vector2(float(x) / segments, float(z) / segments))
            terrain.add_vertex(a)
            terrain.set_uv(Vector2(float(x) / segments, float(z + 1) / segments))
            terrain.add_vertex(c)
            terrain.set_uv(Vector2(float(x + 1) / segments, float(z) / segments))
            terrain.add_vertex(b)
            terrain.set_uv(Vector2(float(x + 1) / segments, float(z) / segments))
            terrain.add_vertex(b)
            terrain.set_uv(Vector2(float(x) / segments, float(z + 1) / segments))
            terrain.add_vertex(c)
            terrain.set_uv(Vector2(float(x + 1) / segments, float(z + 1) / segments))
            terrain.add_vertex(d)
    terrain.generate_normals()
    mesh.mesh = terrain.commit()
    var ground_color := Color(0.18, 0.38, 0.20)
    match str(design.get("environment", "nature")):
        "desert": ground_color = Color(0.65, 0.48, 0.25)
        "sci_fi": ground_color = Color(0.12, 0.16, 0.22)
        "city": ground_color = Color(0.28, 0.30, 0.34)
    var ground_base := _textured_material(ground_color, 0.055, 0.98)
    mesh.material_override = _wet_surface_material(ground_base.albedo_texture, ground_color, 0.98)
    world_terrain_material = mesh.material_override
    floor.add_child(mesh)

    # Estratos subterrâneos visíveis nas bordas e cortes do terreno:
    # camada vegetal, húmus, terra, argila, rocha e base profunda.
    # Perfil geológico de referência: profundidades e materiais variados,
    # em vez de uma única camada de rocha. As espessuras são aproximadas
    # e representam um perfil de solo genérico, não um mapa geológico local.
    var strata_depths := [0.0, -0.18, -0.55, -1.4, -4.0, -8.0, -13.0, -22.0, -34.0, -52.0, -72.0, -96.0, -125.0]
    var strata_colors := [
        Color(0.24, 0.36, 0.15), # cobertura vegetal
        Color(0.16, 0.105, 0.055), # matéria orgânica / húmus
        Color(0.34, 0.22, 0.12), # solo superficial
        Color(0.48, 0.30, 0.16), # subsolo
        Color(0.58, 0.39, 0.22), # argila
        Color(0.62, 0.48, 0.31), # silte
        Color(0.76, 0.65, 0.46), # areia
        Color(0.48, 0.39, 0.27), # cascalho
        Color(0.42, 0.31, 0.22), # laterita / solo ferruginoso
        Color(0.48, 0.43, 0.36), # rocha alterada
        Color(0.36, 0.34, 0.31), # rocha sedimentar
        Color(0.23, 0.25, 0.27)  # rocha cristalina profunda
    ]
    var strata_names := [
        "Cobertura_Vegetal", "Humus", "Solo_Superficial", "Subsolo",
        "Argila", "Silte", "Areia", "Cascalho", "Laterita",
        "Rocha_Alterada", "Rocha_Sedimentar", "Rocha_Cristalina"
    ]
    for layer_index in range(strata_colors.size()):
        var strata_surface := SurfaceTool.new()
        strata_surface.begin(Mesh.PRIMITIVE_TRIANGLES)
        var upper_depth: float = strata_depths[layer_index]
        var lower_depth: float = strata_depths[layer_index + 1]
        for edge_index in range(segments * 4):
            var p0: Vector2
            var p1: Vector2
            var edge_t := float(edge_index % segments) * step_size
            match int(edge_index / segments):
                0:
                    p0 = Vector2(-size * 0.5 + edge_t, -size * 0.5)
                    p1 = Vector2(-size * 0.5 + edge_t + step_size, -size * 0.5)
                1:
                    p0 = Vector2(size * 0.5, -size * 0.5 + edge_t)
                    p1 = Vector2(size * 0.5, -size * 0.5 + edge_t + step_size)
                2:
                    p0 = Vector2(size * 0.5 - edge_t, size * 0.5)
                    p1 = Vector2(size * 0.5 - edge_t - step_size, size * 0.5)
                _:
                    p0 = Vector2(-size * 0.5, size * 0.5 - edge_t)
                    p1 = Vector2(-size * 0.5, size * 0.5 - edge_t - step_size)
            var top0 := _terrain_height(p0.x, p0.y) + upper_depth
            var top1 := _terrain_height(p1.x, p1.y) + upper_depth
            var bottom0 := _terrain_height(p0.x, p0.y) + lower_depth
            var bottom1 := _terrain_height(p1.x, p1.y) + lower_depth
            var v0 := Vector3(p0.x, top0, p0.y)
            var v1 := Vector3(p1.x, top1, p1.y)
            var v2 := Vector3(p0.x, bottom0, p0.y)
            var v3 := Vector3(p1.x, bottom1, p1.y)
            strata_surface.set_color(strata_colors[layer_index])
            strata_surface.add_vertex(v0)
            strata_surface.set_color(strata_colors[layer_index])
            strata_surface.add_vertex(v2)
            strata_surface.set_color(strata_colors[layer_index])
            strata_surface.add_vertex(v1)
            strata_surface.set_color(strata_colors[layer_index])
            strata_surface.add_vertex(v1)
            strata_surface.set_color(strata_colors[layer_index])
            strata_surface.add_vertex(v2)
            strata_surface.set_color(strata_colors[layer_index])
            strata_surface.add_vertex(v3)
        strata_surface.generate_normals()
        var strata_mesh_instance := MeshInstance3D.new()
        strata_mesh_instance.name = "SoilLayer_" + strata_names[layer_index]
        strata_mesh_instance.mesh = strata_surface.commit()
        var strata_material := StandardMaterial3D.new()
        strata_material.vertex_color_use_as_albedo = true
        strata_material.roughness = 1.0
        strata_material.cull_mode = BaseMaterial3D.CULL_DISABLED
        strata_mesh_instance.material_override = strata_material
        floor.add_child(strata_mesh_instance)

    # Base subterrânea sólida até 125 metros; as camadas visuais acima
    # descrevem a composição geológica de forma simplificada.
    _rebuild_underground_system()

    var body := CollisionShape3D.new()
    body.shape = mesh.mesh.create_trimesh_shape()
    floor.add_child(body)
    add_child(floor)

    # Piso de segurança invisível: mantém o jogador no mapa caso a malha
    # triangular apresente falha de colisão em algum dispositivo Android.
    var safety_floor := StaticBody3D.new()
    safety_floor.name = "WorldSafetyFloor"
    # Piso de recuperação fica abaixo da profundidade máxima de escavação.
    # Ele permanece ativo também no modo sobrevivência para impedir quedas infinitas
    # caso a colisão da malha do terreno falhe em algum aparelho Android.
    safety_floor.position = Vector3(0.0, -30.5, 0.0)
    var safety_collision := CollisionShape3D.new()
    var safety_shape := BoxShape3D.new()
    safety_shape.size = Vector3(size + 8.0, 1.0, size + 8.0)
    safety_collision.shape = safety_shape
    safety_floor.add_child(safety_collision)
    add_child(safety_floor)

    var rng := RandomNumberGenerator.new()
    rng.seed = hash(str(design.get("title", "NEXORA")) + str(design.get("world_seed", 0)))
    var count := int(design.get("obstacles", 12))
    for i in range(count):
        var block := StaticBody3D.new()
        var block_mesh := MeshInstance3D.new()
        var sx := rng.randf_range(1.5, 4.0)
        var sy := rng.randf_range(1.5, 5.0)
        var box := BoxMesh.new()
        box.size = Vector3(sx, sy, sx)
        if str(design.get("environment", "nature")) == "nature":
            var natural_mesh := SphereMesh.new()
            natural_mesh.radius = sx * 0.5
            natural_mesh.height = sy
            block_mesh.mesh = natural_mesh
        else:
            block_mesh.mesh = box
        var tint := Color(0.22, 0.34, 0.20)
        if design.get("environment") == "desert":
            tint = Color(0.52, 0.37, 0.22)
        elif design.get("environment") == "sci_fi":
            tint = Color(0.12, 0.55, 0.68)
        elif design.get("environment") == "city":
            tint = Color(0.38, 0.40, 0.46)
        block_mesh.material_override = _material(tint)
        block.add_child(block_mesh)
        var collider := CollisionShape3D.new()
        if str(design.get("environment", "nature")) == "nature":
            var natural_shape := SphereShape3D.new()
            natural_shape.radius = max(sx, sy) * 0.5
            collider.shape = natural_shape
        else:
            var box_shape := BoxShape3D.new()
            box_shape.size = box.size
            collider.shape = box_shape
        block.add_child(collider)
        var block_x := rng.randf_range(-size * 0.42, size * 0.42)
        var block_z := rng.randf_range(-size * 0.42, size * 0.42)
        block.position = Vector3(block_x, _terrain_height(block_x, block_z) + sy / 2.0, block_z)
        block.rotation.y = rng.randf_range(0.0, TAU)
        add_child(block)

    # Cenário com elementos reconhecíveis por bioma, além dos obstáculos básicos.
    var scenery_count := int(clamp(size * 1.35, 140, 340)) if str(design.get("genre", "")) == "sobrevivência" else int(clamp(size * 0.78, 48, 96))
    for i in range(scenery_count):
        var px := rng.randf_range(-size * 0.46, size * 0.46)
        var pz := rng.randf_range(-size * 0.46, size * 0.46)
        if Vector2(px, pz).length() < 12.0:
            continue
        var prop := Node3D.new()
        prop.position = Vector3(px, _terrain_height(px, pz), pz)
        var tree_size := rng.randf_range(0.72, 1.48)
        prop.scale = Vector3(tree_size, tree_size, tree_size)
        if str(design.get("environment", "nature")) == "nature":
            prop.add_to_group("harvestable_trees")
            var trunk := MeshInstance3D.new()
            var trunk_mesh := CylinderMesh.new()
            trunk_mesh.top_radius = 0.22
            trunk_mesh.bottom_radius = 0.34
            trunk_mesh.height = rng.randf_range(2.2, 3.8)
            trunk.mesh = trunk_mesh
            trunk.position.y = trunk_mesh.height * 0.5
            var tree_collision := StaticBody3D.new()
            var tree_shape := CollisionShape3D.new()
            var tree_collider := CylinderShape3D.new()
            tree_collider.radius = 0.38
            tree_collider.height = trunk_mesh.height
            tree_shape.shape = tree_collider
            tree_shape.position.y = trunk_mesh.height * 0.5
            tree_collision.add_child(tree_shape)
            prop.add_child(tree_collision)
            trunk.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.28, 0.19, 0.12), 0.98)
            # Godot já aplica frustum culling por GeometryInstance3D;
            # visibility_range_end acrescenta descarte por distância no Android.
            trunk.visibility_range_end = 48.0
            trunk.visibility_range_fade_mode = GeometryInstance3D.VISIBILITY_RANGE_FADE_DISABLED
            prop.add_child(trunk)
            # Seis espécies visuais distintas: copa arredondada, conífera,
            # copa larga, palmeira, árvore alta e copa em camadas.
            var tree_species := rng.randi_range(0, 5)
            var leaf_tones := [
                Color(0.075, 0.27, 0.095), Color(0.12, 0.31, 0.12),
                Color(0.16, 0.36, 0.13), Color(0.22, 0.39, 0.16),
                Color(0.085, 0.22, 0.075), Color(0.19, 0.33, 0.105)
            ]
            var crown_count := 10 if tree_species == 2 else (7 if tree_species == 3 else 12)
            for crown_index in range(crown_count):
                var crown := MeshInstance3D.new()
                var crown_mesh: PrimitiveMesh
                var crown_radius := rng.randf_range(0.62, 1.12)
                if tree_species == 1 or tree_species == 5:
                    var cone := CylinderMesh.new()
                    cone.top_radius = 0.0
                    cone.bottom_radius = crown_radius
                    cone.height = crown_radius * 1.9
                    crown_mesh = cone
                elif tree_species == 3:
                    var palm_leaf := CylinderMesh.new()
                    palm_leaf.top_radius = 0.025
                    palm_leaf.bottom_radius = 0.075
                    palm_leaf.height = rng.randf_range(1.3, 2.1)
                    crown_mesh = palm_leaf
                else:
                    var rounded := SphereMesh.new()
                    rounded.radius = crown_radius
                    rounded.height = crown_radius * (1.35 if tree_species == 2 else rng.randf_range(1.45, 2.0))
                    crown_mesh = rounded
                crown.mesh = crown_mesh
                var crown_angle := TAU * float(crown_index) / float(crown_count)
                if tree_species == 3:
                    crown.position = Vector3(cos(crown_angle) * 0.9, trunk_mesh.height + 0.35, sin(crown_angle) * 0.9)
                    crown.rotation.z = cos(crown_angle) * 0.9
                    crown.rotation.x = sin(crown_angle) * 0.9
                elif tree_species == 1 or tree_species == 5:
                    crown.position = Vector3(cos(crown_angle) * 0.18, trunk_mesh.height + float(crown_index % 3) * 0.55 + 0.45, sin(crown_angle) * 0.18)
                else:
                    crown.position = Vector3(cos(crown_angle) * rng.randf_range(0.25, 0.72), trunk_mesh.height + rng.randf_range(0.25, 1.1), sin(crown_angle) * rng.randf_range(0.25, 0.72))
                crown.scale = Vector3(rng.randf_range(0.86, 1.18), rng.randf_range(0.82, 1.22), rng.randf_range(0.86, 1.18))
                var leaf_color: Color = leaf_tones[tree_species]
                leaf_color = leaf_color.lightened(rng.randf_range(0.0, 0.12))
                crown.material_override = _asset_material("res://assets/foliage_pbr.jpg", leaf_color, 0.96)
                crown.visibility_range_end = 48.0
                crown.visibility_range_fade_mode = GeometryInstance3D.VISIBILITY_RANGE_FADE_DISABLED
                prop.add_child(crown)

            # Folhas individuais em forma oval, com textura PBR e variação
            # de escala/rotação. MultiMesh mantém o custo baixo no Android.
            var leaf_mesh := SphereMesh.new()
            leaf_mesh.radius = 0.13
            leaf_mesh.height = 0.42
            leaf_mesh.radial_segments = 6
            leaf_mesh.rings = 3
            var leaf_batch := MultiMesh.new()
            leaf_batch.transform_format = MultiMesh.TRANSFORM_3D
            leaf_batch.use_colors = true
            leaf_batch.mesh = leaf_mesh
            var individual_leaf_count := 28 if tree_species == 3 else (56 if tree_species == 2 or tree_species == 4 else 44)
            leaf_batch.instance_count = individual_leaf_count
            var canopy_height := trunk_mesh.height + 0.85
            var canopy_radius := 1.05 if tree_species == 2 else (0.72 if tree_species == 3 else 0.88)
            for leaf_index in range(individual_leaf_count):
                var leaf_angle := rng.randf_range(0.0, TAU)
                var leaf_ring := sqrt(rng.randf()) * canopy_radius
                var leaf_position := Vector3(
                    cos(leaf_angle) * leaf_ring,
                    canopy_height + rng.randf_range(-0.72, 0.82),
                    sin(leaf_angle) * leaf_ring
                )
                var leaf_rotation := Vector3(
                    rng.randf_range(-0.85, 0.85),
                    leaf_angle + rng.randf_range(-0.6, 0.6),
                    rng.randf_range(-0.8, 0.8)
                )
                var leaf_scale := Vector3(
                    rng.randf_range(0.72, 1.18),
                    rng.randf_range(0.72, 1.22),
                    rng.randf_range(0.72, 1.12)
                )
                var leaf_basis := Basis.from_euler(leaf_rotation).scaled(leaf_scale)
                leaf_batch.set_instance_transform(leaf_index, Transform3D(leaf_basis, leaf_position))
                leaf_batch.set_instance_color(leaf_index, leaf_tones[tree_species].lightened(rng.randf_range(0.0, 0.16)))
            var leaf_instance := MultiMeshInstance3D.new()
            leaf_instance.name = "Folhas_Individuais"
            leaf_instance.multimesh = leaf_batch
            leaf_instance.material_override = _asset_material("res://assets/foliage_pbr.jpg", Color.WHITE, 0.94)
            leaf_instance.visibility_range_end = 42.0
            leaf_instance.visibility_range_fade_mode = GeometryInstance3D.VISIBILITY_RANGE_FADE_DISABLED
            prop.add_child(leaf_instance)

            # LOD distante: um tronco e uma copa de baixa geometria substituem
            # a árvore detalhada, reduzindo draw calls e vértices no celular.
            var distant_lod := Node3D.new()
            distant_lod.name = "Arvore_LOD_Distante"
            var distant_trunk := MeshInstance3D.new()
            var distant_trunk_mesh := CylinderMesh.new()
            distant_trunk_mesh.top_radius = 0.13
            distant_trunk_mesh.bottom_radius = 0.19
            distant_trunk_mesh.height = trunk_mesh.height
            distant_trunk_mesh.radial_segments = 5
            distant_trunk.mesh = distant_trunk_mesh
            distant_trunk.position.y = trunk_mesh.height * 0.5
            distant_trunk.material_override = trunk.material_override
            distant_trunk.visibility_range_begin = 46.0
            distant_trunk.visibility_range_end = 125.0
            distant_trunk.visibility_range_fade_mode = GeometryInstance3D.VISIBILITY_RANGE_FADE_DISABLED
            distant_lod.add_child(distant_trunk)

            var distant_crown := MeshInstance3D.new()
            var distant_crown_mesh := SphereMesh.new()
            distant_crown_mesh.radius = 1.05
            distant_crown_mesh.height = 2.0
            distant_crown_mesh.radial_segments = 6
            distant_crown_mesh.rings = 3
            distant_crown.mesh = distant_crown_mesh
            distant_crown.position.y = trunk_mesh.height + 0.8
            distant_crown.material_override = _asset_material("res://assets/foliage_pbr.jpg", leaf_tones[tree_species], 0.96)
            distant_crown.visibility_range_begin = 46.0
            distant_crown.visibility_range_end = 125.0
            distant_crown.visibility_range_fade_mode = GeometryInstance3D.VISIBILITY_RANGE_FADE_DISABLED
            distant_lod.add_child(distant_crown)
            prop.add_child(distant_lod)
        elif str(design.get("environment", "nature")) == "city":
            var building := MeshInstance3D.new()
            var building_mesh := BoxMesh.new()
            var bw := rng.randf_range(2.0, 4.5)
            var bh := rng.randf_range(4.0, 11.0)
            building_mesh.size = Vector3(bw, bh, bw)
            building.mesh = building_mesh
            building.position.y = bh * 0.5
            building.material_override = _material(Color(0.34, 0.37, 0.42))
            prop.add_child(building)
        else:
            var rock := MeshInstance3D.new()
            var rock_mesh := SphereMesh.new()
            rock_mesh.radius = rng.randf_range(0.8, 1.8)
            rock_mesh.height = rock_mesh.radius * 1.1
            rock.mesh = rock_mesh
            rock.scale = Vector3(1.4, 0.75, 1.0)
            rock.position.y = rock_mesh.radius * 0.35
            rock.material_override = _material(Color(0.43, 0.39, 0.33))
            prop.add_child(rock)
        add_child(prop)

    if str(design.get("genre", "")) == "sobrevivência":
        _build_survival_biomes(size, rng)

    for i in range(int(design.get("goal_count", 5))):
        var pickup := Area3D.new()
        pickup.name = "Goal_%d" % i
        var marker := MeshInstance3D.new()
        var orb := SphereMesh.new()
        orb.radius = 0.65
        orb.height = 1.3
        marker.mesh = orb
        var goal_tint := Color.from_string(str(design.get("goal_color", "#55d6ff")), Color.CYAN)
        marker.material_override = _material(goal_tint, 0.25)
        pickup.add_child(marker)
        var pickup_shape := CollisionShape3D.new()
        var sphere := SphereShape3D.new()
        sphere.radius = 1.15
        pickup_shape.shape = sphere
        pickup.add_child(pickup_shape)
        # Objetivos distribuídos pelo mapa, em vez de uma fileira previsível.
        var goal_x := rng.randf_range(-size * 0.38, size * 0.38)
        var goal_z := rng.randf_range(-size * 0.38, size * 0.38)
        if Vector2(goal_x, goal_z).length() < 16.0:
            goal_z -= 20.0
        pickup.position = Vector3(goal_x, _terrain_height(goal_x, goal_z) + 1.4, goal_z)
        if goal_interaction == "touch":
            pickup.body_entered.connect(_on_pickup_body_entered.bind(pickup))
        add_child(pickup)



func _build_ground_cover(rng: RandomNumberGenerator, world_size: float) -> void:
    # Cobertura vegetal instanciada em GPU: capim em grande quantidade sem
    # criar milhares de nós individuais no Android.
    var blade := CylinderMesh.new()
    blade.top_radius = 0.006
    blade.bottom_radius = 0.035
    blade.height = 0.48
    blade.radial_segments = 4
    var grass_material := _wind_material("", Color(0.27, 0.43, 0.16), 0.13, 1.15)
    var grass_batch := MultiMesh.new()
    grass_batch.transform_format = MultiMesh.TRANSFORM_3D
    grass_batch.use_colors = true
    grass_batch.mesh = blade
    grass_batch.instance_count = 1200 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 10000
    for i in range(grass_batch.instance_count):
        var gx := rng.randf_range(-world_size * 0.46, world_size * 0.46)
        var gz := rng.randf_range(-world_size * 0.46, world_size * 0.46)
        if absf(gz + 22.0) < 8.0 or Vector2(gx, gz).length() < 11.0:
            gz += 13.0
        var height_scale := rng.randf_range(0.55, 1.45)
        # Deriva a normal do relevo com amostras vizinhas para inclinar cada
        # tufo na mesma direcao da encosta, sem deixar grama suspensa.
        var sample_step := 0.35
        var slope_x := (_terrain_height(gx + sample_step, gz) - _terrain_height(gx - sample_step, gz)) / (sample_step * 2.0)
        var slope_z := (_terrain_height(gx, gz + sample_step) - _terrain_height(gx, gz - sample_step)) / (sample_step * 2.0)
        var ground_normal := Vector3(-slope_x, 1.0, -slope_z).normalized()
        var grass_rotation := Basis(Quaternion(Vector3.UP, ground_normal)) * Basis(Vector3.UP, rng.randf_range(0.0, TAU))
        var blade_basis := grass_rotation.scaled(Vector3.ONE * height_scale)
        var ground_position := Vector3(gx, _terrain_height(gx, gz), gz) + ground_normal * (0.24 * height_scale)
        grass_batch.set_instance_transform(i, Transform3D(blade_basis, ground_position))
        grass_batch.set_instance_color(i, Color(
            rng.randf_range(0.72, 1.12),
            rng.randf_range(0.78, 1.12),
            rng.randf_range(0.62, 0.92),
            1.0
        ))
    var grass_instance := MultiMeshInstance3D.new()
    grass_instance.name = "Capim_Detalhado_GPU"
    grass_instance.multimesh = grass_batch
    grass_instance.material_override = grass_material
    add_child(grass_instance)

    # Arbustos e pedras com formas e escalas variadas quebram a repetição do terreno.
    # Mantém o bloco-base de 170 detalhes e amplia a mata para 420 no modo sobrevivência.
    # for i in range(170):
    for i in range((80 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 680) if str(design.get("genre", "")) == "sobrevivência" else 170):
        var px := rng.randf_range(-world_size * 0.44, world_size * 0.44)
        var pz := rng.randf_range(-world_size * 0.44, world_size * 0.44)
        if absf(pz + 22.0) < 9.0 or Vector2(px, pz).length() < 10.0:
            continue
        var detail := Node3D.new()
        detail.add_to_group("harvestable_brush")
        detail.position = Vector3(px, _terrain_height(px, pz), pz)
        detail.rotation.y = rng.randf_range(0.0, TAU)
        if i % 3 != 0:
            for clump in range(5):
                var shrub := MeshInstance3D.new()
                var shrub_mesh := SphereMesh.new()
                shrub_mesh.radius = rng.randf_range(0.30, 0.68)
                shrub_mesh.height = shrub_mesh.radius * rng.randf_range(1.0, 1.8)
                shrub.mesh = shrub_mesh
                shrub.position = Vector3(rng.randf_range(-0.48, 0.48), shrub_mesh.radius * 0.55 + rng.randf_range(0.0, 0.22), rng.randf_range(-0.48, 0.48))
                shrub.scale = Vector3(rng.randf_range(0.82, 1.22), rng.randf_range(0.75, 1.18), rng.randf_range(0.82, 1.22))
                shrub.material_override = _wind_material("res://assets/foliage_pbr.jpg", Color(
                    rng.randf_range(0.055, 0.15),
                    rng.randf_range(0.18, 0.36),
                    rng.randf_range(0.045, 0.12)
                ), 0.10, 0.78)
                detail.add_child(shrub)
        else:
            var stone := MeshInstance3D.new()
            var stone_mesh := SphereMesh.new()
            stone_mesh.radius = rng.randf_range(0.35, 0.95)
            stone_mesh.height = stone_mesh.radius * rng.randf_range(0.65, 1.15)
            stone.mesh = stone_mesh
            stone.scale = Vector3(rng.randf_range(1.0, 1.8), rng.randf_range(0.55, 0.9), rng.randf_range(0.8, 1.4))
            stone.position.y = stone_mesh.radius * 0.35
            stone.material_override = _wet_surface_material(load("res://assets/rock.svg") as Texture2D, Color(0.38, 0.40, 0.37), 0.98)
            detail.add_child(stone)
        add_child(detail)

func _build_survival_biomes(size: float, rng: RandomNumberGenerator) -> void:
    # Três grandes regiões conectadas: floresta central, inverno ao norte e deserto ao sul.
    var regions := [
        {"name": "TUNDRA GELADA", "center": Vector3(-size * 0.29, 0.035, 0.0), "color": Color(0.72, 0.82, 0.88), "kind": "snow"},
        {"name": "DESERTO DAS DUNAS", "center": Vector3(size * 0.29, 0.035, 0.0), "color": Color(0.72, 0.56, 0.31), "kind": "desert"}
    ]
    for region in regions:
        # O revestimento do bioma acompanha o relevo real; evita placas planas
        # atravessando morros e depressões do terreno.
        var ground := MeshInstance3D.new()
        ground.name = "Solo_Bioma_" + str(region["kind"])
        var patch_surface := SurfaceTool.new()
        patch_surface.begin(Mesh.PRIMITIVE_TRIANGLES)
        var patch_x_steps := 20
        var patch_z_steps := 40
        var patch_width := size * 0.24
        var patch_length := size * 0.92
        var patch_center: Vector3 = region["center"]
        for patch_x in range(patch_x_steps):
            for patch_z in range(patch_z_steps):
                var x0 := patch_center.x - patch_width * 0.5 + patch_width * float(patch_x) / float(patch_x_steps)
                var x1 := patch_center.x - patch_width * 0.5 + patch_width * float(patch_x + 1) / float(patch_x_steps)
                var z0 := -patch_length * 0.5 + patch_length * float(patch_z) / float(patch_z_steps)
                var z1 := -patch_length * 0.5 + patch_length * float(patch_z + 1) / float(patch_z_steps)
                var p0 := Vector3(x0, _terrain_height(x0, z0) + 0.045, z0)
                var p1 := Vector3(x1, _terrain_height(x1, z0) + 0.045, z0)
                var p2 := Vector3(x0, _terrain_height(x0, z1) + 0.045, z1)
                var p3 := Vector3(x1, _terrain_height(x1, z1) + 0.045, z1)
                for vertex in [p0, p2, p1, p1, p2, p3]:
                    patch_surface.set_color(region["color"])
                    patch_surface.add_vertex(vertex)
        patch_surface.generate_normals()
        ground.mesh = patch_surface.commit()
        var patch_material := StandardMaterial3D.new()
        patch_material.vertex_color_use_as_albedo = true
        patch_material.roughness = 1.0
        patch_material.cull_mode = BaseMaterial3D.CULL_DISABLED
        ground.material_override = patch_material
        add_child(ground)
        var sign := Label3D.new()
        sign.text = str(region["name"])
        sign.font_size = 48
        sign.outline_size = 8
        sign.position = Vector3(region["center"].x, _terrain_height(region["center"].x, -size * 0.36) + 2.8, -size * 0.36)
        sign.billboard = BaseMaterial3D.BILLBOARD_ENABLED
        add_child(sign)
        for i in range(36):
            var prop := Node3D.new()
            var px: float = float(region["center"].x) + rng.randf_range(-size * 0.17, size * 0.17)
            var pz: float = rng.randf_range(-size * 0.42, size * 0.42)
            prop.position = Vector3(px, _terrain_height(px, pz), pz)
            if region["kind"] == "snow":
                var trunk := MeshInstance3D.new()
                var trunk_mesh := CylinderMesh.new()
                trunk_mesh.top_radius = 0.12
                trunk_mesh.bottom_radius = 0.22
                trunk_mesh.height = rng.randf_range(1.8, 3.0)
                trunk.mesh = trunk_mesh
                trunk.position.y = trunk_mesh.height * 0.5
                trunk.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.25, 0.20, 0.16))
                prop.add_child(trunk)
                for tier in range(3):
                    var pine := MeshInstance3D.new()
                    var cone := CylinderMesh.new()
                    cone.top_radius = 0.0
                    cone.bottom_radius = 1.05 - float(tier) * 0.20
                    cone.height = 1.35
                    pine.mesh = cone
                    pine.position.y = trunk_mesh.height * 0.55 + float(tier) * 0.72
                    pine.material_override = _wind_material("res://assets/foliage_pbr.jpg", Color(0.70, 0.82, 0.88), 0.07, 0.62)
                    prop.add_child(pine)
            else:
                if i % 3 == 0:
                    var cactus := MeshInstance3D.new()
                    var cactus_mesh := CylinderMesh.new()
                    cactus_mesh.top_radius = 0.22
                    cactus_mesh.bottom_radius = 0.30
                    cactus_mesh.height = rng.randf_range(1.6, 2.7)
                    cactus.mesh = cactus_mesh
                    cactus.position.y = cactus_mesh.height * 0.5
                    cactus.material_override = _material(Color(0.18, 0.40, 0.20))
                    prop.add_child(cactus)
                else:
                    var dune := MeshInstance3D.new()
                    var dune_mesh := SphereMesh.new()
                    dune_mesh.radius = rng.randf_range(1.2, 2.8)
                    dune_mesh.height = dune_mesh.radius * 0.32
                    dune.mesh = dune_mesh
                    dune.scale = Vector3(1.7, 0.55, 1.0)
                    dune.position.y = 0.12
                    dune.material_override = _material(Color(0.82, 0.66, 0.39))
                    prop.add_child(dune)
            add_child(prop)


func _build_amazon_river_forest(rng: RandomNumberGenerator) -> void:
    # Árvores tropicais altas e copas sobrepostas formam mata fechada nas duas margens.
    # Folhas individuais são agrupadas em um único MultiMesh para manter o custo baixo no Android.
    var leaf_mesh := SphereMesh.new()
    leaf_mesh.radius = 0.24
    leaf_mesh.height = 0.13
    leaf_mesh.radial_segments = 6
    leaf_mesh.rings = 4
    var leaf_batch := MultiMesh.new()
    leaf_batch.transform_format = MultiMesh.TRANSFORM_3D
    leaf_batch.use_colors = true
    leaf_batch.mesh = leaf_mesh
    leaf_batch.instance_count = 640 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 4096
    var leaf_cursor := 0
    for side in [-1.0, 1.0]:
        for i in range(10 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 64):
            var tree := Node3D.new()
            var px := rng.randf_range(-84.0, 84.0)
            var pz: float = -22.0 + float(side) * rng.randf_range(9.0, 18.0)
            tree.position = Vector3(px, _terrain_height(px, pz), pz)
            tree.rotation.y = rng.randf_range(0.0, TAU)
            var height := rng.randf_range(5.0, 8.5)
            var trunk := MeshInstance3D.new()
            var trunk_mesh := CylinderMesh.new()
            trunk_mesh.top_radius = 0.16
            trunk_mesh.bottom_radius = 0.30
            trunk_mesh.height = height
            trunk.mesh = trunk_mesh
            trunk.position.y = height * 0.5
            trunk.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.25, 0.16, 0.09), 0.98)
            tree.add_child(trunk)
            # Raízes tabulares expostas dão escala e ancoragem visual às árvores tropicais.
            for root_index in range(5):
                var root := MeshInstance3D.new()
                var root_mesh := CylinderMesh.new()
                root_mesh.top_radius = 0.035
                root_mesh.bottom_radius = rng.randf_range(0.16, 0.24)
                root_mesh.height = rng.randf_range(1.15, 1.75)
                root_mesh.radial_segments = 6
                root.mesh = root_mesh
                var root_angle := TAU * float(root_index) / 5.0 + rng.randf_range(-0.18, 0.18)
                root.position = Vector3(cos(root_angle) * 0.48, root_mesh.height * 0.24, sin(root_angle) * 0.48)
                root.rotation.z = cos(root_angle) * 0.82
                root.rotation.x = sin(root_angle) * 0.82
                root.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.22, 0.14, 0.075), 0.98)
                tree.add_child(root)
            # Galhos inclinados saem do tronco em alturas diferentes, evitando a silhueta de cilindro simples.
            for branch_index in range(7):
                var branch := MeshInstance3D.new()
                var branch_mesh := CylinderMesh.new()
                branch_mesh.top_radius = 0.045
                branch_mesh.bottom_radius = 0.105
                branch_mesh.height = rng.randf_range(1.35, 2.15)
                branch.mesh = branch_mesh
                var branch_angle := TAU * float(branch_index) / 7.0 + rng.randf_range(-0.22, 0.22)
                branch.position = Vector3(cos(branch_angle) * 0.48, height * rng.randf_range(0.52, 0.78), sin(branch_angle) * 0.48)
                branch.rotation.z = -0.92
                branch.rotation.y = -branch_angle
                branch.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.24, 0.15, 0.085), 0.98)
                tree.add_child(branch)
            for crown_index in range(12):
                var crown := MeshInstance3D.new()
                var crown_mesh := SphereMesh.new()
                crown_mesh.radius = rng.randf_range(1.05, 1.95)
                crown_mesh.height = crown_mesh.radius * rng.randf_range(1.2, 1.8)
                crown.mesh = crown_mesh
                var crown_angle := TAU * float(crown_index) / 12.0
                crown.position = Vector3(cos(crown_angle) * rng.randf_range(0.35, 1.0), height * 0.70 + rng.randf_range(-0.15, 1.15), sin(crown_angle) * rng.randf_range(0.35, 1.0))
                crown.scale = Vector3(rng.randf_range(0.82, 1.22), rng.randf_range(0.78, 1.28), rng.randf_range(0.82, 1.22))
                crown.material_override = _wind_material("res://assets/foliage_pbr.jpg", Color(rng.randf_range(0.035, 0.10), rng.randf_range(0.22, 0.39), rng.randf_range(0.055, 0.15)), 0.19, 0.58)
                tree.add_child(crown)
            add_child(tree)

            # Pequenas folhas elípticas dão textura de folhagem à copa sem criar nós extras.
            for leaf_index in range(32):
                var leaf_angle := rng.randf_range(0.0, TAU)
                var leaf_radius := rng.randf_range(0.55, 2.0)
                var leaf_y := height * rng.randf_range(0.58, 0.92) + rng.randf_range(-0.45, 0.85)
                var leaf_position := tree.position + Vector3(cos(leaf_angle) * leaf_radius, leaf_y, sin(leaf_angle) * leaf_radius)
                var leaf_scale := Vector3(rng.randf_range(0.72, 1.42), rng.randf_range(0.72, 1.18), rng.randf_range(1.05, 1.85))
                var leaf_basis := Basis(Vector3.UP, rng.randf_range(0.0, TAU)).scaled(leaf_scale)
                leaf_batch.set_instance_transform(leaf_cursor, Transform3D(leaf_basis, leaf_position))
                leaf_batch.set_instance_color(leaf_cursor, Color(
                    rng.randf_range(0.72, 1.08),
                    rng.randf_range(0.82, 1.12),
                    rng.randf_range(0.68, 0.98),
                    1.0
                ))
                leaf_cursor += 1


    var leaf_instance := MultiMeshInstance3D.new()
    leaf_instance.name = "Folhas_Individuais_GPU"
    leaf_instance.multimesh = leaf_batch
    leaf_instance.material_override = _wind_material("res://assets/foliage_pbr.jpg", Color(0.075, 0.29, 0.095), 0.19, 0.58)
    add_child(leaf_instance)

    # Flores silvestres em lotes MultiMesh: variedade de cor sem centenas de nós extras.
    var flower_mesh := SphereMesh.new()
    flower_mesh.radius = 0.075
    flower_mesh.height = 0.11
    flower_mesh.radial_segments = 6
    flower_mesh.rings = 4
    var flower_batch := MultiMesh.new()
    flower_batch.transform_format = MultiMesh.TRANSFORM_3D
    flower_batch.use_colors = true
    flower_batch.mesh = flower_mesh
    flower_batch.instance_count = 180 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 900
    for flower_index in range(flower_batch.instance_count):
        var flower_x := rng.randf_range(-104.0, 104.0)
        var flower_z := rng.randf_range(-104.0, 104.0)
        if absf(flower_z + 22.0) < 8.0 or Vector2(flower_x, flower_z).length() < 12.0:
            flower_z += 15.0
        var flower_scale := rng.randf_range(0.65, 1.35)
        var flower_position := Vector3(flower_x, _terrain_height(flower_x, flower_z) + 0.12, flower_z)
        var flower_basis := Basis(Vector3.UP, rng.randf_range(0.0, TAU)).scaled(Vector3(1.0, flower_scale, 1.0))
        flower_batch.set_instance_transform(flower_index, Transform3D(flower_basis, flower_position))
        var flower_palette := [Color(0.92, 0.78, 0.34), Color(0.88, 0.48, 0.55), Color(0.78, 0.76, 0.91), Color(0.94, 0.88, 0.72)]
        flower_batch.set_instance_color(flower_index, flower_palette[flower_index % flower_palette.size()])
    var flower_instance := MultiMeshInstance3D.new()
    flower_instance.name = "Flores_Silvestres_GPU"
    flower_instance.multimesh = flower_batch
    flower_instance.material_override = _wind_material("", Color.WHITE, 0.035, 0.9)
    add_child(flower_instance)


    # Samambaias de sub-bosque em lote GPU: folhas arqueadas e variação de escala.
    var fern_mesh := QuadMesh.new()
    fern_mesh.size = Vector2(0.22, 0.78)
    var fern_batch := MultiMesh.new()
    fern_batch.transform_format = MultiMesh.TRANSFORM_3D
    fern_batch.use_colors = true
    fern_batch.mesh = fern_mesh
    fern_batch.instance_count = 360 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 1800
    for fern_index in range(fern_batch.instance_count):
        var fern_x := rng.randf_range(-100.0, 100.0)
        var fern_z := rng.randf_range(-108.0, 108.0)
        if absf(fern_z + 22.0) < 8.0 or Vector2(fern_x, fern_z).length() < 12.0:
            fern_z += 14.0
        var fern_height := rng.randf_range(0.65, 1.35)
        var fern_angle := rng.randf_range(0.0, TAU)
        var fern_basis := Basis(Vector3.UP, fern_angle).scaled(Vector3(fern_height, fern_height, fern_height))
        var fern_position := Vector3(fern_x, _terrain_height(fern_x, fern_z) + 0.38 * fern_height, fern_z)
        fern_batch.set_instance_transform(fern_index, Transform3D(fern_basis, fern_position))
        fern_batch.set_instance_color(fern_index, Color(
            rng.randf_range(0.58, 0.88),
            rng.randf_range(0.78, 1.08),
            rng.randf_range(0.52, 0.78),
            0.92
        ))
    var fern_instance := MultiMeshInstance3D.new()
    fern_instance.name = "Samambaias_SubBosque_GPU"
    fern_instance.multimesh = fern_batch
    fern_instance.material_override = _wind_material("res://assets/foliage_pbr.jpg", Color(0.48, 0.78, 0.34, 0.92), 0.075, 0.82)
    add_child(fern_instance)

    # Troncos caídos e musgosos quebram a repetição do chão da floresta.
    for log_index in range(5 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 22):
        var log := MeshInstance3D.new()
        var log_mesh := CylinderMesh.new()
        log_mesh.top_radius = rng.randf_range(0.20, 0.34)
        log_mesh.bottom_radius = log_mesh.top_radius * rng.randf_range(0.92, 1.12)
        log_mesh.height = rng.randf_range(2.2, 4.8)
        log_mesh.radial_segments = 8
        log.mesh = log_mesh
        var log_x := rng.randf_range(-96.0, 96.0)
        var log_z := rng.randf_range(-108.0, 108.0)
        if absf(log_z + 22.0) < 9.0 or Vector2(log_x, log_z).length() < 13.0:
            log_z += 18.0
        log.position = Vector3(log_x, _terrain_height(log_x, log_z) + log_mesh.top_radius * 0.72, log_z)
        log.rotation = Vector3(rng.randf_range(-0.10, 0.10), rng.randf_range(0.0, TAU), PI * 0.5 + rng.randf_range(-0.12, 0.12))
        log.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.19, 0.13, 0.075), 0.98)
        add_child(log)

    # Serapilheira: folhas caídas quebram a aparência uniforme do solo da mata.
    var litter_mesh := PlaneMesh.new()
    litter_mesh.size = Vector2(0.34, 0.22)
    var litter_batch := MultiMesh.new()
    litter_batch.transform_format = MultiMesh.TRANSFORM_3D
    litter_batch.use_colors = true
    litter_batch.mesh = litter_mesh
    litter_batch.instance_count = 520 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 2600
    var litter_palette := [
        Color(0.31, 0.20, 0.095), Color(0.43, 0.29, 0.13),
        Color(0.22, 0.25, 0.10), Color(0.52, 0.39, 0.19)
    ]
    for litter_index in range(litter_batch.instance_count):
        var litter_x := rng.randf_range(-106.0, 106.0)
        var litter_z := rng.randf_range(-110.0, 110.0)
        if absf(litter_z + 22.0) < 9.0 or Vector2(litter_x, litter_z).length() < 13.0:
            litter_z += 17.0
        var litter_scale := rng.randf_range(0.55, 1.65)
        var litter_basis := Basis(Vector3.UP, rng.randf_range(0.0, TAU)).scaled(Vector3(litter_scale, 1.0, litter_scale))
        var litter_position := Vector3(litter_x, _terrain_height(litter_x, litter_z) + 0.035, litter_z)
        litter_batch.set_instance_transform(litter_index, Transform3D(litter_basis, litter_position))
        litter_batch.set_instance_color(litter_index, litter_palette[litter_index % litter_palette.size()])
    var litter_instance := MultiMeshInstance3D.new()
    litter_instance.name = "Serapilheira_Folhas_Caidas_GPU"
    litter_instance.multimesh = litter_batch
    litter_instance.material_override = _wind_material("", Color.WHITE, 0.012, 0.7)
    add_child(litter_instance)

    # Pequenos cogumelos em grupos dispersos no sub-bosque.
    var mushroom_stem_mesh := CylinderMesh.new()
    mushroom_stem_mesh.top_radius = 0.045
    mushroom_stem_mesh.bottom_radius = 0.065
    mushroom_stem_mesh.height = 0.20
    mushroom_stem_mesh.radial_segments = 6
    var mushroom_cap_mesh := SphereMesh.new()
    mushroom_cap_mesh.radius = 0.13
    mushroom_cap_mesh.height = 0.12
    mushroom_cap_mesh.radial_segments = 7
    mushroom_cap_mesh.rings = 4
    var mushroom_stems := MultiMesh.new()
    mushroom_stems.transform_format = MultiMesh.TRANSFORM_3D
    mushroom_stems.mesh = mushroom_stem_mesh
    mushroom_stems.instance_count = 30 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 150
    var mushroom_caps := MultiMesh.new()
    mushroom_caps.transform_format = MultiMesh.TRANSFORM_3D
    mushroom_caps.mesh = mushroom_cap_mesh
    mushroom_caps.instance_count = 30 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 150
    for mushroom_index in range(30 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 150):
        var mushroom_x := rng.randf_range(-102.0, 102.0)
        var mushroom_z := rng.randf_range(-108.0, 108.0)
        if absf(mushroom_z + 22.0) < 9.0 or Vector2(mushroom_x, mushroom_z).length() < 14.0:
            mushroom_z += 18.0
        var mushroom_ground := _terrain_height(mushroom_x, mushroom_z)
        var mushroom_height := rng.randf_range(0.10, 0.25)
        var mushroom_angle := rng.randf_range(0.0, TAU)
        var mushroom_scale := rng.randf_range(0.65, 1.25)
        var mushroom_base := Vector3(mushroom_x, mushroom_ground, mushroom_z)
        var mushroom_stem_position := mushroom_base + Vector3(0.0, mushroom_height * 0.5, 0.0)
        var mushroom_cap_position := mushroom_base + Vector3(0.0, mushroom_height, 0.0)
        var mushroom_basis := Basis(Vector3.UP, mushroom_angle).scaled(Vector3.ONE * mushroom_scale)
        mushroom_stems.set_instance_transform(mushroom_index, Transform3D(mushroom_basis, mushroom_stem_position))
        mushroom_caps.set_instance_transform(mushroom_index, Transform3D(mushroom_basis, mushroom_cap_position))
    var mushroom_stem_instance := MultiMeshInstance3D.new()
    mushroom_stem_instance.name = "Cogumelos_Hastes_GPU"
    mushroom_stem_instance.multimesh = mushroom_stems
    mushroom_stem_instance.material_override = _asset_material("", Color(0.78, 0.70, 0.52), 0.92)
    add_child(mushroom_stem_instance)
    var mushroom_cap_instance := MultiMeshInstance3D.new()
    mushroom_cap_instance.name = "Cogumelos_Chapeus_GPU"
    mushroom_cap_instance.multimesh = mushroom_caps
    mushroom_cap_instance.material_override = _asset_material("", Color(0.58, 0.28, 0.16), 0.88)
    add_child(mushroom_cap_instance)

func _update_biome_hud() -> void:
    if not is_instance_valid(player) or not is_instance_valid(biome_label):
        return
    var x := player.global_position.x
    var z := player.global_position.z
    if absf(z - _river_center_z(x)) < 17.0 and absf(x) < 35.0:
        biome_label.text = "Bioma: Mata Amazônica • Rio"
    elif x < -14.0:
        biome_label.text = "Bioma: Tundra gelada • Inverno"
    elif x > 14.0:
        biome_label.text = "Bioma: Deserto das dunas"
    else:
        biome_label.text = "Bioma: Floresta tropical"


func _build_survival_landmarks(size: float, rng: RandomNumberGenerator) -> void:
    # Oceano ao redor do continente; a borda do terreno faz a transição para praias.
    var ocean := MeshInstance3D.new()
    ocean.name = "Oceano_Exterior"
    var ocean_mesh := PlaneMesh.new()
    ocean_mesh.size = Vector2(size + 520.0, size + 520.0)
    ocean_mesh.subdivide_width = 96
    ocean_mesh.subdivide_depth = 96
    ocean.mesh = ocean_mesh
    ocean.position.y = -0.28
    var ocean_material := _water_material(Color(0.035, 0.22, 0.34), 0.96)
    ocean.material_override = ocean_material
    add_child(ocean)

    var beach_material := _asset_material("res://assets/dirt.svg", Color(0.76, 0.67, 0.48), 0.98)
    var half_size := size * 0.5
    for edge in [-1.0, 1.0]:
        var north_south := MeshInstance3D.new()
        var ns_mesh := BoxMesh.new()
        ns_mesh.size = Vector3(size + 4.0, 0.12, 9.0)
        north_south.mesh = ns_mesh
        north_south.position = Vector3(0.0, 0.15, edge * (half_size - 3.0))
        north_south.material_override = beach_material
        add_child(north_south)

        var east_west := MeshInstance3D.new()
        var ew_mesh := BoxMesh.new()
        ew_mesh.size = Vector3(9.0, 0.12, size + 4.0)
        east_west.mesh = ew_mesh
        east_west.position = Vector3(edge * (half_size - 3.0), 0.15, 0.0)
        east_west.material_override = beach_material
        add_child(east_west)

    # Lago interior com pequena ilha central e margem de areia.
    var lake_center := Vector3(57.0, _terrain_height(57.0, 48.0), 48.0)
    var shore := MeshInstance3D.new()
    shore.name = "Margem_Lago"
    var shore_mesh := CylinderMesh.new()
    shore_mesh.top_radius = 14.0
    shore_mesh.bottom_radius = 14.0
    shore_mesh.height = 0.16
    shore.mesh = shore_mesh
    shore.position = lake_center + Vector3(0.0, 0.02, 0.0)
    shore.material_override = beach_material
    add_child(shore)

    var lake := MeshInstance3D.new()
    lake.name = "Lago_Principal"
    var lake_mesh := PlaneMesh.new()
    lake_mesh.size = Vector2(23.0, 18.0)
    lake_mesh.subdivide_width = 28
    lake_mesh.subdivide_depth = 24
    lake.mesh = lake_mesh
    lake.position = lake_center + Vector3(0.0, 0.13, 0.0)
    var lake_material := _water_material(Color(0.08, 0.34, 0.48), 0.84)
    lake.material_override = lake_material
    add_child(lake)

    var island := MeshInstance3D.new()
    island.name = "Ilha_do_Lago"
    var island_mesh := SphereMesh.new()
    island_mesh.radius = 3.6
    island_mesh.height = 2.4
    island.mesh = island_mesh
    island.scale = Vector3(1.35, 0.55, 1.0)
    island.position = lake_center + Vector3(0.0, 0.85, 0.0)
    island.material_override = _asset_material("res://assets/grass.svg", Color(0.18, 0.38, 0.19), 0.95)
    add_child(island)

    # Pequenas ilhas rochosas próximas à costa, como pontos de exploração.
    for i in range(3):
        var rock_island := MeshInstance3D.new()
        rock_island.name = "Ilhota_%02d" % i
        var mound := SphereMesh.new()
        mound.radius = rng.randf_range(3.2, 5.0)
        mound.height = mound.radius * 0.8
        rock_island.mesh = mound
        var island_x := rng.randf_range(-half_size + 20.0, half_size - 20.0)
        var island_z := rng.randf_range(-half_size + 20.0, half_size - 20.0)
        rock_island.position = Vector3(island_x, _terrain_height(island_x, island_z) + 0.5, island_z)
        rock_island.material_override = _wet_surface_material(load("res://assets/rock.svg") as Texture2D, Color(0.34, 0.36, 0.32), 0.98)
        add_child(rock_island)


func _build_mountain_outcrops(rng: RandomNumberGenerator) -> void:
    # Afloramentos rochosos instanciados em lote para preservar o desempenho móvel.
    var rock_mesh := SphereMesh.new()
    rock_mesh.radius = 1.0
    rock_mesh.height = 1.42
    rock_mesh.radial_segments = 10
    rock_mesh.rings = 6
    var batch := MultiMesh.new()
    batch.transform_format = MultiMesh.TRANSFORM_3D
    batch.use_colors = true
    batch.mesh = rock_mesh
    batch.instance_count = 48 if OS.has_environment("NEXORA_CI_SMOKE_TEST") else 144
    var peaks := [
        Vector2(-36.0, -34.0), Vector2(35.0, -36.0),
        Vector2(-37.0, 34.0), Vector2(36.0, 35.0),
        Vector2(0.0, 41.0), Vector2(-88.0, -82.0),
        Vector2(88.0, -78.0), Vector2(-92.0, 78.0),
        Vector2(90.0, 88.0)
    ]
    for i in range(batch.instance_count):
        var peak: Vector2 = peaks[i % peaks.size()]
        var angle := rng.randf_range(0.0, TAU)
        var radius := rng.randf_range(7.0, 17.0)
        var rock_x := clampf(peak.x + cos(angle) * radius, -112.0, 112.0)
        var rock_z := clampf(peak.y + sin(angle) * radius, -112.0, 112.0)
        var rock_scale := Vector3(
            rng.randf_range(1.1, 2.8),
            rng.randf_range(0.75, 1.8),
            rng.randf_range(1.0, 2.6)
        )
        var rock_basis := Basis(Vector3.UP, rng.randf_range(0.0, TAU)).scaled(rock_scale)
        var rock_position := Vector3(rock_x, _terrain_height(rock_x, rock_z) + rock_scale.y * 0.70, rock_z)
        batch.set_instance_transform(i, Transform3D(rock_basis, rock_position))
        var shade := rng.randf_range(0.78, 1.12)
        batch.set_instance_color(i, Color(shade, shade * rng.randf_range(0.96, 1.04), shade * rng.randf_range(0.90, 1.02), 1.0))
    var outcrops := MultiMeshInstance3D.new()
    outcrops.name = "Afloramentos_Montanhosos_GPU"
    outcrops.multimesh = batch
    var stone_material := StandardMaterial3D.new()
    stone_material.albedo_color = Color(0.39, 0.40, 0.38)
    stone_material.vertex_color_use_as_albedo = true
    stone_material.roughness = 0.96
    stone_material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
    outcrops.material_override = stone_material
    add_child(outcrops)


func _build_survival_environment() -> void:
    # Rio navegável visualmente, margens rochosas e água com material translúcido.
    var water := MeshInstance3D.new()
    water.name = "Rio"
    var water_surface := SurfaceTool.new()
    water_surface.begin(Mesh.PRIMITIVE_TRIANGLES)
    var river_segments := 112
    var river_width_steps := 8
    for river_x in range(river_segments):
        var x0 := -88.0 + 176.0 * float(river_x) / float(river_segments)
        var x1 := -88.0 + 176.0 * float(river_x + 1) / float(river_segments)
        for width_i in range(river_width_steps):
            var side0 := float(width_i) / float(river_width_steps) - 0.5
            var side1 := float(width_i + 1) / float(river_width_steps) - 0.5
            var a := Vector3(x0, 0.09, _river_center_z(x0) + side0 * 12.0)
            var b := Vector3(x1, 0.09, _river_center_z(x1) + side0 * 12.0)
            var c := Vector3(x0, 0.09, _river_center_z(x0) + side1 * 12.0)
            var d := Vector3(x1, 0.09, _river_center_z(x1) + side1 * 12.0)
            water_surface.set_uv(Vector2(float(river_x) / river_segments, float(width_i) / river_width_steps))
            water_surface.add_vertex(a)
            water_surface.set_uv(Vector2(float(river_x) / river_segments, float(width_i + 1) / river_width_steps))
            water_surface.add_vertex(c)
            water_surface.set_uv(Vector2(float(river_x + 1) / river_segments, float(width_i) / river_width_steps))
            water_surface.add_vertex(b)
            water_surface.set_uv(Vector2(float(river_x + 1) / river_segments, float(width_i) / river_width_steps))
            water_surface.add_vertex(b)
            water_surface.set_uv(Vector2(float(river_x) / river_segments, float(width_i + 1) / river_width_steps))
            water_surface.add_vertex(c)
            water_surface.set_uv(Vector2(float(river_x + 1) / river_segments, float(width_i + 1) / river_width_steps))
            water_surface.add_vertex(d)
    water_surface.generate_normals()
    water.name = "Rio_Meandrante"
    water.mesh = water_surface.commit()
    var water_material := _water_material(Color(0.08, 0.36, 0.52), 0.82)
    water.material_override = water_material
    add_child(water)

    for bank_z in [-27.2, -16.8]:
        var bank := MeshInstance3D.new()
        var bank_mesh := BoxMesh.new()
        bank_mesh.size = Vector3(178.0, 0.34, 2.2)
        bank.mesh = bank_mesh
        bank.position = Vector3(0, 0.12, bank_z)
        bank.material_override = _asset_material("res://assets/dirt.svg", Color(0.34, 0.29, 0.20), 0.98)
        add_child(bank)

    var rng := RandomNumberGenerator.new()
    rng.randomize()
    _build_survival_landmarks(float(design.get("world_size", 240.0)), rng)
    _build_mountain_outcrops(rng)
    for i in range(22):
        var rock := MeshInstance3D.new()
        var rock_mesh := SphereMesh.new()
        rock_mesh.radius = rng.randf_range(0.28, 0.82)
        rock_mesh.height = rock_mesh.radius * 0.75
        rock.mesh = rock_mesh
        rock.scale = Vector3(rng.randf_range(1.0, 1.8), 0.7, rng.randf_range(0.8, 1.4))
        var side := -1.0 if i % 2 == 0 else 1.0
        rock.position = Vector3(rng.randf_range(-82.0, 82.0), 0.16, -22.0 + side * rng.randf_range(6.0, 8.0))
        rock.material_override = _asset_material("res://assets/rock.svg", Color(0.36, 0.38, 0.35), 0.98)
        add_child(rock)

    # Mata amazônica densa acompanhando as duas margens do rio.
    _build_amazon_river_forest(rng)
    _build_ground_cover(rng, float(design.get("world_size", 240.0)))

    # Fauna por bioma: espécies reais, com tamanhos e pelagens diferentes.
    var wildlife := [
        # Tundra e regiões geladas
        {"name": "Raposa-do-ártico", "biome": "tundra", "color": Color(0.88, 0.90, 0.92), "size": 0.72, "ears": true, "antlers": false},
        {"name": "Rena", "biome": "tundra", "color": Color(0.48, 0.34, 0.23), "size": 1.18, "ears": true, "antlers": true},
        {"name": "Lobo-do-ártico", "biome": "tundra", "color": Color(0.70, 0.73, 0.76), "size": 1.02, "ears": true, "antlers": false},
        {"name": "Urso-polar", "biome": "tundra", "color": Color(0.91, 0.90, 0.82), "size": 1.48, "ears": true, "antlers": false},
        {"name": "Lebre-do-ártico", "biome": "tundra", "color": Color(0.82, 0.84, 0.86), "size": 0.52, "ears": true, "antlers": false},
        {"name": "Boi-almiscarado", "biome": "tundra", "color": Color(0.30, 0.25, 0.20), "size": 1.38, "ears": false, "antlers": true},
        # Deserto
        {"name": "Feneco", "biome": "deserto", "color": Color(0.84, 0.65, 0.39), "size": 0.62, "ears": true, "antlers": false},
        {"name": "Dromedário", "biome": "deserto", "color": Color(0.66, 0.48, 0.29), "size": 1.42, "ears": true, "antlers": false},
        {"name": "Gazela", "biome": "deserto", "color": Color(0.72, 0.58, 0.38), "size": 0.98, "ears": true, "antlers": true},
        {"name": "Tartaruga-do-deserto", "biome": "deserto", "color": Color(0.43, 0.38, 0.22), "size": 0.58, "ears": false, "antlers": false},
        {"name": "Lagarto-do-deserto", "biome": "deserto", "color": Color(0.52, 0.43, 0.27), "size": 0.48, "ears": false, "antlers": false},
        {"name": "Órix", "biome": "deserto", "color": Color(0.78, 0.72, 0.58), "size": 1.12, "ears": true, "antlers": true},
        # Floresta
        {"name": "Veado", "biome": "floresta", "color": Color(0.48, 0.30, 0.17), "size": 1.10, "ears": true, "antlers": true},
        {"name": "Javali", "biome": "floresta", "color": Color(0.28, 0.19, 0.13), "size": 0.96, "ears": true, "antlers": false},
        {"name": "Coelho", "biome": "floresta", "color": Color(0.58, 0.48, 0.38), "size": 0.52, "ears": true, "antlers": false},
        {"name": "Raposa-vermelha", "biome": "floresta", "color": Color(0.72, 0.29, 0.10), "size": 0.72, "ears": true, "antlers": false},
        {"name": "Lobo-cinzento", "biome": "floresta", "color": Color(0.40, 0.42, 0.43), "size": 1.02, "ears": true, "antlers": false},
        {"name": "Urso-pardo", "biome": "floresta", "color": Color(0.34, 0.22, 0.13), "size": 1.52, "ears": true, "antlers": false},
        {"name": "Alce", "biome": "floresta", "color": Color(0.38, 0.27, 0.18), "size": 1.48, "ears": true, "antlers": true},
        {"name": "Guaxinim", "biome": "floresta", "color": Color(0.36, 0.37, 0.38), "size": 0.66, "ears": true, "antlers": false},
        {"name": "Esquilo", "biome": "floresta", "color": Color(0.55, 0.30, 0.12), "size": 0.40, "ears": true, "antlers": false},
        # Animais domésticos para a futura área de fazenda
        {"name": "Vaca", "biome": "fazenda", "color": Color(0.78, 0.74, 0.65), "size": 1.42, "ears": true, "antlers": false},
        {"name": "Galinha", "biome": "fazenda", "color": Color(0.88, 0.84, 0.72), "size": 0.42, "ears": false, "antlers": false},
        {"name": "Ovelha", "biome": "fazenda", "color": Color(0.88, 0.86, 0.80), "size": 0.88, "ears": true, "antlers": false},
        {"name": "Porco", "biome": "fazenda", "color": Color(0.82, 0.53, 0.52), "size": 0.82, "ears": true, "antlers": false},
        {"name": "Cavalo", "biome": "fazenda", "color": Color(0.40, 0.23, 0.13), "size": 1.36, "ears": true, "antlers": false},
        {"name": "Cabra", "biome": "fazenda", "color": Color(0.66, 0.60, 0.48), "size": 0.86, "ears": true, "antlers": false},
        {"name": "Pato", "biome": "fazenda", "color": Color(0.78, 0.72, 0.52), "size": 0.48, "ears": false, "antlers": false},
        # Fauna de regiões montanhosas
        {"name": "Cabra-montesa", "biome": "montanha", "color": Color(0.52, 0.43, 0.32), "size": 0.98, "ears": true, "antlers": true},
        {"name": "Carneiro-selvagem", "biome": "montanha", "color": Color(0.48, 0.38, 0.28), "size": 1.08, "ears": true, "antlers": true},
        {"name": "Iaqui", "biome": "montanha", "color": Color(0.30, 0.23, 0.18), "size": 1.42, "ears": true, "antlers": false},
        {"name": "Marmota", "biome": "montanha", "color": Color(0.55, 0.43, 0.31), "size": 0.58, "ears": true, "antlers": false},
        {"name": "Leopardo-das-neves", "biome": "montanha", "color": Color(0.72, 0.70, 0.66), "size": 1.02, "ears": true, "antlers": false}
    ]
    # Textura compartilhada de pelagem: ruído fino em alta resolução sem criar
    # uma textura independente para cada animal.
    var fur_noise := FastNoiseLite.new()
    fur_noise.noise_type = FastNoiseLite.TYPE_SIMPLEX
    fur_noise.frequency = 0.075
    fur_noise.fractal_octaves = 4
    fur_noise.fractal_gain = 0.58
    var fur_texture := NoiseTexture2D.new()
    fur_texture.width = 1024
    fur_texture.height = 1024
    fur_texture.seamless = true
    fur_texture.noise = fur_noise
    for i in range(wildlife.size()):
        var info: Dictionary = wildlife[i]
        var animal := Node3D.new()
        animal.set_script(ANIMAL_SCRIPT)
        animal.set("target", player)
        animal.name = str(info["name"]).replace(" ", "_") + "_%d" % i
        animal.add_to_group("wildlife")
        var spawn_x := rng.randf_range(-28.0, -16.0) if info["biome"] == "tundra" else (rng.randf_range(16.0, 28.0) if info["biome"] == "deserto" else rng.randf_range(-12.0, 12.0))
        var spawn_z := rng.randf_range(-8.0, 32.0)
        if info["biome"] == "montanha":
            spawn_x = rng.randf_range(-8.0, 8.0)
            spawn_z = rng.randf_range(-34.0, -24.0)
        elif info["biome"] == "fazenda":
            spawn_x = rng.randf_range(-9.0, 9.0)
            spawn_z = rng.randf_range(12.0, 28.0)
        animal.position = Vector3(spawn_x, _terrain_height(spawn_x, spawn_z) + 0.04, spawn_z)
        var animal_size: float = float(info["size"])

        # Esqueleto procedural real: ossos controlam as articulacoes por BoneAttachment3D.
        var animal_skeleton := Skeleton3D.new()
        animal_skeleton.name = "Skeleton3D"
        animal.add_child(animal_skeleton)
        var root_bone := animal_skeleton.add_bone("root")
        var leg_bone_names := ["front_left", "front_right", "rear_left", "rear_right"]
        var leg_bone_positions := [
            Vector3(0.38, 0.62, -0.24),
            Vector3(0.38, 0.62, 0.24),
            Vector3(-0.38, 0.62, -0.24),
            Vector3(-0.38, 0.62, 0.24)
        ]
        for bone_i in range(leg_bone_names.size()):
            var bone_index := animal_skeleton.add_bone("leg_" + leg_bone_names[bone_i])
            animal_skeleton.set_bone_parent(bone_index, root_bone)
            animal_skeleton.set_bone_rest(bone_index, Transform3D(Basis(), leg_bone_positions[bone_i] * animal_size))
        var animal_name := str(info["name"])
        var has_fur := not (animal_name.contains("Tartaruga") or animal_name.contains("Lagarto") or animal_name.contains("Galinha") or animal_name.contains("Pato"))
        var coat := _material(info["color"], 0.96)
        if has_fur:
            coat.albedo_texture = fur_texture
            coat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
            coat.uv1_triplanar = true
            coat.uv1_scale = Vector3(2.8, 2.8, 2.8)
        var torso := MeshInstance3D.new()
        var torso_mesh := CapsuleMesh.new()
        torso_mesh.radius = 0.42 * animal_size
        torso_mesh.height = 1.35 * animal_size
        torso.mesh = torso_mesh
        torso.rotation.z = PI / 2.0
        torso.position.y = 0.78 * animal_size
        torso.material_override = coat
        animal.add_child(torso)

        # Cinco cascas sobrepostas criam volume de pelagem; cada camada
        # revela fios progressivamente mais longos, claros nas pontas e ao vento.
        if has_fur:
            var fur_tip_color: Color = info["color"].lightened(0.24)
            for shell_i in range(5):
                var shell_mesh := MeshInstance3D.new()
                shell_mesh.name = "FurShell_%d" % shell_i
                shell_mesh.mesh = torso_mesh
                shell_mesh.rotation = torso.rotation
                shell_mesh.position = torso.position
                shell_mesh.material_override = _fur_shell_material(
                    fur_texture,
                    info["color"],
                    fur_tip_color,
                    float(shell_i + 1) / 5.0,
                    0.095 * animal_size
                )
                animal.add_child(shell_mesh)

        # Camada de pelos curtos em instancing: milhares de fios estilizados
        # são desenhados em poucos lotes, acompanhando o volume do corpo.
        if has_fur:
            var fur_mesh := SphereMesh.new()
            fur_mesh.radius = 0.035
            fur_mesh.height = 0.14
            var fur_multi := MultiMesh.new()
            fur_multi.transform_format = MultiMesh.TRANSFORM_3D
            fur_multi.use_colors = true
            fur_multi.mesh = fur_mesh
            fur_multi.instance_count = 144
            for fur_i in range(fur_multi.instance_count):
                var fur_x := rng.randf_range(-0.57, 0.57) * animal_size
                var fur_angle := rng.randf_range(0.0, TAU)
                var fur_radius := rng.randf_range(0.34, 0.405) * animal_size
                var fur_y := 0.78 * animal_size + sin(fur_angle) * fur_radius
                var fur_z := cos(fur_angle) * fur_radius
                var fur_scale := Vector3(rng.randf_range(0.72, 1.18), rng.randf_range(0.72, 1.35), rng.randf_range(0.72, 1.18)) * animal_size
                var fur_basis := Basis().scaled(fur_scale)
                fur_multi.set_instance_transform(fur_i, Transform3D(fur_basis, Vector3(fur_x, fur_y, fur_z)))
                var fur_shade := rng.randf_range(0.78, 1.16)
                fur_multi.set_instance_color(fur_i, Color(fur_shade, fur_shade, fur_shade, 1.0))
            var fur_layer := MultiMeshInstance3D.new()
            fur_layer.multimesh = fur_multi
            fur_layer.material_override = coat
            animal.add_child(fur_layer)

        var head := MeshInstance3D.new()
        var head_mesh := SphereMesh.new()
        head_mesh.radius = 0.30 * animal_size
        head_mesh.height = 0.52 * animal_size
        head.mesh = head_mesh
        head.position = Vector3(0.66 * animal_size, 1.18 * animal_size, 0.0)
        head.material_override = coat
        animal.add_child(head)

        for leg_i in range(leg_bone_names.size()):
            var attachment := BoneAttachment3D.new()
            attachment.name = "Attach_" + leg_bone_names[leg_i]
            attachment.bone_name = "leg_" + leg_bone_names[leg_i]
            animal_skeleton.add_child(attachment)
            var leg := MeshInstance3D.new()
            var leg_mesh := CylinderMesh.new()
            leg_mesh.top_radius = 0.065 * animal_size
            leg_mesh.bottom_radius = 0.085 * animal_size
            leg_mesh.height = 0.62 * animal_size
            leg.mesh = leg_mesh
            leg.position = Vector3(0.0, -0.31 * animal_size, 0.0)
            leg.material_override = coat
            attachment.add_child(leg)
            var hoof := MeshInstance3D.new()
            var hoof_mesh := SphereMesh.new()
            hoof_mesh.radius = 0.105 * animal_size
            hoof_mesh.height = 0.16 * animal_size
            hoof.mesh = hoof_mesh
            hoof.position = Vector3(0.0, -0.565 * animal_size, 0.0)
            hoof.scale = Vector3(1.0, 0.72, 0.9)
            hoof.material_override = _material(Color(0.16, 0.13, 0.10), 0.98)
            attachment.add_child(hoof)

        # Focinho, olhos e cauda dão leitura anatômica melhor às espécies.
        var muzzle := MeshInstance3D.new()
        var muzzle_mesh := SphereMesh.new()
        muzzle_mesh.radius = 0.16 * animal_size
        muzzle_mesh.height = 0.20 * animal_size
        muzzle.mesh = muzzle_mesh
        muzzle.position = Vector3(0.88 * animal_size, 1.08 * animal_size, 0.0)
        muzzle.scale = Vector3(1.25, 0.82, 0.9)
        muzzle.material_override = _material(info["color"].darkened(0.12), 0.94)
        animal.add_child(muzzle)
        for eye_side in [-1.0, 1.0]:
            var eye := MeshInstance3D.new()
            eye.name = "AnimalEye"
            var eye_mesh := SphereMesh.new()
            eye_mesh.radius = 0.052 * animal_size
            eye_mesh.height = 0.074 * animal_size
            eye.mesh = eye_mesh
            eye.position = Vector3(0.79 * animal_size, 1.27 * animal_size, eye_side * 0.245 * animal_size)
            var eye_base := StandardMaterial3D.new()
            eye_base.albedo_color = Color(0.88, 0.82, 0.68)
            eye_base.roughness = 0.22
            eye_base.metallic = 0.0
            eye_base.clearcoat_enabled = true
            eye_base.clearcoat = 1.0
            eye_base.clearcoat_roughness = 0.045
            eye.material_override = eye_base
            animal.add_child(eye)

            var iris := MeshInstance3D.new()
            iris.name = "Iris"
            var iris_mesh := SphereMesh.new()
            iris_mesh.radius = 0.031 * animal_size
            iris_mesh.height = 0.045 * animal_size
            iris.mesh = iris_mesh
            iris.position = Vector3(0.018 * animal_size, 0.0, eye_side * 0.006 * animal_size)
            var iris_mat := StandardMaterial3D.new()
            iris_mat.albedo_color = Color(0.36, 0.20, 0.075)
            iris_mat.roughness = 0.28
            iris_mat.clearcoat_enabled = true
            iris_mat.clearcoat = 0.72
            iris_mat.clearcoat_roughness = 0.08
            iris.material_override = iris_mat
            eye.add_child(iris)

            var pupil := MeshInstance3D.new()
            pupil.name = "Pupil"
            var pupil_mesh := SphereMesh.new()
            pupil_mesh.radius = 0.014 * animal_size
            pupil_mesh.height = 0.025 * animal_size
            pupil.mesh = pupil_mesh
            pupil.position = Vector3(0.043 * animal_size, 0.0, eye_side * 0.006 * animal_size)
            var pupil_mat := StandardMaterial3D.new()
            pupil_mat.albedo_color = Color(0.008, 0.006, 0.004)
            pupil_mat.roughness = 0.12
            pupil_mat.clearcoat_enabled = true
            pupil_mat.clearcoat = 1.0
            pupil_mat.clearcoat_roughness = 0.025
            pupil.material_override = pupil_mat
            eye.add_child(pupil)

            var cornea := MeshInstance3D.new()
            cornea.name = "Cornea"
            var cornea_mesh := SphereMesh.new()
            cornea_mesh.radius = 0.054 * animal_size
            cornea_mesh.height = 0.076 * animal_size
            cornea.mesh = cornea_mesh
            cornea.position = Vector3(0.022 * animal_size, 0.0, eye_side * 0.006 * animal_size)
            var cornea_mat := StandardMaterial3D.new()
            cornea_mat.albedo_color = Color(0.78, 0.90, 1.0, 0.16)
            cornea_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
            cornea_mat.shading_mode = BaseMaterial3D.SHADING_MODE_PER_PIXEL
            cornea_mat.roughness = 0.025
            cornea_mat.metallic = 0.0
            cornea_mat.clearcoat_enabled = true
            cornea_mat.clearcoat = 1.0
            cornea_mat.clearcoat_roughness = 0.015
            cornea_mat.refraction_enabled = true
            cornea_mat.refraction_scale = 0.035
            cornea.material_override = cornea_mat
            eye.add_child(cornea)
        var tail := MeshInstance3D.new()
        var tail_mesh := CapsuleMesh.new()
        tail_mesh.radius = 0.075 * animal_size
        tail_mesh.height = 0.42 * animal_size
        tail.mesh = tail_mesh
        tail.position = Vector3(-0.70 * animal_size, 0.94 * animal_size, 0.0)
        tail.rotation.z = -0.82
        tail.material_override = coat
        animal.add_child(tail)

        if bool(info["ears"]):
            for ear_side in [-1.0, 1.0]:
                var ear := MeshInstance3D.new()
                var ear_mesh := SphereMesh.new()
                ear_mesh.radius = 0.12 * animal_size
                ear_mesh.height = 0.34 * animal_size
                ear.mesh = ear_mesh
                ear.position = Vector3(0.58 * animal_size, 1.48 * animal_size, ear_side * 0.19 * animal_size)
                ear.scale = Vector3(0.72, 1.35, 0.72)
                ear.material_override = coat
                animal.add_child(ear)
        if bool(info["antlers"]):
            for antler_side in [-1.0, 1.0]:
                var antler := MeshInstance3D.new()
                var antler_mesh := CylinderMesh.new()
                antler_mesh.top_radius = 0.025 * animal_size
                antler_mesh.bottom_radius = 0.055 * animal_size
                antler_mesh.height = 0.58 * animal_size
                antler.mesh = antler_mesh
                antler.position = Vector3(0.62 * animal_size, 1.62 * animal_size, antler_side * 0.20 * animal_size)
                antler.rotation.z = -0.28
                antler.material_override = _material(Color(0.30, 0.22, 0.14))
                animal.add_child(antler)
        add_child(animal)

    # Peixes visíveis no rio, com textura de escamas.
    for i in range(7):
        var fish := Node3D.new()
        fish.name = "Peixe_Rio_%d" % i
        var fish_x := -27.0 + float(i) * 8.5
        fish.position = Vector3(fish_x, 0.34 + float(i % 2) * 0.08, _river_center_z(fish_x) + float(i % 3) * 1.8 - 1.8)
        fish.rotation.y = float(i % 2) * PI
        var fish_body := MeshInstance3D.new()
        var fish_mesh := SphereMesh.new()
        fish_mesh.radius = 0.34
        fish_mesh.height = 0.42
        fish_body.mesh = fish_mesh
        fish_body.scale = Vector3(1.7, 0.72, 0.72)
        fish_body.material_override = _asset_material("res://assets/fish_scales.svg", Color(0.55, 0.78, 0.80), 0.38)
        fish.add_child(fish_body)
        var fish_tail := MeshInstance3D.new()
        var tail_mesh := PrismMesh.new()
        tail_mesh.size = Vector3(0.38, 0.34, 0.10)
        fish_tail.mesh = tail_mesh
        fish_tail.position.x = -0.58
        fish_tail.material_override = _asset_material("res://assets/fish_scales.svg", Color(0.38, 0.62, 0.66), 0.42)
        fish.add_child(fish_tail)
        add_child(fish)

    # Fogueira de acampamento próxima ao ponto inicial, com toras, pedras, chama e luz.
    var campfire := Node3D.new()
    campfire.name = "Fogueira"
    campfire.position = Vector3(5.0, 0.0, 10.0)
    for i in range(4):
        var log := MeshInstance3D.new()
        var log_mesh := CylinderMesh.new()
        log_mesh.top_radius = 0.16
        log_mesh.bottom_radius = 0.16
        log_mesh.height = 1.35
        log.mesh = log_mesh
        log.rotation.z = PI / 2.0
        log.rotation.y = float(i) * PI / 2.0
        log.position.y = 0.18
        log.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.25, 0.13, 0.07))
        campfire.add_child(log)
    var flame := MeshInstance3D.new()
    var flame_mesh := SphereMesh.new()
    flame_mesh.radius = 0.42
    flame_mesh.height = 0.95
    flame.mesh = flame_mesh
    flame.position.y = 0.62
    flame.material_override = _material(Color(1.0, 0.36, 0.06), 0.35)
    campfire.add_child(flame)
    var fire_light := OmniLight3D.new()
    fire_light.position.y = 1.0
    fire_light.light_color = Color(1.0, 0.48, 0.18)
    fire_light.light_energy = 1.3
    fire_light.omni_range = 8.0
    campfire.add_child(fire_light)
    add_child(campfire)

    # Caverna rochosa explorável com entrada em arco, túnel escuro e iluminação suave.
    var cave := Node3D.new()
    cave.name = "Caverna"
    cave.position = Vector3(-25.0, 0.0, 18.0)
    var cave_material := _asset_material("res://assets/rock.svg", Color(0.19, 0.20, 0.19), 0.98)
    for side in [-1.0, 1.0]:
        for j in range(5):
            var boulder_body := StaticBody3D.new()
            boulder_body.position = Vector3(side * (2.2 + float(j % 2) * 0.3), 1.2 + float(j) * 0.72, -float(j) * 1.6)
            var boulder := MeshInstance3D.new()
            var boulder_mesh := SphereMesh.new()
            boulder_mesh.radius = 1.65 if j % 2 == 0 else 1.25
            boulder_mesh.height = boulder_mesh.radius * 1.5
            boulder.mesh = boulder_mesh
            boulder.material_override = cave_material
            boulder_body.add_child(boulder)
            var boulder_collision := CollisionShape3D.new()
            var boulder_shape := SphereShape3D.new()
            boulder_shape.radius = boulder_mesh.radius * 0.88
            boulder_collision.shape = boulder_shape
            boulder_collision.scale = Vector3(1.0, 0.75, 1.0)
            boulder_body.add_child(boulder_collision)
            cave.add_child(boulder_body)
    var roof_body := StaticBody3D.new()
    var roof := MeshInstance3D.new()
    var roof_mesh := SphereMesh.new()
    roof_mesh.radius = 3.5
    roof_mesh.height = 3.0
    roof.mesh = roof_mesh
    roof.scale = Vector3(1.0, 0.7, 2.4)
    roof.position = Vector3(0, 3.5, -4.0)
    roof.material_override = cave_material
    roof_body.add_child(roof)
    var roof_collision := CollisionShape3D.new()
    var roof_shape := SphereShape3D.new()
    roof_shape.radius = 3.35
    roof_collision.shape = roof_shape
    roof_collision.scale = Vector3(1.0, 0.7, 2.4)
    roof_collision.position = roof.position
    roof_body.add_child(roof_collision)
    cave.add_child(roof_body)
    var floor_body := StaticBody3D.new()
    var inner := MeshInstance3D.new()
    var inner_mesh := BoxMesh.new()
    inner_mesh.size = Vector3(3.4, 0.15, 15.0)
    inner.mesh = inner_mesh
    inner.position = Vector3(0, 0.04, -8.0)
    inner.material_override = _material(Color(0.12, 0.12, 0.11))
    floor_body.add_child(inner)
    var floor_collision := CollisionShape3D.new()
    var floor_shape := BoxShape3D.new()
    floor_shape.size = inner_mesh.size
    floor_collision.shape = floor_shape
    floor_collision.position = inner.position
    floor_body.add_child(floor_collision)
    cave.add_child(floor_body)
    var cave_light := OmniLight3D.new()
    cave_light.position = Vector3(0, 2.0, -5.0)
    cave_light.light_color = Color(0.72, 0.78, 0.88)
    cave_light.light_energy = 0.45
    cave_light.omni_range = 10.0
    cave.add_child(cave_light)
    add_child(cave)

    # Pequeno lago conectado visualmente ao curso principal.
    var pool := MeshInstance3D.new()
    var pool_mesh := CylinderMesh.new()
    pool_mesh.top_radius = 5.2
    pool_mesh.bottom_radius = 5.2
    pool_mesh.height = 0.08
    pool.mesh = pool_mesh
    pool.position = Vector3(27.0, 0.08, -22.0)
    pool.material_override = water_material
    add_child(pool)

func _setup_survival_systems() -> void:
    var rng := RandomNumberGenerator.new()
    rng.randomize()
    var resource_types := ["Frutas", "Madeira", "Pedra"]
    for i in range(24):
        var resource_type: String = resource_types[i % resource_types.size()]
        var pickup := Area3D.new()
        pickup.name = "Recurso_" + resource_type + "_" + str(i)
        pickup.position = Vector3(rng.randf_range(-34.0, 34.0), 0.8, rng.randf_range(-8.0, 36.0))
        var collider := CollisionShape3D.new()
        var sphere := SphereShape3D.new()
        sphere.radius = 1.15
        collider.shape = sphere
        pickup.add_child(collider)
        var visual := MeshInstance3D.new()
        if resource_type == "Madeira":
            var trunk := CylinderMesh.new()
            trunk.top_radius = 0.22
            trunk.bottom_radius = 0.32
            trunk.height = 1.1
            visual.mesh = trunk
            visual.material_override = _material(Color(0.34, 0.19, 0.09))
        elif resource_type == "Pedra":
            var rock := SphereMesh.new()
            rock.radius = 0.48
            rock.height = 0.62
            visual.mesh = rock
            visual.material_override = _material(Color(0.42, 0.44, 0.43))
        else:
            var fruit := SphereMesh.new()
            fruit.radius = 0.38
            fruit.height = 0.52
            visual.mesh = fruit
            visual.material_override = _material(Color(0.78, 0.16, 0.12))
        visual.position.y = 0.2
        pickup.add_child(visual)
        pickup.body_entered.connect(_on_survival_resource_entered.bind(pickup, resource_type))
        add_child(pickup)

func _on_survival_resource_entered(body: Node3D, pickup: Area3D, resource_type: String) -> void:
    if body != player or not is_instance_valid(pickup):
        return
    var amount := 1
    if resource_type == "Madeira" and inventory.call("get_count", "Machado") > 0:
        amount = 2
    elif resource_type == "Pedra" and inventory.call("get_count", "Picareta") > 0:
        amount = 2
    inventory.call("add_item", resource_type, amount)
    _refresh_inventory_ui()
    pickup.queue_free()
    win_label.text = "Coletado: %s × %d" % [resource_type, amount]
    SAVE_SCRIPT.save_session(str(design.get("title", "NEXORA")), inventory.call("to_dict"), collected, str(design.get("world_id", "main")))

func _update_survival(delta: float) -> void:
    survival_tick += delta
    if survival_tick >= 8.0:
        survival_tick = 0.0
        var region_x := player.global_position.x if is_instance_valid(player) else 0.0
        if region_x > 14.0:
            hunger = max(0.0, hunger - 1.0)
            thirst = max(0.0, thirst - 2.8)
            if is_instance_valid(win_label):
                win_label.text = "Calor do deserto: procure água e sombra."
        elif region_x < -14.0:
            hunger = max(0.0, hunger - 1.8)
            thirst = max(0.0, thirst - 1.2)
            if is_instance_valid(win_label):
                win_label.text = "Frio intenso: mantenha comida e procure abrigo."
        else:
            hunger = max(0.0, hunger - 1.0)
            thirst = max(0.0, thirst - 1.5)
        _refresh_survival_hud()
    if hunger <= 0.0 or thirst <= 0.0:
        survival_damage_tick += delta
        if survival_damage_tick >= 12.0:
            survival_damage_tick = 0.0
            if is_instance_valid(player):
                player.call("take_damage", 5)

func _update_temperature(delta: float) -> void:
    if not is_instance_valid(player):
        return
    temperature_tick += delta
    if temperature_tick < 5.0:
        return
    var elapsed := temperature_tick
    temperature_tick = 0.0
    var x := player.global_position.x
    var target_temperature := 37.0
    if x > 14.0:
        target_temperature = 39.0
    elif x < -14.0:
        target_temperature = 35.5
    if night_state:
        target_temperature -= 0.8
    if weather_index >= 2:
        target_temperature -= 1.0
    elif weather_index == 1:
        target_temperature -= 0.25
    var near_fire := player.global_position.distance_to(Vector3(5.0, 0.0, 10.0)) <= 7.0
    var near_village := is_instance_valid(settlement_root) and player.global_position.distance_to(settlement_root.global_position) <= 13.0
    if near_fire:
        target_temperature += 1.0
    elif near_village:
        target_temperature += 0.35
    body_temperature = move_toward(body_temperature, target_temperature, elapsed * 0.035)
    body_temperature = clampf(body_temperature, 33.0, 41.0)
    if is_instance_valid(temperature_label):
        var condition := "NORMAL"
        if body_temperature < 35.5:
            condition = "FRIO"
        elif body_temperature > 38.5:
            condition = "CALOR"
        temperature_label.text = "Temperatura: %.1f °C • %s" % [body_temperature, condition]
    if body_temperature > 38.5:
        thirst = maxf(0.0, thirst - elapsed * 0.08)
    if body_temperature < 35.0 or body_temperature > 40.0:
        temperature_damage_tick += elapsed
        if temperature_damage_tick >= 15.0:
            temperature_damage_tick = 0.0
            player.call("take_damage", 3)
    else:
        temperature_damage_tick = 0.0
    _refresh_survival_hud()

func _refresh_survival_hud() -> void:
    if is_instance_valid(survival_label):
        survival_label.text = "Fome: %d%%  |  Sede: %d%%" % [int(hunger), int(thirst)]
    if is_instance_valid(drink_button) and is_instance_valid(player):
        drink_button.disabled = player.global_position.distance_to(Vector3(0, 0, -22)) > 12.0
    if is_instance_valid(fish_button) and is_instance_valid(player):
        fish_button.disabled = player.global_position.distance_to(Vector3(0, 0, -22)) > 12.0
    if is_instance_valid(cook_button) and is_instance_valid(player):
        cook_button.disabled = player.global_position.distance_to(Vector3(5.0, 0.0, 10.0)) > 6.0

func _make_seeds() -> void:
    if inventory.call("get_count", "Frutas") <= 0:
        win_label.text = "Colete frutas para preparar sementes."
        return
    inventory.call("add_item", "Frutas", -1)
    inventory.call("add_item", "Sementes", 2)
    _refresh_inventory_ui()
    win_label.text = "Você preparou 2 sementes para plantar."

func _plant_crop() -> void:
    if inventory.call("get_count", "Sementes") <= 0:
        win_label.text = "Prepare sementes usando frutas primeiro."
        return
    if farm_plots.size() >= 8:
        win_label.text = "Limite de 8 canteiros. Colha uma plantação primeiro."
        return
    inventory.call("add_item", "Sementes", -1)
    var plot := Node3D.new()
    plot.name = "Canteiro"
    var soil := MeshInstance3D.new()
    var soil_mesh := BoxMesh.new()
    soil_mesh.size = Vector3(2.2, 0.18, 2.2)
    soil.mesh = soil_mesh
    soil.position.y = 0.09
    soil.material_override = _material(Color(0.25, 0.16, 0.09))
    plot.add_child(soil)
    var crop := MeshInstance3D.new()
    var crop_mesh := SphereMesh.new()
    crop_mesh.radius = 0.22
    crop_mesh.height = 0.5
    crop.mesh = crop_mesh
    crop.position.y = 0.42
    crop.material_override = _material(Color(0.25, 0.55, 0.18))
    plot.add_child(crop)
    plot.global_position = player.global_position + -player.global_transform.basis.z * 3.0
    plot.global_position.y = 0.0
    add_child(plot)
    farm_plots.append({"root": plot, "crop": crop, "timer": 0.0, "moisture": 60.0, "grown": false})
    _refresh_inventory_ui()
    win_label.text = "Semente plantada! Chuva ajuda a plantação; tempo seco exige cuidado."

func _update_farms(delta: float) -> void:
    for plot_data in farm_plots:
        if bool(plot_data.get("grown", false)):
            continue
        var moisture := float(plot_data.get("moisture", 60.0))
        if weather_index >= 2:
            moisture = minf(100.0, moisture + delta * 2.0)
        elif weather_index == 0:
            moisture = maxf(0.0, moisture - delta * 0.35)
        else:
            moisture = maxf(0.0, moisture - delta * 0.12)
        plot_data["moisture"] = moisture
        var growth_rate := 1.0
        if moisture < 25.0:
            growth_rate = 0.2
        elif moisture < 40.0:
            growth_rate = 0.55
        elif moisture > 85.0:
            growth_rate = 0.8
        plot_data["timer"] = float(plot_data.get("timer", 0.0)) + delta * growth_rate
        var crop: MeshInstance3D = plot_data.get("crop")
        if is_instance_valid(crop):
            var progress: float = clamp(float(plot_data["timer"]) / 30.0, 0.0, 1.0)
            crop.scale = Vector3.ONE * (0.35 + progress * 1.4)
            crop.position.y = 0.25 + progress * 0.75
            if moisture < 25.0:
                crop.material_override = _material(Color(0.55, 0.38, 0.16))
            elif progress >= 1.0:
                plot_data["grown"] = true
                crop.material_override = _material(Color(0.72, 0.68, 0.20))

func _harvest_crop() -> void:
    var harvested := 0
    for i in range(farm_plots.size() - 1, -1, -1):
        var plot_data: Dictionary = farm_plots[i]
        var root: Node3D = plot_data.get("root")
        if not is_instance_valid(root) or player.global_position.distance_to(root.global_position) > 6.0:
            continue
        if not bool(plot_data.get("grown", false)):
            win_label.text = "A plantação ainda está crescendo. Aguarde 30 segundos."
            continue
        root.queue_free()
        farm_plots.remove_at(i)
        harvested += 1
    if harvested > 0:
        inventory.call("add_item", "Frutas", harvested * 3)
        hunger = min(100.0, hunger + harvested * 8.0)
        _refresh_inventory_ui()
        _refresh_survival_hud()
        win_label.text = "Colheita concluída: %d frutas recebidas." % (harvested * 3)
    elif win_label.text == "":
        win_label.text = "Chegue perto de um canteiro pronto para colher."

func _eat_food() -> void:
    if inventory.call("get_count", "Frutas") <= 0:
        win_label.text = "Colete frutas para comer."
        return
    inventory.call("add_item", "Frutas", -1)
    _refresh_inventory_ui()
    hunger = min(100.0, hunger + 28.0)
    _refresh_survival_hud()
    win_label.text = "Você comeu frutas."

func _drink_water() -> void:
    if not is_instance_valid(player) or absf(player.global_position.x) > 92.0 or absf(player.global_position.z - _river_center_z(player.global_position.x)) > 12.0:
        win_label.text = "Chegue perto do rio para beber."
        return
    thirst = min(100.0, thirst + 35.0)
    _refresh_survival_hud()
    win_label.text = "Você bebeu água do rio."

func _fish() -> void:
    if not is_instance_valid(player) or absf(player.global_position.x) > 92.0 or absf(player.global_position.z - _river_center_z(player.global_position.x)) > 12.0:
        win_label.text = "Chegue à margem do rio para pescar."
        return
    var rng := RandomNumberGenerator.new()
    rng.randomize()
    if rng.randf() > 0.18:
        var species: String = FISH_SPECIES[rng.randi_range(0, FISH_SPECIES.size() - 1)]
        inventory.call("add_item", "Peixe cru: " + species, 1)
        win_label.text = "Você pescou: %s! Leve-o à fogueira." % species
    else:
        win_label.text = "Os peixes não morderam. Tente novamente."
    _refresh_inventory_ui()
    SAVE_SCRIPT.save_session(str(design.get("title", "NEXORA")), inventory.call("to_dict"), collected, str(design.get("world_id", "main")))

func _cook_fish() -> void:
    if not is_instance_valid(player) or player.global_position.distance_to(Vector3(5.0, 0.0, 10.0)) > 6.0:
        win_label.text = "Chegue perto da fogueira para cozinhar."
        return
    var inventory_data: Dictionary = inventory.call("to_dict")
    var items: Dictionary = inventory_data.get("items", {})
    var raw_fish_name := ""
    for item_name in items.keys():
        if str(item_name).begins_with("Peixe cru: ") and int(items[item_name]) > 0:
            raw_fish_name = str(item_name)
            break
    if raw_fish_name.is_empty():
        win_label.text = "Você precisa pescar primeiro."
        return
    if inventory.call("get_count", "Madeira") <= 0:
        win_label.text = "Colete madeira para alimentar a fogueira."
        return
    var species := raw_fish_name.trim_prefix("Peixe cru: ")
    inventory.call("add_item", raw_fish_name, -1)
    inventory.call("add_item", "Madeira", -1)
    inventory.call("add_item", "Peixe assado: " + species, 1)
    hunger = min(100.0, hunger + 42.0)
    _refresh_inventory_ui()
    _refresh_survival_hud()
    win_label.text = "Peixe %s assado! Sua fome foi recuperada." % species
    SAVE_SCRIPT.save_session(str(design.get("title", "NEXORA")), inventory.call("to_dict"), collected, str(design.get("world_id", "main")))

func _build_settlement() -> void:
    var village := Node3D.new()
    settlement_root = village
    village.name = "AldeiaInicial"
    village.position = Vector3(-18.0, 0.0, 8.0)
    add_child(village)
    for i in range(3):
        var house := Node3D.new()
        house.name = "Casa_%d" % i
        house.position = Vector3(float(i) * 6.0, 0.0, 0.0)
        var base := MeshInstance3D.new()
        var base_mesh := BoxMesh.new()
        base_mesh.size = Vector3(4.0, 2.4, 3.6)
        base.mesh = base_mesh
        base.position.y = 1.2
        base.material_override = _material(Color(0.48, 0.34, 0.21))
        house.add_child(base)
        var roof := MeshInstance3D.new()
        var roof_mesh := PrismMesh.new()
        roof_mesh.size = Vector3(4.5, 1.4, 4.0)
        roof.mesh = roof_mesh
        roof.position.y = 3.1
        roof.material_override = _material(Color(0.24, 0.17, 0.12))
        house.add_child(roof)
        village.add_child(house)
    for i in range(3):
        var villager := Node3D.new()
        villager.name = "Morador_%d" % i
        villager.position = Vector3(-5.0 + float(i) * 3.0, 0.0, 4.0)
        var body := MeshInstance3D.new()
        var body_mesh := CapsuleMesh.new()
        body_mesh.radius = 0.32
        body_mesh.height = 1.55
        body.mesh = body_mesh
        body.position.y = 0.78
        body.material_override = _material(Color(0.58, 0.38, 0.24))
        villager.add_child(body)
        var head := MeshInstance3D.new()
        var head_mesh := SphereMesh.new()
        head_mesh.radius = 0.25
        head.mesh = head_mesh
        head.position.y = 1.72
        head.material_override = _material(Color(0.72, 0.52, 0.36))
        villager.add_child(head)
        village.add_child(villager)

func _has_resources(wood: int, stone: int) -> bool:
    return inventory.call("get_count", "Madeira") >= wood and inventory.call("get_count", "Pedra") >= stone

func _save_inventory_progress() -> void:
    if not is_instance_valid(inventory):
        return
    SAVE_SCRIPT.save_session(
        str(design.get("title", "NEXORA SURVIVAL")),
        inventory.call("to_dict"),
        collected,
        str(design.get("world_id", "main"))
    )
    _save_local_survival_world()
    _save_multiplayer_world()

func _craft_table() -> void:
    if inventory.call("get_count", "Mesa de trabalho") > 0:
        win_label.text = "Você já tem uma mesa de trabalho."
        return
    if not _has_resources(4, 2):
        win_label.text = "Mesa exige 4 madeiras e 2 pedras."
        return
    inventory.call("add_item", "Madeira", -4)
    inventory.call("add_item", "Pedra", -2)
    inventory.call("add_item", "Mesa de trabalho", 1)
    var table := MeshInstance3D.new()
    var table_mesh := BoxMesh.new()
    table_mesh.size = Vector3(1.5, 0.9, 1.1)
    table.mesh = table_mesh
    table.position = player.global_position + -player.global_transform.basis.z * 2.0 + Vector3(0, 0.45, 0)
    table.material_override = _material(Color(0.35, 0.20, 0.10))
    add_child(table)
    win_label.text = "Mesa de trabalho construída! Agora você pode fabricar ferramentas."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _craft_axe() -> void:
    if inventory.call("get_count", "Mesa de trabalho") <= 0:
        win_label.text = "Construa uma mesa de trabalho primeiro."
        return
    if inventory.call("get_count", "Machado") > 0:
        win_label.text = "Você já possui um machado."
        return
    if not _has_resources(3, 2):
        win_label.text = "Machado exige 3 madeiras e 2 pedras."
        return
    inventory.call("add_item", "Madeira", -3)
    inventory.call("add_item", "Pedra", -2)
    inventory.call("add_item", "Machado", 1)
    win_label.text = "Machado fabricado."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _craft_pickaxe() -> void:
    if inventory.call("get_count", "Mesa de trabalho") <= 0:
        win_label.text = "Construa uma mesa de trabalho primeiro."
        return
    if inventory.call("get_count", "Picareta") > 0:
        win_label.text = "Você já possui uma picareta."
        return
    if not _has_resources(2, 3):
        win_label.text = "Picareta exige 2 madeiras e 3 pedras."
        return
    inventory.call("add_item", "Madeira", -2)
    inventory.call("add_item", "Pedra", -3)
    inventory.call("add_item", "Picareta", 1)
    win_label.text = "Picareta fabricada."
    _refresh_inventory_ui()
    _save_inventory_progress()


func _nearby_world_nodes(group_name: String, max_distance: float) -> Array:
    var found: Array = []
    for node in get_tree().get_nodes_in_group(group_name):
        if is_instance_valid(node) and node.global_position.distance_to(player.global_position) <= max_distance:
            found.append(node)
    return found


func _craft_sickle() -> void:
    if inventory.call("get_count", "Mesa de trabalho") <= 0:
        win_label.text = "Construa uma mesa de trabalho primeiro."
        return
    if inventory.call("get_count", "Foice") > 0:
        win_label.text = "Você já possui uma foice."
        return
    if not _has_resources(2, 2):
        win_label.text = "Foice exige 2 madeiras e 2 pedras."
        return
    inventory.call("add_item", "Madeira", -2)
    inventory.call("add_item", "Pedra", -2)
    inventory.call("add_item", "Foice", 1)
    win_label.text = "Foice fabricada."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _craft_hoe() -> void:
    if inventory.call("get_count", "Mesa de trabalho") <= 0:
        win_label.text = "Construa uma mesa de trabalho primeiro."
        return
    if inventory.call("get_count", "Enxada") > 0:
        win_label.text = "Você já possui uma enxada."
        return
    if not _has_resources(3, 1):
        win_label.text = "Enxada exige 3 madeiras e 1 pedra."
        return
    inventory.call("add_item", "Madeira", -3)
    inventory.call("add_item", "Pedra", -1)
    inventory.call("add_item", "Enxada", 1)
    win_label.text = "Enxada fabricada."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _fell_nearby_tree() -> void:
    if inventory.call("get_count", "Machado") <= 0:
        win_label.text = "Você precisa fabricar um machado na mesa de trabalho."
        return
    var trees := _nearby_world_nodes("harvestable_trees", 4.5)
    if trees.is_empty():
        win_label.text = "Chegue perto de uma árvore para cortá-la."
        return
    var tree: Node3D = trees[0]
    var tree_pos := tree.global_position
    var stump := MeshInstance3D.new()
    var stump_mesh := CylinderMesh.new()
    stump_mesh.top_radius = 0.28
    stump_mesh.bottom_radius = 0.36
    stump_mesh.height = 0.34
    stump.mesh = stump_mesh
    stump.position = Vector3(tree_pos.x, _terrain_height(tree_pos.x, tree_pos.z) + 0.17, tree_pos.z)
    stump.material_override = _asset_material("res://assets/bark_pbr.jpg", Color(0.30, 0.19, 0.11))
    add_child(stump)
    tree.queue_free()
    inventory.call("add_item", "Madeira", 5)
    inventory.call("add_item", "Fibra", 2)
    win_label.text = "Árvore derrubada! +5 madeiras, +2 fibras. O toco ficou no local."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _clear_nearby_brush() -> void:
    if inventory.call("get_count", "Foice") <= 0:
        win_label.text = "Fabrique uma foice para cortar o mato."
        return
    var brush := _nearby_world_nodes("harvestable_brush", 4.5)
    if brush.is_empty():
        win_label.text = "Não há arbustos próximos para limpar."
        return
    var removed := 0
    for node in brush:
        if removed >= 5:
            break
        node.queue_free()
        removed += 1
    inventory.call("add_item", "Fibra", removed * 2)
    cleared_vegetation += removed
    win_label.text = "Mato limpo! +%d fibras." % (removed * 2)
    _refresh_inventory_ui()
    _save_inventory_progress()

func _prepare_ground() -> void:
    if inventory.call("get_count", "Enxada") <= 0:
        win_label.text = "Fabrique uma enxada para preparar o terreno."
        return
    var target := player.global_position + -player.global_transform.basis.z * 4.0
    var cell := Vector2i(roundi(target.x / 3.5), roundi(target.z / 3.5))
    if prepared_ground.has(cell):
        win_label.text = "Este pedaço de terreno já está preparado."
        return
    prepared_ground.append(cell)
    var patch := MeshInstance3D.new()
    var patch_mesh := PlaneMesh.new()
    patch_mesh.size = Vector2(3.3, 3.3)
    patch.mesh = patch_mesh
    patch.position = Vector3(float(cell.x) * 3.5, _terrain_height(float(cell.x) * 3.5, float(cell.y) * 3.5) + 0.035, float(cell.y) * 3.5)
    patch.material_override = _asset_material("res://assets/dirt.svg", Color(0.34, 0.24, 0.15))
    patch.name = "TerraPreparada"
    add_child(patch)
    win_label.text = "Terra preparada! Agora construa sobre este pedaço."
    _save_inventory_progress()

func _is_ground_prepared(position: Vector3) -> bool:
    var cell := Vector2i(roundi(position.x / 3.5), roundi(position.z / 3.5))
    return prepared_ground.has(cell)


func _place_building_piece(piece_name: String, size: Vector3, color: Color, cost: int) -> void:
    if multiplayer.multiplayer_peer != null and not multiplayer.is_server():
        win_label.text = "Somente o anfitrião pode construir neste mundo."
        return
    if not room_code.is_empty() and not network_is_host:
        win_label.text = "Somente o anfitrião pode construir neste mundo."
        return
    var forward := -player.global_transform.basis.z
    var base := player.global_position + forward * 4.0
    if not _is_ground_prepared(base):
        win_label.text = "Limpe as árvores e o mato e prepare o chão com a enxada antes de construir."
        return
    if inventory.call("get_count", "Madeira") < cost:
        win_label.text = "%s exige %d madeiras." % [piece_name, cost]
        return
    inventory.call("add_item", "Madeira", -cost)
    var piece := StaticBody3D.new()
    piece.name = piece_name
    var visual := MeshInstance3D.new()
    var mesh := BoxMesh.new()
    mesh.size = size
    visual.mesh = mesh
    visual.material_override = _material(color)
    piece.add_child(visual)
    var collision := CollisionShape3D.new()
    var shape := BoxShape3D.new()
    shape.size = size
    collision.shape = shape
    piece.add_child(collision)
    var right := player.global_transform.basis.x
    if piece_name == "Piso":
        piece.global_position = base + Vector3(0, size.y * 0.5, 0)
    elif piece_name == "Telhado":
        piece.global_position = base + Vector3(0, 2.65, 0)
    elif piece_name == "Porta":
        piece.global_position = base + forward * 1.62 + Vector3(0, size.y * 0.5, 0)
    else:
        var wall_count := get_tree().get_nodes_in_group("survival_walls").size()
        if wall_count % 3 == 0:
            piece.global_position = base + right * 1.62 + Vector3(0, size.y * 0.5, 0)
        elif wall_count % 3 == 1:
            piece.global_position = base - right * 1.62 + Vector3(0, size.y * 0.5, 0)
        else:
            piece.global_position = base - forward * 1.62 + Vector3(0, size.y * 0.5, 0)
        piece.rotation.y = player.rotation.y + (PI * 0.5 if wall_count % 3 < 2 else 0.0)
        piece.add_to_group("survival_walls")
    if piece_name in ["Piso", "Telhado", "Porta"]:
        piece.rotation.y = player.rotation.y
    piece.add_to_group("survival_buildings")
    add_child(piece)
    win_label.text = "%s construída." % piece_name
    _refresh_inventory_ui()
    _save_inventory_progress()

func _build_wall() -> void:
    _place_building_piece("Parede", Vector3(3.2, 2.5, 0.22), Color(0.40, 0.25, 0.14), 4)

func _build_roof() -> void:
    _place_building_piece("Telhado", Vector3(3.5, 0.22, 3.2), Color(0.22, 0.16, 0.12), 3)

func _build_floor() -> void:
    _place_building_piece("Piso", Vector3(3.5, 0.22, 3.5), Color(0.48, 0.32, 0.18), 5)

func _build_door() -> void:
    _place_building_piece("Porta", Vector3(1.1, 2.2, 0.16), Color(0.28, 0.16, 0.08), 3)

func _craft_car() -> void:
    _craft_vehicle("Carro", 14, 8)

func _craft_boat() -> void:
    _craft_vehicle("Barco", 10, 2)

func _craft_plane() -> void:
    _craft_vehicle("Avião de madeira", 20, 12)

func _craft_vehicle(vehicle_type: String, wood_cost: int, stone_cost: int) -> void:
    if inventory.call("get_count", "Madeira") < wood_cost or inventory.call("get_count", "Pedra") < stone_cost:
        win_label.text = "%s exige %d madeiras e %d pedras." % [vehicle_type, wood_cost, stone_cost]
        return
    inventory.call("add_item", "Madeira", -wood_cost)
    inventory.call("add_item", "Pedra", -stone_cost)
    inventory.call("add_item", vehicle_type, 1)
    win_label.text = "%s fabricado! Toque em MONTAR para usar." % vehicle_type
    _refresh_inventory_ui()
    _save_inventory_progress()

func _toggle_vehicle() -> void:
    if not is_instance_valid(player):
        return
    if is_instance_valid(active_vehicle):
        active_vehicle.queue_free()
        active_vehicle = null
        player.set("move_speed", original_player_speed)
        player.set("jump_velocity", 5.0)
        player.set("survival_vehicle_mode", "")
        player.set("vehicle_velocity", 0.0)
        active_vehicle_type = ""
        vehicle_durability = 100.0
        win_label.text = "Você saiu do veículo."
        _save_inventory_progress()
        return
    for vehicle_type in ["Carro", "Barco", "Avião de madeira"]:
        if inventory.call("get_count", vehicle_type) > 0:
            active_vehicle_type = vehicle_type
            inventory.call("add_item", vehicle_type, -1)
            break
    if active_vehicle_type.is_empty():
        win_label.text = "Fabrique um carro, barco ou avião primeiro."
        return
    original_player_speed = float(player.get("move_speed"))
    player.set("survival_vehicle_mode", active_vehicle_type)
    player.set("vehicle_velocity", 0.0)
    active_vehicle = _create_vehicle_visual(active_vehicle_type)
    vehicle_durability = 100.0
    vehicle_wear_timer = 0.0
    if is_instance_valid(vehicle_status_label):
        vehicle_status_label.text = "%s • Durabilidade: 100%%" % active_vehicle_type
    player.add_child(active_vehicle)
    if active_vehicle_type == "Carro":
        player.set("move_speed", 12.0)
        player.set("jump_velocity", 3.0)
    elif active_vehicle_type == "Barco":
        player.set("move_speed", 8.0)
        player.set("jump_velocity", 1.0)
        win_label.text = "Barco pronto. Use-o perto da água."
    else:
        player.set("move_speed", 14.0)
        player.set("jump_velocity", 8.0)
        win_label.text = "Avião de madeira: lento, frágil e com voo limitado pelo salto."
    if active_vehicle_type == "Carro":
        win_label.text = "Carro montado! Controles de movimento agora dirigem o veículo."
    _refresh_inventory_ui()
    _save_inventory_progress()

func _update_vehicle_condition(delta: float) -> void:
    if not is_instance_valid(active_vehicle):
        if is_instance_valid(vehicle_status_label):
            vehicle_status_label.text = "Veículo: nenhum"
        return
    var vehicle_speed := 0.0
    if is_instance_valid(player):
        vehicle_speed = Vector2(player.velocity.x, player.velocity.z).length()
    if active_vehicle_type == "Carro":
        for wheel in active_vehicle.get_children():
            if wheel.is_in_group("survival_vehicle_wheels"):
                wheel.rotation.x += delta * vehicle_speed * 1.8
    elif active_vehicle_type == "Barco":
        active_vehicle.position.y = sin(Time.get_ticks_msec() * 0.002) * 0.045
    elif active_vehicle_type == "Avião de madeira":
        for propeller in active_vehicle.get_children():
            if propeller.is_in_group("survival_vehicle_propellers"):
                propeller.rotation.z += delta * 12.0
    if vehicle_speed > 0.5:
        vehicle_wear_timer += delta
        if vehicle_wear_timer >= 45.0:
            vehicle_wear_timer = 0.0
            vehicle_durability = max(0.0, vehicle_durability - 1.0)
    if is_instance_valid(vehicle_status_label):
        vehicle_status_label.text = "%s • Durabilidade: %d%%" % [active_vehicle_type, int(vehicle_durability)]
    if vehicle_durability <= 0.0:
        active_vehicle.queue_free()
        active_vehicle = null
        player.set("move_speed", original_player_speed)
        player.set("jump_velocity", 5.0)
        player.set("survival_vehicle_mode", "")
        player.set("vehicle_velocity", 0.0)
        win_label.text = "O veículo quebrou. Repare antes de usar novamente."
        active_vehicle_type = ""

func _repair_vehicle() -> void:
    if not is_instance_valid(active_vehicle):
        win_label.text = "Monte um veículo antes de reparar."
        return
    if inventory.call("get_count", "Madeira") < 3 or inventory.call("get_count", "Pedra") < 2:
        win_label.text = "Reparo exige 3 madeiras e 2 pedras."
        return
    inventory.call("add_item", "Madeira", -3)
    inventory.call("add_item", "Pedra", -2)
    vehicle_durability = min(100.0, vehicle_durability + 35.0)
    win_label.text = "Veículo reparado: %d%%." % int(vehicle_durability)
    _refresh_inventory_ui()

func _create_vehicle_visual(vehicle_type: String) -> Node3D:
    var root := Node3D.new()
    root.name = "Veiculo_" + vehicle_type.replace(" ", "_")
    if vehicle_type == "Barco":
        var hull := MeshInstance3D.new()
        var hull_mesh := BoxMesh.new()
        hull_mesh.size = Vector3(1.35, 0.48, 2.8)
        hull.mesh = hull_mesh
        hull.material_override = _material(Color(0.36, 0.20, 0.10))
        hull.position.y = 0.18
        root.add_child(hull)
        var bow := MeshInstance3D.new()
        var bow_mesh := PrismMesh.new()
        bow_mesh.size = Vector3(1.35, 0.48, 0.9)
        bow.mesh = bow_mesh
        bow.position = Vector3(0, 0.18, -1.65)
        bow.material_override = _material(Color(0.42, 0.25, 0.12))
        root.add_child(bow)
    elif vehicle_type == "Avião de madeira":
        var body := MeshInstance3D.new()
        var fuselage := BoxMesh.new()
        fuselage.size = Vector3(0.48, 0.48, 2.8)
        body.mesh = fuselage
        body.position.y = 1.0
        body.material_override = _material(Color(0.48, 0.30, 0.16))
        root.add_child(body)
        var wings := MeshInstance3D.new()
        var wing_mesh := BoxMesh.new()
        wing_mesh.size = Vector3(4.0, 0.16, 0.85)
        wings.mesh = wing_mesh
        wings.position = Vector3(0, 1.05, -0.15)
        wings.material_override = _material(Color(0.58, 0.42, 0.24))
        root.add_child(wings)
        var tail := MeshInstance3D.new()
        var tail_mesh := BoxMesh.new()
        tail_mesh.size = Vector3(1.25, 0.12, 0.5)
        tail.mesh = tail_mesh
        tail.position = Vector3(0, 1.45, 1.1)
        tail.material_override = _material(Color(0.58, 0.42, 0.24))
        root.add_child(tail)
        var propeller := MeshInstance3D.new()
        var propeller_mesh := BoxMesh.new()
        propeller_mesh.size = Vector3(0.12, 1.15, 0.12)
        propeller.mesh = propeller_mesh
        propeller.position = Vector3(0, 1.0, -1.48)
        propeller.material_override = _material(Color(0.30, 0.22, 0.14))
        propeller.add_to_group("survival_vehicle_propellers")
        root.add_child(propeller)
    else:
        var body := MeshInstance3D.new()
        var chassis := BoxMesh.new()
        chassis.size = Vector3(1.6, 0.55, 2.8)
        body.mesh = chassis
        body.position.y = 0.62
        body.material_override = _material(Color(0.20, 0.22, 0.24))
        root.add_child(body)
        var cabin := MeshInstance3D.new()
        var cabin_mesh := BoxMesh.new()
        cabin_mesh.size = Vector3(1.25, 0.72, 1.35)
        cabin.mesh = cabin_mesh
        cabin.position = Vector3(0, 1.22, 0.15)
        cabin.material_override = _material(Color(0.28, 0.42, 0.48))
        root.add_child(cabin)
        for x in [-0.88, 0.88]:
            for z in [-0.88, 0.88]:
                var wheel := MeshInstance3D.new()
                var wheel_mesh := CylinderMesh.new()
                wheel_mesh.top_radius = 0.34
                wheel_mesh.bottom_radius = 0.34
                wheel_mesh.height = 0.22
                wheel.mesh = wheel_mesh
                wheel.rotation.z = PI * 0.5
                wheel.position = Vector3(x, 0.35, z)
                wheel.material_override = _material(Color(0.06, 0.06, 0.06))
                wheel.add_to_group("survival_vehicle_wheels")
                root.add_child(wheel)
    return root

func _advance_civilization() -> void:
    var costs := [{"wood": 8, "stone": 5, "fruit": 3}, {"wood": 14, "stone": 10, "fruit": 6}, {"wood": 22, "stone": 18, "fruit": 10}]
    var names := ["Aldeia", "Povoado", "Vila fortificada", "Cidade inicial"]
    if civilization_level >= costs.size():
        win_label.text = "Sua civilização já alcançou o estágio atual máximo."
        return
    var cost: Dictionary = costs[civilization_level]
    if inventory.call("get_count", "Madeira") < int(cost["wood"]) or inventory.call("get_count", "Pedra") < int(cost["stone"]) or inventory.call("get_count", "Frutas") < int(cost["fruit"]):
        win_label.text = "Para evoluir: %d madeira, %d pedra e %d frutas." % [cost["wood"], cost["stone"], cost["fruit"]]
        return
    inventory.call("add_item", "Madeira", -int(cost["wood"]))
    inventory.call("add_item", "Pedra", -int(cost["stone"]))
    inventory.call("add_item", "Frutas", -int(cost["fruit"]))
    civilization_level += 1
    _add_settlement_upgrade(civilization_level)
    civilization_label.text = "Civilização: " + names[civilization_level]
    win_label.text = "Civilização evoluiu para %s! Novas construções surgiram na aldeia." % names[civilization_level]
    _refresh_inventory_ui()

func _add_settlement_upgrade(level: int) -> void:
    if not is_instance_valid(settlement_root):
        return
    var building := Node3D.new()
    building.name = "Edificacao_Civilizacao_%d" % level
    building.position = Vector3(3.0 + float(level) * 4.0, 0.0, -5.0)
    var body := MeshInstance3D.new()
    var body_mesh := BoxMesh.new()
    body_mesh.size = Vector3(4.2, 2.8, 3.8)
    body.mesh = body_mesh
    body.position.y = 1.4
    body.material_override = _material(Color(0.52, 0.40, 0.27) if level == 1 else Color(0.38, 0.39, 0.34))
    building.add_child(body)
    var roof := MeshInstance3D.new()
    var roof_mesh := BoxMesh.new()
    roof_mesh.size = Vector3(4.6, 0.35, 4.2)
    roof.mesh = roof_mesh
    roof.position.y = 2.95
    roof.material_override = _material(Color(0.25, 0.18, 0.13))
    building.add_child(roof)
    settlement_root.add_child(building)
    var villager := Node3D.new()
    villager.name = "Novo_Morador_%d" % level
    villager.position = Vector3(2.0 + float(level) * 1.2, 0.0, 3.5)
    var villager_mesh := MeshInstance3D.new()
    var villager_shape := CapsuleMesh.new()
    villager_shape.radius = 0.32
    villager_shape.height = 1.55
    villager_mesh.mesh = villager_shape
    villager_mesh.position.y = 0.78
    villager_mesh.material_override = _material(Color(0.58, 0.38, 0.24))
    villager.add_child(villager_mesh)
    settlement_root.add_child(villager)

func _spawn_player() -> void:
    player = CharacterBody3D.new()
    player.name = "Player"
    if str(design.get("genre", "")) == "corrida":
        player.set_script(VEHICLE_SCRIPT)
    else:
        player.set_script(PLAYER_SCRIPT)
        player.set("move_speed", float(design.get("player_speed", 7.0)))
    player.position = Vector3(0, _terrain_height(0.0, 12.0) + 2.0, 12)
    add_child(player)
    for animal in get_tree().get_nodes_in_group("wildlife"):
        animal.set("target", player)
    if player.has_signal("health_changed"):
        player.connect("health_changed", Callable(self, "_on_player_health_changed"))

func _build_hud() -> void:
    var layer := CanvasLayer.new()
    layer.process_mode = Node.PROCESS_MODE_ALWAYS
    add_child(layer)
    pause_button = Button.new()
    pause_button.text = "PAUSAR"
    pause_button.set_anchors_preset(Control.PRESET_TOP_RIGHT)
    pause_button.position = Vector2(-116, 18)
    pause_button.custom_minimum_size = Vector2(98, 48)
    pause_button.pressed.connect(_toggle_pause)
    layer.add_child(pause_button)
    var panel := PanelContainer.new()
    panel.position = Vector2(18, 18)
    panel.custom_minimum_size = Vector2(300, 260)
    layer.add_child(panel)
    var scroll := ScrollContainer.new()
    scroll.custom_minimum_size = Vector2(280, 240)
    scroll.vertical_scroll_mode = ScrollContainer.SCROLL_MODE_AUTO
    panel.add_child(scroll)
    var column := VBoxContainer.new()
    column.custom_minimum_size.x = 280
    scroll.add_child(column)
    var title := Label.new()
    title.text = str(design.get("title", "NEXORA GAME"))
    title.add_theme_font_size_override("font_size", 22)
    column.add_child(title)
    graphics_button = Button.new()
    graphics_button.text = "GRÁFICOS: ALTO"
    graphics_button.pressed.connect(_cycle_graphics_quality)
    column.add_child(graphics_button)
    var objective := Label.new()
    objective.text = str(design.get("objective", "Explore o mundo"))
    column.add_child(objective)
    health_label = Label.new()
    health_label.text = "Vida: 100"
    column.add_child(health_label)
    if survival_enabled:
        biome_label = Label.new()
        biome_label.text = "Bioma: Floresta temperada"
        column.add_child(biome_label)
        day_night_label = Label.new()
        day_night_label.text = "DIA • SEM ZUMBIS"
        weather_label = Label.new()
        weather_label.text = "CLIMA: CÉU LIMPO"
        column.add_child(weather_label)
        column.add_child(day_night_label)
    if survival_enabled:
        survival_label = Label.new()
        survival_label.text = "Fome: 100%  |  Sede: 100%"
        column.add_child(survival_label)
        temperature_label = Label.new()
        temperature_label.text = "Temperatura: 37.0 °C • NORMAL"
        column.add_child(temperature_label)
        eat_button = Button.new()
        eat_button.text = "COMER FRUTAS"
        eat_button.pressed.connect(_eat_food)
        column.add_child(eat_button)
        drink_button = Button.new()
        drink_button.text = "BEBER NO RIO"
        drink_button.pressed.connect(_drink_water)
        column.add_child(drink_button)
        fish_button = Button.new()
        fish_button.text = "PESCAR NO RIO"
        fish_button.pressed.connect(_fish)
        column.add_child(fish_button)
        cook_button = Button.new()
        cook_button.text = "ASSAR PEIXE NA FOGUEIRA"
        cook_button.pressed.connect(_cook_fish)
        column.add_child(cook_button)
        seed_button = Button.new()
        seed_button.text = "PREPARAR SEMENTES"
        seed_button.pressed.connect(_make_seeds)
        column.add_child(seed_button)
        plant_button = Button.new()
        plant_button.text = "PLANTAR HORTA"
        plant_button.pressed.connect(_plant_crop)
        column.add_child(plant_button)
        harvest_button = Button.new()
        harvest_button.text = "COLHER PLANTAÇÕES"
        harvest_button.pressed.connect(_harvest_crop)
        column.add_child(harvest_button)
        var refinery_button := Button.new()
        refinery_button.text = "MONTAR REFINARIA"
        refinery_button.pressed.connect(_craft_refinery)
        column.add_child(refinery_button)
        var gasoline_button := Button.new()
        gasoline_button.text = "REFINAR GASOLINA • 2 PETRÓLEOS"
        gasoline_button.pressed.connect(_refine_petroleum.bind("Gasolina"))
        column.add_child(gasoline_button)
        var diesel_button := Button.new()
        diesel_button.text = "REFINAR DIESEL • 2 PETRÓLEOS"
        diesel_button.pressed.connect(_refine_petroleum.bind("Diesel"))
        column.add_child(diesel_button)
        var recipe_hint := Label.new()
        recipe_hint.text = "RECEITAS E CUSTOS\\nMesa de trabalho: 4 madeiras + 2 pedras\\nMachado: 3 madeiras + 2 pedras (mesa)\\nPicareta: 2 madeiras + 3 pedras (mesa)\\nFoice: 2 madeiras + 2 pedras (mesa)\\nEnxada: 3 madeiras + 1 pedra (mesa)\\nConjunto de couro: 4 madeiras + 8 pedras\\nParede: 4 madeiras • Telhado: 3 • Piso: 5 • Porta: 3\\nCarro: 14 madeiras + 8 pedras • Barco: 10 + 2 • Avião: 20 + 12\\nRefinaria: 6 madeiras + 12 pedras + 8 ferros\\nCombustível: 2 petróleos = 3 gasolinas ou 3 diesels"
        recipe_hint.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
        column.add_child(recipe_hint)
        craft_table_button = Button.new()
        craft_table_button.text = "CRIAR MESA DE TRABALHO"
        craft_table_button.pressed.connect(_craft_table)
        column.add_child(craft_table_button)
        axe_button = Button.new()
        axe_button.text = "FABRICAR MACHADO"
        axe_button.pressed.connect(_craft_axe)
        column.add_child(axe_button)
        var fell_button := Button.new()
        fell_button.text = "USAR MACHADO • CORTAR ÁRVORE"
        fell_button.pressed.connect(_fell_nearby_tree)
        column.add_child(fell_button)
        var sickle_button := Button.new()
        sickle_button.text = "USAR FOICE • LIMPAR MATO"
        sickle_button.pressed.connect(_clear_nearby_brush)
        column.add_child(sickle_button)
        var hoe_button := Button.new()
        hoe_button.text = "USAR ENXADA • PREPARAR TERRENO"
        hoe_button.pressed.connect(_prepare_ground)
        column.add_child(hoe_button)
        var craft_sickle_button := Button.new()
        craft_sickle_button.text = "FABRICAR FOICE"
        craft_sickle_button.pressed.connect(_craft_sickle)
        column.add_child(craft_sickle_button)
        var craft_hoe_button := Button.new()
        craft_hoe_button.text = "FABRICAR ENXADA"
        craft_hoe_button.pressed.connect(_craft_hoe)
        column.add_child(craft_hoe_button)
        pickaxe_button = Button.new()
        pickaxe_button.text = "FABRICAR PICARETA"
        pickaxe_button.pressed.connect(_craft_pickaxe)
        column.add_child(pickaxe_button)
        var dig_button := Button.new()
        dig_button.text = "ESCAVAR • ABRIR CAVERNA"
        dig_button.custom_minimum_size.y = 44
        dig_button.pressed.connect(_dig_ground)
        column.add_child(dig_button)
        var mine_button := Button.new()
        mine_button.text = "MINERAR VEIO • USAR PICARETA"
        mine_button.custom_minimum_size.y = 44
        mine_button.pressed.connect(_mine_targeted_ore)
        column.add_child(mine_button)
        wall_button = Button.new()
        wall_button.text = "CONSTRUIR PAREDE"
        wall_button.pressed.connect(_build_wall)
        column.add_child(wall_button)
        roof_button = Button.new()
        roof_button.text = "CONSTRUIR TELHADO"
        roof_button.pressed.connect(_build_roof)
        column.add_child(roof_button)
        floor_button = Button.new()
        floor_button.text = "CONSTRUIR PISO"
        floor_button.pressed.connect(_build_floor)
        column.add_child(floor_button)
        door_button = Button.new()
        door_button.text = "CONSTRUIR PORTA"
        door_button.pressed.connect(_build_door)
        column.add_child(door_button)
        car_button = Button.new()
        car_button.text = "FABRICAR CARRO"
        car_button.pressed.connect(_craft_car)
        column.add_child(car_button)
        boat_button = Button.new()
        boat_button.text = "FABRICAR BARCO"
        boat_button.pressed.connect(_craft_boat)
        column.add_child(boat_button)
        plane_button = Button.new()
        plane_button.text = "FABRICAR AVIÃO DE MADEIRA"
        plane_button.pressed.connect(_craft_plane)
        column.add_child(plane_button)
        vehicle_button = Button.new()
        vehicle_button.text = "MONTAR / SAIR DO VEÍCULO"
        vehicle_button.pressed.connect(_toggle_vehicle)
        column.add_child(vehicle_button)
        repair_vehicle_button = Button.new()
        repair_vehicle_button.text = "REPARAR VEÍCULO"
        repair_vehicle_button.pressed.connect(_repair_vehicle)
        column.add_child(repair_vehicle_button)
        vehicle_status_label = Label.new()
        vehicle_status_label.text = "Veículo: nenhum"
        column.add_child(vehicle_status_label)
        civilization_label = Label.new()
        civilization_label.text = "Civilização: Acampamento"
        column.add_child(civilization_label)
        civilization_button = Button.new()
        civilization_button.text = "EVOLUIR CIVILIZAÇÃO"
        civilization_button.pressed.connect(_advance_civilization)
        column.add_child(civilization_button)
    score_label = Label.new()
    score_label.text = goal_label + ": 0/" + str(int(design.get("goal_count", 5)))
    column.add_child(score_label)
    var hint := Label.new()
    hint.text = "Toque nos alvos para disparar" if goal_interaction == "tap" else "Toque e arraste: lado esquerdo move, direito olha"
    column.add_child(hint)
    win_label = Label.new()
    win_label.text = ""
    win_label.add_theme_font_size_override("font_size", 24)
    column.add_child(win_label)

func _unhandled_input(event: InputEvent) -> void:
    var pressed := false
    var point := Vector2.ZERO
    if event is InputEventScreenTouch and event.pressed:
        pressed = true
        point = event.position
    elif event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
        pressed = true
        point = event.position
    if not pressed or goal_interaction != "tap":
        return
    var active_camera := get_viewport().get_camera_3d()
    if active_camera == null:
        return
    var origin := active_camera.project_ray_origin(point)
    var query := PhysicsRayQueryParameters3D.create(origin, origin + active_camera.project_ray_normal(point) * 100.0)
    query.collide_with_areas = true
    var hit := get_world_3d().direct_space_state.intersect_ray(query)
    var collider = hit.get("collider")
    if collider is Area3D and str(collider.name).begins_with("Goal_"):
        _collect_goal(collider)

func _on_pickup_body_entered(body: Node3D, pickup: Area3D) -> void:
    if body.name == "Player":
        _collect_goal(pickup)

func _collect_goal(pickup: Area3D) -> void:
    if not is_instance_valid(pickup):
        return
    collected += 1
    pickup.queue_free()
    inventory.call("add_item", goal_label, 1)
    _refresh_inventory_ui()
    quest_manager.call("advance")
    var total := int(design.get("goal_count", 5))
    score_label.text = goal_label + ": %d/%d" % [collected, total]
    SAVE_SCRIPT.save_session(str(design.get("title", "NEXORA")), inventory.call("to_dict"), collected, str(design.get("world_id", "main")))
'''

PLAYER_SCRIPT = r'''extends CharacterBody3D

signal health_changed(value: int)
@export var move_speed := 7.0
@export var jump_velocity := 5.0
var gravity := 18.0
var look_sensitivity := 0.006
var camera_pivot: Node3D
var camera: Camera3D
var touch_move := Vector2.ZERO
var touch_origin := Vector2.ZERO
var touch_active := false
var move_touch_index := -1
var look_touch_index := -1
var joystick_base: ColorRect
var joystick_knob: ColorRect
var look_delta := Vector2.ZERO
var left_arm: Node3D
var right_arm: Node3D
var left_leg: Node3D
var right_leg: Node3D
var walk_phase := 0.0
var limb_speeds := {"left_arm": 0.0, "right_arm": 0.0, "left_leg": 0.0, "right_leg": 0.0}
var outfit_material: StandardMaterial3D
var pants_material: StandardMaterial3D
var hair_material: StandardMaterial3D
var hair_root: Node3D
var hair_angular_velocity := Vector2.ZERO
var jump_button: Button
var camera_button: Button
var crouch_button: Button
var collision_shape: CollisionShape3D
var crouched := false
var first_person := true
var survival_vehicle_mode := ""
var vehicle_velocity := 0.0
var health := 100
@export var coyote_time_duration := 0.14
var coyote_time_remaining := 0.0
var footstep_dust_timer := 0.0
var footstep_previous_position := Vector3.ZERO
var footstep_surface := "terra"

var grounded := false

func _add_capsule(parent: Node3D, radius: float, height: float, color: Color, local_position: Vector3) -> MeshInstance3D:
    var part := MeshInstance3D.new()
    var part_mesh := CapsuleMesh.new()
    part_mesh.radius = radius
    part_mesh.height = height
    part.mesh = part_mesh
    var part_material := StandardMaterial3D.new()
    part_material.albedo_color = color
    part_material.roughness = 0.72
    part.material_override = part_material
    part.position = local_position
    parent.add_child(part)
    return part

func _build_character() -> void:
    # Corpo humano estilizado com volumes anatômicos, roupa texturizada e detalhes faciais.
    var skin := StandardMaterial3D.new()
    skin.albedo_color = Color(0.72, 0.55, 0.42)
    skin.albedo_texture = load("res://assets/skin.svg")
    skin.roughness = 0.88
    skin.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS

    outfit_material = StandardMaterial3D.new()
    outfit_material.albedo_color = Color(0.18, 0.27, 0.22)
    outfit_material.albedo_texture = load("res://assets/fabric.svg")
    outfit_material.roughness = 0.96
    outfit_material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS

    pants_material = StandardMaterial3D.new()
    pants_material.albedo_color = Color(0.13, 0.16, 0.18)
    pants_material.albedo_texture = load("res://assets/denim.svg")
    pants_material.roughness = 0.98
    pants_material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS

    hair_material = StandardMaterial3D.new()
    hair_material.albedo_color = Color(0.10, 0.065, 0.04)
    hair_material.roughness = 0.94
    hair_root = Node3D.new()
    hair_root.name = "HairSecondaryMotion"
    hair_root.position = Vector3(0, 1.72, 0)
    add_child(hair_root)

    var torso := _add_capsule(self, 0.36, 0.92, Color.WHITE, Vector3(0, 1.02, 0))
    torso.material_override = outfit_material
    torso.scale = Vector3(1.12, 1.0, 0.78)

    # Pescoço e cabeça com queixo, orelhas e traços do rosto.
    var neck := MeshInstance3D.new()
    var neck_mesh := CylinderMesh.new()
    neck_mesh.top_radius = 0.105
    neck_mesh.bottom_radius = 0.13
    neck_mesh.height = 0.22
    neck.mesh = neck_mesh
    neck.position = Vector3(0, 1.52, 0)
    neck.material_override = skin
    add_child(neck)

    var head := MeshInstance3D.new()
    var head_mesh := SphereMesh.new()
    head_mesh.radius = 0.255
    head_mesh.height = 0.57
    head.mesh = head_mesh
    head.position = Vector3(0, 1.77, 0)
    head.material_override = skin
    head.scale = Vector3(0.92, 1.08, 0.92)
    add_child(head)

    for side in [-1.0, 1.0]:
        var ear := MeshInstance3D.new()
        var ear_mesh := SphereMesh.new()
        ear_mesh.radius = 0.075
        ear_mesh.height = 0.13
        ear.mesh = ear_mesh
        ear.position = Vector3(side * 0.245, 1.77, -0.005)
        ear.material_override = skin
        add_child(ear)

        var eye_white := MeshInstance3D.new()
        var eye_mesh := SphereMesh.new()
        eye_mesh.radius = 0.045
        eye_mesh.height = 0.052
        eye_white.mesh = eye_mesh
        eye_white.position = Vector3(side * 0.092, 1.80, -0.222)
        eye_white.material_override = _face_material(Color(0.93, 0.91, 0.84), 0.42)
        add_child(eye_white)

        var pupil := MeshInstance3D.new()
        var pupil_mesh := SphereMesh.new()
        pupil_mesh.radius = 0.022
        pupil_mesh.height = 0.028
        pupil.mesh = pupil_mesh
        pupil.position = Vector3(side * 0.092, 1.80, -0.261)
        pupil.material_override = _face_material(Color(0.045, 0.032, 0.022), 0.24)
        add_child(pupil)

        var brow := MeshInstance3D.new()
        var brow_mesh := BoxMesh.new()
        brow_mesh.size = Vector3(0.105, 0.025, 0.035)
        brow.mesh = brow_mesh
        brow.position = Vector3(side * 0.092, 1.865, -0.235)
        brow.rotation.z = -side * 0.08
        brow.material_override = hair_material
        add_child(brow)

    var nose := MeshInstance3D.new()
    var nose_mesh := SphereMesh.new()
    nose_mesh.radius = 0.052
    nose_mesh.height = 0.09
    nose.mesh = nose_mesh
    nose.position = Vector3(0, 1.745, -0.267)
    nose.scale = Vector3(0.78, 1.0, 0.82)
    nose.material_override = skin
    add_child(nose)

    var mouth := MeshInstance3D.new()
    var mouth_mesh := BoxMesh.new()
    mouth_mesh.size = Vector3(0.085, 0.014, 0.018)
    mouth.mesh = mouth_mesh
    mouth.position = Vector3(0, 1.675, -0.245)
    mouth.material_override = _face_material(Color(0.30, 0.12, 0.10), 0.8)
    add_child(mouth)

    var hair := MeshInstance3D.new()
    var hair_mesh := SphereMesh.new()
    hair_mesh.radius = 0.275
    hair_mesh.height = 0.30
    hair.mesh = hair_mesh
    hair.material_override = hair_material
    hair.position = Vector3(0, 0.22, -0.005)
    hair.scale = Vector3(1.0, 0.72, 1.0)
    hair_root.add_child(hair)
    for lock_x in [-0.16, -0.08, 0.0, 0.08, 0.16]:
        var lock := MeshInstance3D.new()
        var lock_mesh := CapsuleMesh.new()
        lock_mesh.radius = 0.055
        lock_mesh.height = 0.22
        lock.mesh = lock_mesh
        lock.material_override = hair_material
        lock.position = Vector3(lock_x, 0.105, -0.205)
        lock.rotation.x = -0.38
        hair_root.add_child(lock)

    # Braços articulados, mangas, mãos e dedos simplificados.
    left_arm = Node3D.new()
    left_arm.position = Vector3(-0.405, 1.38, 0)
    add_child(left_arm)
    var left_sleeve := _add_capsule(left_arm, 0.145, 0.66, Color.WHITE, Vector3(0, -0.28, 0))
    left_sleeve.material_override = outfit_material
    var left_hand := _add_capsule(left_arm, 0.09, 0.22, Color.WHITE, Vector3(0, -0.66, -0.015))
    left_hand.material_override = skin

    right_arm = Node3D.new()
    right_arm.position = Vector3(0.405, 1.38, 0)
    add_child(right_arm)
    var right_sleeve := _add_capsule(right_arm, 0.145, 0.66, Color.WHITE, Vector3(0, -0.28, 0))
    right_sleeve.material_override = outfit_material
    var right_hand := _add_capsule(right_arm, 0.09, 0.22, Color.WHITE, Vector3(0, -0.66, -0.015))
    right_hand.material_override = skin

    # Pernas com calça, joelhos e botas separadas para melhorar a silhueta ao andar.
    left_leg = Node3D.new()
    left_leg.position = Vector3(-0.19, 0.68, 0)
    add_child(left_leg)
    var left_pant := _add_capsule(left_leg, 0.17, 0.78, Color.WHITE, Vector3(0, -0.31, 0))
    left_pant.material_override = pants_material
    var left_boot := _add_capsule(left_leg, 0.145, 0.28, Color.WHITE, Vector3(0, -0.69, -0.075))
    left_boot.material_override = _face_material(Color(0.12, 0.085, 0.055), 0.9)
    left_boot.scale = Vector3(1.0, 0.72, 1.45)

    right_leg = Node3D.new()
    right_leg.position = Vector3(0.19, 0.68, 0)
    add_child(right_leg)
    var right_pant := _add_capsule(right_leg, 0.17, 0.78, Color.WHITE, Vector3(0, -0.31, 0))
    right_pant.material_override = pants_material
    var right_boot := _add_capsule(right_leg, 0.145, 0.28, Color.WHITE, Vector3(0, -0.69, -0.075))
    right_boot.material_override = _face_material(Color(0.12, 0.085, 0.055), 0.9)
    right_boot.scale = Vector3(1.0, 0.72, 1.45)

    # Cinto, fivela e mochila de exploração.
    var belt := MeshInstance3D.new()
    var belt_mesh := CylinderMesh.new()
    belt_mesh.top_radius = 0.285
    belt_mesh.bottom_radius = 0.285
    belt_mesh.height = 0.105
    belt.mesh = belt_mesh
    belt.position.y = 0.73
    belt.material_override = _face_material(Color(0.16, 0.11, 0.07), 0.95)
    add_child(belt)

    var buckle := MeshInstance3D.new()
    var buckle_mesh := BoxMesh.new()
    buckle_mesh.size = Vector3(0.11, 0.075, 0.035)
    buckle.mesh = buckle_mesh
    buckle.position = Vector3(0, 0.73, -0.29)
    buckle.material_override = _face_material(Color(0.62, 0.52, 0.30), 0.55)
    add_child(buckle)

    var backpack := MeshInstance3D.new()
    var backpack_mesh := BoxMesh.new()
    backpack_mesh.size = Vector3(0.46, 0.62, 0.22)
    backpack.mesh = backpack_mesh
    backpack.position = Vector3(0, 1.08, 0.31)
    backpack.material_override = _face_material(Color(0.20, 0.25, 0.16), 0.98)
    add_child(backpack)

func _face_material(color: Color, roughness: float = 0.85) -> StandardMaterial3D:
    var material := StandardMaterial3D.new()
    material.albedo_color = color
    material.roughness = roughness
    return material

func set_outfit(top_color: Color, leg_color: Color, hair_color: Color) -> void:
    if is_instance_valid(outfit_material):
        outfit_material.albedo_color = top_color
    if is_instance_valid(pants_material):
        pants_material.albedo_color = leg_color
    if is_instance_valid(hair_material):
        hair_material.albedo_color = hair_color

func _ready() -> void:
    collision_shape = CollisionShape3D.new()
    var shape := CapsuleShape3D.new()
    shape.radius = 0.48
    shape.height = 1.9
    collision_shape.shape = shape
    collision_shape.position.y = 0.95
    add_child(collision_shape)
    # Margem pequena ajuda a evitar prender nas quinas sem criar flutuação visível.
    safe_margin = 0.04

    _build_character()

    camera_pivot = Node3D.new()
    camera_pivot.position.y = 1.62
    add_child(camera_pivot)
    camera = Camera3D.new()
    camera.position = Vector3(0, 0, 0.06)
    camera_pivot.add_child(camera)
    camera.current = true
    _hide_local_body_for_first_person()
    _build_first_person_arms()
    _build_touch_controls()

func _build_touch_controls() -> void:
    var layer := CanvasLayer.new()
    add_child(layer)
    # Joystick virtual fixo: área e haste acompanham o dedo sem cobrir os botões.
    joystick_base = ColorRect.new()
    joystick_base.name = "JoystickBase"
    joystick_base.color = Color(0.10, 0.13, 0.16, 0.38)
    joystick_base.size = Vector2(184, 184)
    joystick_base.set_anchors_preset(Control.PRESET_BOTTOM_LEFT)
    joystick_base.position = Vector2(28, -224)
    joystick_base.mouse_filter = Control.MOUSE_FILTER_IGNORE
    layer.add_child(joystick_base)
    joystick_knob = ColorRect.new()
    joystick_knob.name = "JoystickKnob"
    joystick_knob.color = Color(0.78, 0.84, 0.88, 0.72)
    joystick_knob.size = Vector2(76, 76)
    joystick_knob.position = Vector2(54, 54)
    joystick_knob.mouse_filter = Control.MOUSE_FILTER_IGNORE
    joystick_base.add_child(joystick_knob)
    jump_button = Button.new()
    jump_button.text = "PULAR"
    jump_button.custom_minimum_size = Vector2(156, 88)
    jump_button.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
    jump_button.position = Vector2(-174, -124)
    jump_button.add_theme_font_size_override("font_size", 22)
    layer.add_child(jump_button)
    jump_button.pressed.connect(_jump)
    crouch_button = Button.new()
    crouch_button.text = "AGACHAR"
    crouch_button.custom_minimum_size = Vector2(148, 66)
    crouch_button.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
    crouch_button.position = Vector2(-166, -204)
    layer.add_child(crouch_button)
    crouch_button.pressed.connect(_toggle_crouch)

func _hide_local_body_for_first_person() -> void:
    for child in get_children():
        if child is MeshInstance3D or child == left_arm or child == right_arm or child == left_leg or child == right_leg or child == hair_root:
            child.visible = false

func _build_first_person_arms() -> void:
    var skin := _face_material(Color(0.72, 0.55, 0.42), 0.88)
    var sleeve := _face_material(Color(0.18, 0.27, 0.22), 0.96)
    for side in [-1.0, 1.0]:
        var forearm := MeshInstance3D.new()
        var forearm_mesh := CapsuleMesh.new()
        forearm_mesh.radius = 0.105
        forearm_mesh.height = 0.56
        forearm.mesh = forearm_mesh
        forearm.material_override = sleeve
        forearm.position = Vector3(side * 0.34, -0.39, -0.48)
        forearm.rotation.z = -side * 0.20
        camera.add_child(forearm)
        var hand := MeshInstance3D.new()
        var hand_mesh := SphereMesh.new()
        hand_mesh.radius = 0.105
        hand_mesh.height = 0.18
        hand.mesh = hand_mesh
        hand.material_override = skin
        hand.position = Vector3(side * 0.35, -0.65, -0.57)
        camera.add_child(hand)

func _toggle_crouch() -> void:
    crouched = not crouched
    crouch_button.text = "LEVANTAR" if crouched else "AGACHAR"
    var shape := collision_shape.shape as CapsuleShape3D
    shape.height = 1.15 if crouched else 1.9
    collision_shape.position.y = 0.58 if crouched else 0.95
    camera_pivot.position.y = 0.92 if crouched else 1.45
func _jump() -> void:
    if survival_vehicle_mode == "Avião de madeira":
        velocity.y = maxf(velocity.y, 4.2)
    elif grounded or coyote_time_remaining > 0.0:
        velocity.y = jump_velocity
        grounded = false
        coyote_time_remaining = 0.0

func take_damage(amount: int = 10) -> void:
    var reduced_damage := amount
    var controller := get_parent()
    if is_instance_valid(controller) and controller.has_method("get_armor_defense"):
        reduced_damage = maxi(1, amount - int(controller.call("get_armor_defense")))
    health = max(0, health - reduced_damage)
    health_changed.emit(health)

func _unhandled_input(event: InputEvent) -> void:
    var viewport_size := get_viewport().get_visible_rect().size
    var split := viewport_size.x * 0.48
    if event is InputEventScreenTouch:
        if event.pressed:
            if event.position.x <= viewport_size.x * 0.48 and event.position.y >= viewport_size.y - 290.0 and move_touch_index == -1:
                move_touch_index = event.index
                touch_origin = Vector2(120.0, viewport_size.y - 132.0)
                touch_active = true
                touch_move = ((event.position - touch_origin) / 76.0).limit_length(1.0)
                _update_joystick_visual()
                get_viewport().set_input_as_handled()
            elif event.position.x >= viewport_size.x * 0.52 and look_touch_index == -1:
                look_touch_index = event.index
                get_viewport().set_input_as_handled()
        else:
            if event.index == move_touch_index:
                move_touch_index = -1
                touch_active = false
                touch_move = Vector2.ZERO
                _update_joystick_visual()
                get_viewport().set_input_as_handled()
            if event.index == look_touch_index:
                look_touch_index = -1
                get_viewport().set_input_as_handled()
    elif event is InputEventScreenDrag:
        if event.index == look_touch_index:
            look_delta += event.relative
            get_viewport().set_input_as_handled()
        elif event.index == move_touch_index and touch_active:
            touch_move = ((event.position - touch_origin) / 76.0).limit_length(1.0)
            _update_joystick_visual()
            get_viewport().set_input_as_handled()
    elif event is InputEventMouseMotion and Input.is_mouse_button_pressed(MOUSE_BUTTON_RIGHT):
        look_delta += event.relative
    elif event is InputEventKey and event.pressed and not event.echo:
        if event.keycode == KEY_ESCAPE:
            var game_root := get_tree().current_scene
            if is_instance_valid(game_root) and game_root.has_method("_toggle_pause"):
                game_root.call("_toggle_pause")
            get_viewport().set_input_as_handled()


func _update_joystick_visual() -> void:
    if not is_instance_valid(joystick_knob):
        return
    joystick_knob.position = Vector2(54, 54) + touch_move * 48.0

func _physics_process(delta: float) -> void:
    var input := Input.get_vector("ui_left", "ui_right", "ui_up", "ui_down")
    if touch_move.length() > 0.05:
        input = touch_move
    look_delta = look_delta.limit_length(80.0)
    camera_pivot.rotation.y -= look_delta.x * look_sensitivity
    camera_pivot.rotation.x = clamp(camera_pivot.rotation.x - look_delta.y * look_sensitivity, -0.75, 0.5)
    look_delta = Vector2.ZERO
    if not survival_vehicle_mode.is_empty():
        _physics_process_survival_vehicle(input, delta)
    else:
        var direction := (camera_pivot.global_basis * Vector3(input.x, 0, input.y)).normalized()
        direction.y = 0
        var active_speed := move_speed * (0.52 if crouched else 1.0)
        if direction.length() > 0.01:
            velocity.x = direction.x * active_speed
            velocity.z = direction.z * active_speed
            rotation.y = lerp_angle(rotation.y, atan2(-direction.x, -direction.z), delta * 9.0)
        else:
            velocity.x = move_toward(velocity.x, 0, move_speed * 5 * delta)
            velocity.z = move_toward(velocity.z, 0, move_speed * 5 * delta)
        if not grounded:
            velocity.y -= gravity * delta
        elif Input.is_action_just_pressed("ui_accept"):
            _jump()
        _move_with_swept_collision(delta)
    var horizontal_speed := Vector2(velocity.x, velocity.z).length()
    if horizontal_speed > 0.25:
        walk_phase += delta * min(horizontal_speed * 1.1, 12.0)
    var targets := {
        "left_leg": sin(walk_phase) * 0.62 if horizontal_speed > 0.25 and survival_vehicle_mode.is_empty() else 0.0,
        "right_leg": -sin(walk_phase) * 0.62 if horizontal_speed > 0.25 and survival_vehicle_mode.is_empty() else 0.0,
        "left_arm": -sin(walk_phase) * 0.48 if horizontal_speed > 0.25 and survival_vehicle_mode.is_empty() else 0.0,
        "right_arm": sin(walk_phase) * 0.48 if horizontal_speed > 0.25 and survival_vehicle_mode.is_empty() else 0.0
    }
    for limb_name in targets:
        var limb: Node3D = get(limb_name)
        var angular_error: float = float(targets[limb_name]) - limb.rotation.x
        limb_speeds[limb_name] = float(limb_speeds[limb_name]) + angular_error * 30.0 * delta
        limb_speeds[limb_name] *= exp(-7.5 * delta)
        limb.rotation.x += float(limb_speeds[limb_name]) * delta
    if is_instance_valid(hair_root):
        var local_velocity := global_basis.inverse() * velocity
        var hair_target := Vector2(clamp(-local_velocity.z * 0.012, -0.22, 0.22), clamp(-local_velocity.x * 0.018, -0.18, 0.18))
        if not is_on_floor():
            hair_target.x += 0.10
        var hair_error := hair_target - Vector2(hair_root.rotation.x, hair_root.rotation.z)
        hair_angular_velocity += hair_error * 24.0 * delta
        hair_angular_velocity *= exp(-6.5 * delta)
        hair_root.rotation.x += hair_angular_velocity.x * delta
        hair_root.rotation.z += hair_angular_velocity.y * delta
    _update_footstep_dust(delta)
    if move_touch_index == -1:
        touch_move = touch_move.move_toward(Vector2.ZERO, delta * 1.8)


func _detect_ground_surface() -> String:
    var space := get_world_3d().direct_space_state
    var query := PhysicsRayQueryParameters3D.create(
        global_position + Vector3.UP * 0.28,
        global_position + Vector3.DOWN * 1.15
    )
    query.exclude = [self]
    query.collide_with_areas = true
    var hit := space.intersect_ray(query)
    if hit.is_empty():
        return "terra"
    var collider = hit.get("collider")
    if collider is Node:
        var node := collider as Node
        if node.is_in_group("dry_leaves") or node.is_in_group("folha_seca"):
            return "folha_seca"
        if node.is_in_group("sand") or node.is_in_group("areia"):
            return "areia"
        var surface_name := str(node.get_meta("surface_type", ""))
        if surface_name in ["terra", "areia", "folha_seca"]:
            return surface_name
        var node_name := node.name.to_lower()
        if "leaf" in node_name or "folha" in node_name:
            return "folha_seca"
        if "sand" in node_name or "areia" in node_name:
            return "areia"
    return "terra"

func _update_footstep_dust(delta: float) -> void:
    var current_position := global_position
    if footstep_previous_position == Vector3.ZERO:
        footstep_previous_position = current_position
        return
    var movement_speed := Vector2(
        current_position.x - footstep_previous_position.x,
        current_position.z - footstep_previous_position.z
    ).length() / maxf(delta, 0.0001)
    footstep_previous_position = current_position
    footstep_dust_timer = maxf(0.0, footstep_dust_timer - delta)
    if movement_speed < 0.65 or footstep_dust_timer > 0.0:
        return
    var surface := _detect_ground_surface()
    if surface == "areia":
        footstep_surface = surface
    elif surface == "folha_seca":
        footstep_surface = surface
    else:
        footstep_surface = "terra"
    var speed_factor := clampf(movement_speed / 7.0, 0.15, 1.8)
    var burst_amount := int(round(lerpf(3.0, 18.0, clampf(speed_factor / 1.8, 0.0, 1.0))))
    var puff := GPUParticles3D.new()
    puff.name = "FootstepDust_" + footstep_surface
    puff.amount = burst_amount
    puff.lifetime = 0.72 if footstep_surface == "folha_seca" else 1.05
    puff.one_shot = true
    puff.explosiveness = 0.92
    puff.emitting = true
    puff.position = Vector3(0.0, 0.12, 0.0)
    var process := ParticleProcessMaterial.new()
    process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_SPHERE
    process.emission_sphere_radius = 0.12
    process.direction = Vector3(0.0, 1.0, 0.0)
    process.spread = 38.0 if footstep_surface == "areia" else 24.0
    process.gravity = Vector3(0.0, 0.18 if footstep_surface == "areia" else 0.32, 0.0)
    process.initial_velocity_min = 0.22 * speed_factor
    process.initial_velocity_max = 0.75 * speed_factor
    process.scale_min = 0.45
    process.scale_max = 1.35 * speed_factor
    puff.process_material = process
    var particle_mesh := SphereMesh.new()
    particle_mesh.radius = 0.035 if footstep_surface == "areia" else 0.026
    particle_mesh.height = particle_mesh.radius * 2.0
    var dust_tint := Color(0.70, 0.56, 0.38, 0.34) if footstep_surface == "areia" else Color(0.43, 0.34, 0.23, 0.30)
    if footstep_surface == "folha_seca":
        dust_tint = Color(0.48, 0.30, 0.12, 0.52)
    var particle_shader := Shader.new()
    particle_shader.code = """
shader_type spatial;
render_mode blend_mix, depth_draw_never, cull_disabled, unshaded;
uniform sampler2D depth_texture : hint_depth_texture, repeat_disable, filter_nearest;
uniform vec4 dust_color : source_color = vec4(0.43, 0.34, 0.23, 0.30);
uniform float soft_distance = 0.48;
uniform float edge_softness = 0.18;

void fragment() {
    float raw_depth = textureLod(depth_texture, SCREEN_UV, 0.0).r;
    vec4 scene_view = INV_PROJECTION_MATRIX * vec4(SCREEN_UV * 2.0 - 1.0, raw_depth, 1.0);
    scene_view.xyz /= max(scene_view.w, 0.00001);
    float scene_linear_depth = -scene_view.z;
    float particle_linear_depth = -VERTEX.z;
    float depth_gap = max(scene_linear_depth - particle_linear_depth, 0.0);
    float depth_fade = smoothstep(0.0, soft_distance, depth_gap);
    float soft_edge = smoothstep(0.0, edge_softness, depth_gap);
    ALBEDO = dust_color.rgb;
    ALPHA = dust_color.a * depth_fade * soft_edge;
}
"""
    var particle_material := ShaderMaterial.new()
    particle_material.shader = particle_shader
    particle_material.set_shader_parameter("dust_color", dust_tint)
    particle_material.set_shader_parameter("soft_distance", 0.48)
    particle_material.set_shader_parameter("edge_softness", 0.18)
    particle_mesh.material = particle_material
    puff.draw_pass_1 = particle_mesh
    get_tree().current_scene.add_child(puff)
    puff.global_position = global_position + Vector3(0.0, 0.12, 0.0)
    puff.finished.connect(puff.queue_free)
    footstep_dust_timer = lerpf(0.32, 0.10, clampf(speed_factor / 1.8, 0.0, 1.0))

func _physics_process_survival_vehicle(input: Vector2, delta: float) -> void:
    var forward_input := -input.y
    var steering_input := input.x
    var acceleration := 8.0
    var top_speed := move_speed
    var turn_rate := 1.35
    if survival_vehicle_mode == "Barco":
        acceleration = 3.8
        top_speed = 8.0
        turn_rate = 0.9
    elif survival_vehicle_mode == "Avião de madeira":
        acceleration = 4.2
        top_speed = 14.0
        turn_rate = 0.72
    vehicle_velocity = move_toward(vehicle_velocity, forward_input * top_speed, acceleration * delta)
    if abs(vehicle_velocity) > 0.15:
        rotation.y -= steering_input * turn_rate * delta * sign(vehicle_velocity) * clamp(abs(vehicle_velocity) / 4.0, 0.25, 1.0)
    var forward := -global_basis.z
    velocity.x = forward.x * vehicle_velocity
    velocity.z = forward.z * vehicle_velocity
    if survival_vehicle_mode == "Avião de madeira":
        var lift: float = clamp(abs(vehicle_velocity) / top_speed, 0.0, 1.0) * 3.2
        velocity.y += (lift - gravity * 0.48) * delta
        velocity.y = clamp(velocity.y, -5.5, 4.5)
    elif not grounded:
        velocity.y -= gravity * delta
    else:
        velocity.y = -0.08
    _move_with_swept_collision(delta)

func _move_with_swept_collision(delta: float) -> void:
    # Um pequeno impulso para baixo mantém o contato com o chão ao caminhar em plano.
    if grounded and velocity.y <= 0.0:
        velocity.y = -0.08
    # move_and_collide varre a cápsula pelo deslocamento inteiro, evitando atravessar
    # paredes mesmo quando a velocidade aumenta entre dois frames de física.
    var remaining_motion := velocity * delta
    var floor_contact := false
    for _iteration in range(4):
        if remaining_motion.length_squared() < 0.000001:
            break
        var collision := move_and_collide(remaining_motion)
        if collision == null:
            break
        var normal := collision.get_normal()
        if normal.dot(Vector3.UP) >= cos(floor_max_angle):
            floor_contact = true
            if velocity.y < 0.0:
                velocity.y = 0.0
        # Desliza pela superfície atingida, preservando o movimento tangencial.
        remaining_motion = collision.get_remainder().slide(normal)
        velocity = velocity.slide(normal)
    grounded = floor_contact
    if grounded:
        coyote_time_remaining = coyote_time_duration
    else:
        coyote_time_remaining = maxf(0.0, coyote_time_remaining - delta)

'''


VEHICLE_SCRIPT = r'''extends CharacterBody3D

@export var acceleration := 22.0
@export var max_speed := 24.0
@export var reverse_speed := 8.0
@export var steering_speed := 1.7
var gravity := 20.0
var throttle := 0.0
var steering := 0.0
var gas_pressed := false
var brake_pressed := false
var left_pressed := false
var right_pressed := false
var current_speed := 0.0
var wheels: Array[MeshInstance3D] = []

func _ready() -> void:
    var collider := CollisionShape3D.new()
    var shape := BoxShape3D.new()
    shape.size = Vector3(1.9, 1.0, 3.8)
    collider.shape = shape
    collider.position.y = 0.65
    add_child(collider)

    var chassis := MeshInstance3D.new()
    var chassis_mesh := BoxMesh.new()
    chassis_mesh.size = Vector3(1.9, 0.65, 3.8)
    chassis.mesh = chassis_mesh
    chassis.position.y = 0.7
    var paint := StandardMaterial3D.new()
    paint.albedo_color = Color(0.78, 0.12, 0.09)
    paint.metallic = 0.55
    paint.roughness = 0.3
    chassis.material_override = paint
    add_child(chassis)

    var cabin := MeshInstance3D.new()
    var cabin_mesh := BoxMesh.new()
    cabin_mesh.size = Vector3(1.35, 0.72, 1.65)
    cabin.mesh = cabin_mesh
    cabin.position = Vector3(0, 1.25, -0.25)
    cabin.material_override = paint
    add_child(cabin)

    for x in [-0.98, 0.98]:
        for z in [-1.25, 1.25]:
            var wheel := MeshInstance3D.new()
            var wheel_mesh := CylinderMesh.new()
            wheel_mesh.top_radius = 0.42
            wheel_mesh.bottom_radius = 0.42
            wheel_mesh.height = 0.28
            wheel.mesh = wheel_mesh
            wheel.rotation.z = PI / 2.0
            wheel.position = Vector3(x, 0.43, z)
            var rubber := StandardMaterial3D.new()
            rubber.albedo_color = Color(0.035, 0.035, 0.04)
            wheel.material_override = rubber
            add_child(wheel)
            wheels.append(wheel)

    var camera := Camera3D.new()
    camera.position = Vector3(0, 4.5, 8.5)
    add_child(camera)
    camera.look_at(Vector3(0, 0.8, 0), Vector3.UP)
    camera.current = true
    _build_vehicle_controls()

func _build_vehicle_controls() -> void:
    var layer := CanvasLayer.new()
    add_child(layer)
    var controls := HBoxContainer.new()
    controls.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
    controls.position = Vector2(-300, -105)
    controls.add_theme_constant_override("separation", 10)
    layer.add_child(controls)
    _add_hold_button(controls, "◀", "steer_left")
    _add_hold_button(controls, "▶", "steer_right")
    _add_hold_button(controls, "FREIO", "brake")
    _add_hold_button(controls, "ACELERAR", "gas")

func _add_hold_button(parent: Control, caption: String, action: String) -> void:
    var button := Button.new()
    button.text = caption
    button.custom_minimum_size = Vector2(72, 66)
    button.add_theme_font_size_override("font_size", 15)
    parent.add_child(button)
    button.button_down.connect(func(): _set_control(action, true))
    button.button_up.connect(func(): _set_control(action, false))

func _set_control(action: String, active: bool) -> void:
    match action:
        "gas": gas_pressed = active
        "brake": brake_pressed = active
        "steer_left": left_pressed = active
        "steer_right": right_pressed = active

func _physics_process(delta: float) -> void:
    var keyboard_throttle := Input.get_axis("ui_down", "ui_up")
    var keyboard_steer := Input.get_axis("ui_left", "ui_right")
    throttle = keyboard_throttle if abs(keyboard_throttle) > 0.05 else (float(gas_pressed) - float(brake_pressed))
    steering = keyboard_steer if abs(keyboard_steer) > 0.05 else (float(right_pressed) - float(left_pressed))

    var limit := max_speed if throttle >= 0.0 else reverse_speed
    current_speed = move_toward(current_speed, throttle * limit, acceleration * delta)
    var steer_factor: float = clampf(abs(current_speed) / 5.0, 0.0, 1.0)
    rotation.y -= steering * steering_speed * steer_factor * delta * sign(current_speed if abs(current_speed) > 0.1 else 1.0)
    var forward := -global_basis.z
    velocity.x = forward.x * current_speed
    velocity.z = forward.z * current_speed
    if not is_on_floor():
        velocity.y -= gravity * delta
    else:
        velocity.y = -0.5
    move_and_slide()
    for wheel in wheels:
        wheel.rotate_x(current_speed * delta / 0.42)
'''

ANIMAL_SCRIPT = r'''extends Node3D

var target: Node3D
var roam_target := Vector3.ZERO
var speed := 1.8
var think_timer := 0.0
var flee_timer := 0.0
var activity_timer := 0.0
var is_grazing := false
var is_resting := false
var rng := RandomNumberGenerator.new()
var skeleton: Skeleton3D
var leg_bone_indices: Array[int] = []
var gait_time := 0.0
var animal_eyes: Array[MeshInstance3D] = []
var animal_pupils: Array[MeshInstance3D] = []
var eye_blink_timer := 0.0
var blink_remaining := 0.0
var footstep_dust_timer := 0.0
var footstep_previous_position := Vector3.ZERO
var footstep_surface := "terra"

var blink_cooldown := 0.0

func _ready() -> void:
    rng.randomize()
    speed = rng.randf_range(1.1, 2.0)
    skeleton = get_node_or_null("Skeleton3D") as Skeleton3D
    if skeleton:
        for bone_name in ["leg_front_left", "leg_front_right", "leg_rear_left", "leg_rear_right"]:
            leg_bone_indices.append(skeleton.find_bone(bone_name))
    for eye_node in find_children("AnimalEye", "MeshInstance3D", true, false):
        if eye_node is MeshInstance3D:
            animal_eyes.append(eye_node as MeshInstance3D)
            var pupil_node := eye_node.get_node_or_null("Pupil") as MeshInstance3D
            if is_instance_valid(pupil_node):
                animal_pupils.append(pupil_node)
    eye_blink_timer = rng.randf_range(2.0, 5.5)
    blink_cooldown = 0.0
    _choose_roam_target()

func _update_eye_behavior(delta: float) -> void:
    # Luz do sol controla a pupila: ela abre no escuro e contrai sob luz forte.
    var light_level := 1.0
    var sun := get_tree().get_first_node_in_group("world_sun") as DirectionalLight3D
    if is_instance_valid(sun):
        light_level = clampf(sun.light_energy, 0.0, 1.2)
    var dilation := lerpf(1.75, 0.72, clampf(light_level / 1.0, 0.0, 1.0))
    for pupil in animal_pupils:
        if is_instance_valid(pupil):
            var target_scale := Vector3(dilation, dilation, 1.0)
            pupil.scale = pupil.scale.lerp(target_scale, minf(1.0, delta * 4.0))

    eye_blink_timer -= delta
    if blink_remaining > 0.0:
        blink_remaining = maxf(0.0, blink_remaining - delta)
        for eye_node in animal_eyes:
            if is_instance_valid(eye_node):
                eye_node.scale.y = 0.08 if blink_remaining > 0.035 else 1.0
    elif eye_blink_timer <= 0.0:
        blink_remaining = 0.14
        eye_blink_timer = rng.randf_range(2.0, 6.0)
        for eye_node in animal_eyes:
            if is_instance_valid(eye_node):
                eye_node.scale.y = 0.08

func _animate_body(delta: float, moving: bool) -> void:
    gait_time += delta * (9.0 if moving else 2.0)
    if not is_instance_valid(skeleton):
        return
    for i in range(leg_bone_indices.size()):
        var bone_index := leg_bone_indices[i]
        if bone_index < 0:
            continue
        var phase := float(i % 2) * PI
        var target_angle := sin(gait_time + phase) * (0.48 if moving else 0.035)
        var current_pose := skeleton.get_bone_pose_rotation(bone_index)
        var target_pose := Quaternion(Vector3(0.0, 0.0, 1.0), target_angle)
        skeleton.set_bone_pose_rotation(bone_index, current_pose.slerp(target_pose, minf(1.0, delta * 8.0)))

    _update_footstep_dust(delta)
func _process(delta: float) -> void:
    _update_eye_behavior(delta)
    if not is_instance_valid(target):
        return
    think_timer -= delta
    var away := global_position - target.global_position
    if away.length() < 9.0:
        flee_timer = 3.0
        is_grazing = false
        is_resting = false
        var escape := away.normalized()
        if escape.length_squared() > 0.01:
            global_position += escape * delta * 4.2
            look_at(global_position + escape, Vector3.UP)
        _animate_body(delta, true)
        return

    if flee_timer > 0.0:
        flee_timer -= delta
        var escape_direction := roam_target - global_position
        if escape_direction.length_squared() > 0.04:
            global_position += escape_direction.normalized() * delta * 2.6
            look_at(global_position + escape_direction.normalized(), Vector3.UP)
        _animate_body(delta, true)
        return

    # Pausas curtas de pastagem e descanso tornam a fauna menos mecânica.
    if is_grazing or is_resting:
        activity_timer -= delta
        if activity_timer <= 0.0:
            is_grazing = false
            is_resting = false
            _choose_roam_target()
        _animate_body(delta, false)
        return

    if think_timer <= 0.0:
        var activity := rng.randf()
        if activity < 0.28:
            is_grazing = true
            activity_timer = rng.randf_range(2.0, 5.0)
            return
        if activity < 0.40:
            is_resting = true
            activity_timer = rng.randf_range(1.5, 4.0)
            return
        _choose_roam_target()

    var direction := roam_target - global_position
    if direction.length() > 0.2:
        global_position += direction.normalized() * delta * speed
        look_at(global_position + direction.normalized(), Vector3.UP)
    elif think_timer <= 0.0:
        _choose_roam_target()
    _animate_body(delta, direction.length() > 0.2)


func _detect_ground_surface() -> String:
    var space := get_world_3d().direct_space_state
    var query := PhysicsRayQueryParameters3D.create(
        global_position + Vector3.UP * 0.28,
        global_position + Vector3.DOWN * 1.15
    )
    query.exclude = [self]
    query.collide_with_areas = true
    var hit := space.intersect_ray(query)
    if hit.is_empty():
        return "terra"
    var collider = hit.get("collider")
    if collider is Node:
        var node := collider as Node
        if node.is_in_group("dry_leaves") or node.is_in_group("folha_seca"):
            return "folha_seca"
        if node.is_in_group("sand") or node.is_in_group("areia"):
            return "areia"
        var surface_name := str(node.get_meta("surface_type", ""))
        if surface_name in ["terra", "areia", "folha_seca"]:
            return surface_name
        var node_name := node.name.to_lower()
        if "leaf" in node_name or "folha" in node_name:
            return "folha_seca"
        if "sand" in node_name or "areia" in node_name:
            return "areia"
    return "terra"

func _update_footstep_dust(delta: float) -> void:
    var current_position := global_position
    if footstep_previous_position == Vector3.ZERO:
        footstep_previous_position = current_position
        return
    var movement_speed := Vector2(
        current_position.x - footstep_previous_position.x,
        current_position.z - footstep_previous_position.z
    ).length() / maxf(delta, 0.0001)
    footstep_previous_position = current_position
    footstep_dust_timer = maxf(0.0, footstep_dust_timer - delta)
    if movement_speed < 0.65 or footstep_dust_timer > 0.0:
        return
    var surface := _detect_ground_surface()
    if surface == "areia":
        footstep_surface = surface
    elif surface == "folha_seca":
        footstep_surface = surface
    else:
        footstep_surface = "terra"
    var speed_factor := clampf(movement_speed / 7.0, 0.15, 1.8)
    var burst_amount := int(round(lerpf(3.0, 18.0, clampf(speed_factor / 1.8, 0.0, 1.0))))
    var puff := GPUParticles3D.new()
    puff.name = "FootstepDust_" + footstep_surface
    puff.amount = burst_amount
    puff.lifetime = 0.72 if footstep_surface == "folha_seca" else 1.05
    puff.one_shot = true
    puff.explosiveness = 0.92
    puff.emitting = true
    puff.position = Vector3(0.0, 0.12, 0.0)
    var process := ParticleProcessMaterial.new()
    process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_SPHERE
    process.emission_sphere_radius = 0.12
    process.direction = Vector3(0.0, 1.0, 0.0)
    process.spread = 38.0 if footstep_surface == "areia" else 24.0
    process.gravity = Vector3(0.0, 0.18 if footstep_surface == "areia" else 0.32, 0.0)
    process.initial_velocity_min = 0.22 * speed_factor
    process.initial_velocity_max = 0.75 * speed_factor
    process.scale_min = 0.45
    process.scale_max = 1.35 * speed_factor
    puff.process_material = process
    var particle_mesh := SphereMesh.new()
    particle_mesh.radius = 0.035 if footstep_surface == "areia" else 0.026
    particle_mesh.height = particle_mesh.radius * 2.0
    var dust_tint := Color(0.70, 0.56, 0.38, 0.34) if footstep_surface == "areia" else Color(0.43, 0.34, 0.23, 0.30)
    if footstep_surface == "folha_seca":
        dust_tint = Color(0.48, 0.30, 0.12, 0.52)
    var particle_shader := Shader.new()
    particle_shader.code = """
shader_type spatial;
render_mode blend_mix, depth_draw_never, cull_disabled, unshaded;
uniform sampler2D depth_texture : hint_depth_texture, repeat_disable, filter_nearest;
uniform vec4 dust_color : source_color = vec4(0.43, 0.34, 0.23, 0.30);
uniform float soft_distance = 0.48;
uniform float edge_softness = 0.18;

void fragment() {
    float raw_depth = textureLod(depth_texture, SCREEN_UV, 0.0).r;
    vec4 scene_view = INV_PROJECTION_MATRIX * vec4(SCREEN_UV * 2.0 - 1.0, raw_depth, 1.0);
    scene_view.xyz /= max(scene_view.w, 0.00001);
    float scene_linear_depth = -scene_view.z;
    float particle_linear_depth = -VERTEX.z;
    float depth_gap = max(scene_linear_depth - particle_linear_depth, 0.0);
    float depth_fade = smoothstep(0.0, soft_distance, depth_gap);
    float soft_edge = smoothstep(0.0, edge_softness, depth_gap);
    ALBEDO = dust_color.rgb;
    ALPHA = dust_color.a * depth_fade * soft_edge;
}
"""
    var particle_material := ShaderMaterial.new()
    particle_material.shader = particle_shader
    particle_material.set_shader_parameter("dust_color", dust_tint)
    particle_material.set_shader_parameter("soft_distance", 0.48)
    particle_material.set_shader_parameter("edge_softness", 0.18)
    particle_mesh.material = particle_material
    puff.draw_pass_1 = particle_mesh
    get_tree().current_scene.add_child(puff)
    puff.global_position = global_position + Vector3(0.0, 0.12, 0.0)
    puff.finished.connect(puff.queue_free)
    footstep_dust_timer = lerpf(0.32, 0.10, clampf(speed_factor / 1.8, 0.0, 1.0))

func _choose_roam_target() -> void:
    think_timer = rng.randf_range(2.0, 5.0)
    roam_target = global_position + Vector3(rng.randf_range(-8.0, 8.0), 0.0, rng.randf_range(-8.0, 8.0))
'''
INVENTORY_SCRIPT = r'''extends Node

var items: Dictionary = {}
var equipment: Dictionary = {"Capacete": "", "Peitoral": "", "Calças": "", "Botas": ""}

func add_item(item_name: String, amount := 1) -> void:
    items[item_name] = maxi(0, int(items.get(item_name, 0)) + amount)
    if int(items[item_name]) <= 0:
        items.erase(item_name)

func get_count(item_name: String) -> int:
    return int(items.get(item_name, 0))

func equip_item(item_name: String) -> bool:
    var slot := ""
    if item_name == "Capacete de couro":
        slot = "Capacete"
    elif item_name == "Peitoral de couro":
        slot = "Peitoral"
    elif item_name == "Calças de couro":
        slot = "Calças"
    elif item_name == "Botas de couro":
        slot = "Botas"
    if slot.is_empty() or get_count(item_name) <= 0:
        return false
    var previous: String = str(equipment.get(slot, ""))
    if not previous.is_empty():
        add_item(previous, 1)
    add_item(item_name, -1)
    equipment[slot] = item_name
    return true

func get_armor_defense() -> int:
    var defense := 0
    for item in equipment.values():
        if not str(item).is_empty():
            defense += 2
    return defense

func to_dict() -> Dictionary:
    return {"items": items.duplicate(true), "equipment": equipment.duplicate(true)}

func load_items(data: Dictionary) -> void:
    if data.has("items"):
        items = data.get("items", {}).duplicate(true)
        equipment = data.get("equipment", equipment).duplicate(true)
    else:
        items = data.duplicate(true)
'''

QUEST_SCRIPT = r'''extends Node

signal progress_changed(current: int, total: int)
signal quest_completed

var current := 0
var total := 5
var finished := false

func configure(goal_total: int) -> void:
    total = max(1, goal_total)

func advance() -> void:
    if finished:
        return
    current = min(current + 1, total)
    progress_changed.emit(current, total)
    if current >= total:
        finished = true
        quest_completed.emit()
'''

SAVE_SCRIPT = r'''extends RefCounted

static func _save_path(world_id: String) -> String:
    var safe_id := world_id.replace("/", "_").replace("\\", "_")
    return "user://nexora_world_%s_save.json" % safe_id

static func save_session(game_title: String, inventory: Dictionary, progress: int, world_id: String = "main") -> bool:
    var payload := {
        "world_id": world_id,
        "game_title": game_title,
        "inventory": inventory,
        "last_progress": progress
    }
    var file := FileAccess.open(_save_path(world_id), FileAccess.WRITE)
    if file == null:
        return false
    file.store_string(JSON.stringify(payload))
    return true

static func load_session(world_id: String = "main") -> Dictionary:
    var path := _save_path(world_id)
    # Migra automaticamente o progresso antigo do mundo principal.
    if world_id == "main" and not FileAccess.file_exists(path) and FileAccess.file_exists("user://nexora_save.json"):
        var legacy := FileAccess.open("user://nexora_save.json", FileAccess.READ)
        if legacy:
            var old_data = JSON.parse_string(legacy.get_as_text())
            if old_data is Dictionary:
                old_data["world_id"] = "main"
                var migrated := FileAccess.open(path, FileAccess.WRITE)
                if migrated:
                    migrated.store_string(JSON.stringify(old_data))
                return old_data
    if not FileAccess.file_exists(path):
        return {}
    var file := FileAccess.open(path, FileAccess.READ)
    if file == null:
        return {}
    var parsed = JSON.parse_string(file.get_as_text())
    return parsed if parsed is Dictionary else {}
'''

ENEMY_SCRIPT = r'''extends CharacterBody3D

var target: Node3D
@export var move_speed := 2.8
var gravity := 18.0
var attack_distance := 1.5
var attack_cooldown := 0.0
var is_zombie := false
var night_active := false
var walk_phase := 0.0
var arms: Array[Node3D] = []

func _make_part(mesh: Mesh, color: Color, at: Vector3) -> MeshInstance3D:
    var part := MeshInstance3D.new()
    part.mesh = mesh
    var material := StandardMaterial3D.new()
    material.albedo_color = color
    material.roughness = 0.95
    material.albedo_texture = load("res://assets/zombie_skin.svg") if is_zombie else load("res://assets/skin.svg")
    material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
    part.material_override = material
    part.position = at
    add_child(part)
    return part

func _ready() -> void:
    var collider := CollisionShape3D.new()
    var shape := CapsuleShape3D.new()
    shape.radius = 0.48
    shape.height = 1.7
    collider.shape = shape
    collider.position.y = 0.85
    add_child(collider)

    var skin := Color(0.30, 0.43, 0.27) if is_zombie else Color(0.48, 0.16, 0.13)
    var torso := CapsuleMesh.new()
    torso.radius = 0.39
    torso.height = 1.05
    _make_part(torso, Color(0.20, 0.24, 0.18) if is_zombie else skin, Vector3(0, 1.0, 0))
    var head := SphereMesh.new()
    head.radius = 0.29
    head.height = 0.58
    _make_part(head, skin, Vector3(0, 1.78, 0))
    for side in [-1.0, 1.0]:
        var arm_pivot := Node3D.new()
        arm_pivot.position = Vector3(side * 0.43, 1.35, 0)
        add_child(arm_pivot)
        var arm := CapsuleMesh.new()
        arm.radius = 0.13
        arm.height = 0.78
        var arm_part := MeshInstance3D.new()
        arm_part.mesh = arm
        var arm_mat := StandardMaterial3D.new()
        arm_mat.albedo_color = skin
        arm_mat.albedo_texture = load("res://assets/zombie_skin.svg") if is_zombie else load("res://assets/skin.svg")
        arm_mat.roughness = 0.94
        arm_part.material_override = arm_mat
        arm_part.position = Vector3(0, -0.34, -0.16 if is_zombie else 0.0)
        arm_pivot.add_child(arm_part)
        arms.append(arm_pivot)
    if is_zombie:
        var eye := SphereMesh.new()
        eye.radius = 0.055
        eye.height = 0.11
        _make_part(eye, Color(0.82, 0.12, 0.08), Vector3(-0.105, 1.82, -0.245))
        _make_part(eye, Color(0.82, 0.12, 0.08), Vector3(0.105, 1.82, -0.245))

func set_night_active(active: bool) -> void:
    night_active = active
    visible = active
    set_physics_process(active)
    if not active:
        velocity = Vector3.ZERO

func _physics_process(delta: float) -> void:
    if is_zombie and not night_active:
        return
    if not is_instance_valid(target):
        return
    attack_cooldown = max(0.0, attack_cooldown - delta)
    var offset := target.global_position - global_position
    offset.y = 0
    if offset.length() > attack_distance and offset.length() < 42.0:
        var direction := offset.normalized()
        var speed := move_speed * (0.82 if is_zombie else 1.0)
        velocity.x = direction.x * speed
        velocity.z = direction.z * speed
        rotation.y = atan2(-direction.x, -direction.z)
    else:
        velocity.x = move_toward(velocity.x, 0.0, move_speed * delta * 4.0)
        velocity.z = move_toward(velocity.z, 0.0, move_speed * delta * 4.0)
        if offset.length() <= attack_distance and attack_cooldown <= 0.0 and target.has_method("take_damage"):
            target.call("take_damage", 10)
            attack_cooldown = 1.4
    if not is_on_floor():
        velocity.y -= gravity * delta
    move_and_slide()
    if is_zombie:
        walk_phase += delta * (5.0 if Vector2(velocity.x, velocity.z).length() > 0.2 else 1.0)
        for index in range(arms.size()):
            arms[index].rotation.x = -0.65 + sin(walk_phase + float(index) * PI) * 0.12
'''

def make_browser_preview(data, design):
    payload = json.dumps({
        "title": data.title, "objective": design.get("objective", "Explore o cenário"),
        "environment": design.get("environment", "nature"),
        "goal": design.get("goal_label", "Objetivos"),
        "count": int(design.get("goal_count", 5)),
        "obstacles": int(design.get("obstacles", 12))
    }, ensure_ascii=False).replace("</", "<\\/")
    html = r"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"><meta name="theme-color" content="#080808"><title>Prévia NEXORA</title><style>*{box-sizing:border-box}body{margin:0;background:#080808;color:white;font:15px Arial;overflow:hidden}#hud{position:fixed;z-index:2;top:12px;left:12px;right:12px;display:flex;justify-content:space-between;gap:8px;pointer-events:none}#hud div,#hint{background:#111d;border:1px solid #555;border-radius:10px;padding:10px}#hud div{max-width:70%}#hint{position:fixed;bottom:12px;left:12px;right:12px;text-align:center;z-index:2}canvas{display:block;touch-action:none}</style></head><body><div id="hud"><div><b id="title"></b><br><small id="objective"></small></div><div id="score"></div></div><div id="hint">Arraste para olhar · WASD/setas para andar · Colete os objetivos</div><script src="https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js"></script><script>
const G=__DATA__;document.title=G.title+" - Prévia";document.getElementById('title').textContent=G.title;document.getElementById('objective').textContent=G.objective;let score=0;const scoreEl=document.getElementById('score');function scoreText(){scoreEl.textContent=G.goal+": "+score+"/"+G.count}scoreText();
const scene=new THREE.Scene();scene.background=new THREE.Color(0x9bc5e5);scene.fog=new THREE.Fog(0x9bc5e5,35,110);const camera=new THREE.PerspectiveCamera(65,innerWidth/innerHeight,.1,180);const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(devicePixelRatio,1.6));renderer.setSize(innerWidth,innerHeight);renderer.shadowMap.enabled=true;document.body.appendChild(renderer.domElement);scene.add(new THREE.HemisphereLight(0xffffff,0x526044,2));const sun=new THREE.DirectionalLight(0xffffff,2);sun.position.set(-15,25,12);sun.castShadow=true;scene.add(sun);
const gc=G.environment==='city'?0x626b72:G.environment==='desert'?0xc5a36c:0x47764b;const ground=new THREE.Mesh(new THREE.PlaneGeometry(120,120),new THREE.MeshStandardMaterial({color:gc}));ground.rotation.x=-Math.PI/2;ground.receiveShadow=true;scene.add(ground);
const player=new THREE.Group();const body=new THREE.Mesh(new THREE.CapsuleGeometry(.48,.95,5,10),new THREE.MeshStandardMaterial({color:0xe5e7eb}));body.position.y=1;body.castShadow=true;player.add(body);scene.add(player);
for(let i=0;i<G.obstacles;i++){const h=1.5+Math.random()*4,w=1.4+Math.random()*2.5;const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,w),new THREE.MeshStandardMaterial({color:G.environment==='city'?0x737d88:G.environment==='desert'?0x9a7445:0x315d39}));m.position.set((Math.random()-.5)*72,h/2,(Math.random()-.5)*72);m.castShadow=true;scene.add(m)}
const items=[];for(let i=0;i<G.count;i++){const p=new THREE.Mesh(new THREE.IcosahedronGeometry(.7,1),new THREE.MeshStandardMaterial({color:0x66d9ff,emissive:0x123344}));p.position.set((Math.random()-.5)*55,1.3,(Math.random()-.5)*55);scene.add(p);items.push(p)}
let yaw=0,pitch=-.18,drag=null;const keys={};addEventListener('keydown',e=>keys[e.key.toLowerCase()]=true);addEventListener('keyup',e=>keys[e.key.toLowerCase()]=false);renderer.domElement.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY};renderer.domElement.setPointerCapture(e.pointerId)});renderer.domElement.addEventListener('pointermove',e=>{if(!drag)return;yaw-=(e.clientX-drag.x)*.006;pitch=Math.max(-.7,Math.min(.35,pitch-(e.clientY-drag.y)*.004));drag.x=e.clientX;drag.y=e.clientY});renderer.domElement.addEventListener('pointerup',()=>drag=null);
let last=performance.now();function frame(now){requestAnimationFrame(frame);const dt=Math.min((now-last)/1000,.04);last=now;const f=(keys.w||keys.arrowup?1:0)-(keys.s||keys.arrowdown?1:0),s=(keys.d||keys.arrowright?1:0)-(keys.a||keys.arrowleft?1:0);player.position.x+=(Math.sin(yaw)*f+Math.cos(yaw)*s)*8*dt;player.position.z+=(-Math.cos(yaw)*f+Math.sin(yaw)*s)*8*dt;player.position.x=Math.max(-55,Math.min(55,player.position.x));player.position.z=Math.max(-55,Math.min(55,player.position.z));player.rotation.y=yaw;camera.position.set(player.position.x+Math.sin(yaw)*7,4.1+pitch*3,player.position.z+Math.cos(yaw)*7);camera.lookAt(player.position.x,1.1,player.position.z);for(let i=items.length-1;i>=0;i--){const p=items[i];p.rotation.y+=dt*1.8;p.position.y=1.3+Math.sin(now*.002+i)*.18;if(p.position.distanceTo(player.position)<1.6){scene.remove(p);items.splice(i,1);score++;scoreText();if(score===G.count)document.getElementById('hint').textContent="OBJETIVO CONCLUÍDO!"}}renderer.render(scene,camera)}requestAnimationFrame(frame);addEventListener('resize',()=>{camera.aspect=innerWidth/innerHeight;camera.updateProjectionMatrix();renderer.setSize(innerWidth,innerHeight)});
</script></body></html>""".replace("__DATA__", payload)
    return html


TEXTURE_FILES = {
    "assets/grass.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#334b2d"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".72" numOctaves="3" seed="12"/><feColorMatrix values=".35 0 0 0 .12 .35 0 0 0 .18 .35 0 0 0 .08 0 0 0 .42 0"/></filter><rect width="256" height="256" filter="url(#n)" opacity=".72"/><g stroke="#71844a" stroke-width="2" opacity=".65"><path d="M18 34l-4-13m4 13l7-10M62 84l-2-15m2 15l8-12M112 32l-5-14m5 14l8-10M181 76l-2-16m2 16l8-12M224 34l-5-12m5 12l8-9M35 188l-3-15m3 15l8-11M92 218l-2-14m2 14l7-10M151 170l-4-16m4 16l8-12M218 211l-3-15m3 15l8-10"/></g></svg>""",
    "assets/dirt.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#554332"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".055" numOctaves="4" seed="8"/><feColorMatrix values=".42 0 0 0 .12 .3 0 0 0 .08 .2 0 0 0 .04 0 0 0 .65 0"/></filter><rect width="256" height="256" filter="url(#n)"/><g fill="#8a704d" opacity=".6"><circle cx="24" cy="46" r="3"/><circle cx="91" cy="122" r="2"/><circle cx="183" cy="51" r="4"/><circle cx="211" cy="197" r="3"/><circle cx="63" cy="221" r="2"/></g></svg>""",
    "assets/rock.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#555a54"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".09" numOctaves="4" seed="21"/><feColorMatrix values=".42 0 0 0 .16 .42 0 0 0 .17 .42 0 0 0 .16 0 0 0 .7 0"/></filter><rect width="256" height="256" filter="url(#n)"/><g stroke="#858b82" opacity=".55" fill="none"><path d="M-10 70L85 24l40 38 90-28M20 170l64-42 52 30 90-54M80 270l40-78 60-22"/></g></svg>""",
    "assets/bark.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#49301e"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".035 .28" numOctaves="3" seed="17"/><feColorMatrix values=".5 0 0 0 .14 .3 0 0 0 .08 .18 0 0 0 .03 0 0 0 .7 0"/></filter><rect width="256" height="256" filter="url(#n)"/><g stroke="#9a6a3e" stroke-width="3" opacity=".6"><path d="M28 0l-9 256M82 0l-5 256M146 0l-8 256M207 0l-4 256"/></g></svg>""",
    "assets/leaves.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#29452b"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".11" numOctaves="3" seed="5"/><feColorMatrix values=".3 0 0 0 .1 .4 0 0 0 .18 .25 0 0 0 .08 0 0 0 .6 0"/></filter><rect width="256" height="256" filter="url(#n)"/><g fill="#66834a" opacity=".75"><ellipse cx="35" cy="40" rx="18" ry="8" transform="rotate(-32 35 40)"/><ellipse cx="113" cy="87" rx="22" ry="9" transform="rotate(25 113 87)"/><ellipse cx="208" cy="43" rx="19" ry="8" transform="rotate(-20 208 43)"/><ellipse cx="62" cy="190" rx="22" ry="9" transform="rotate(34 62 190)"/><ellipse cx="185" cy="207" rx="24" ry="9" transform="rotate(-28 185 207)"/></g></svg>""",
    "assets/skin.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#a97858"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".075" numOctaves="3" seed="23"/></filter><rect width="256" height="256" filter="url(#n)" opacity=".30"/></svg>""",
    "assets/zombie_skin.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#526348"/><filter id="n"><feTurbulence type="fractalNoise" baseFrequency=".09" numOctaves="4" seed="31"/></filter><rect width="256" height="256" filter="url(#n)" opacity=".55"/></svg>""",
    "assets/fabric.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#53624a"/><filter id="f"><feTurbulence type="fractalNoise" baseFrequency=".16 .62" numOctaves="3" seed="42"/><feColorMatrix values=".5 0 0 0 .12 .5 0 0 0 .15 .5 0 0 0 .10 0 0 0 .36 0"/></filter><rect width="256" height="256" filter="url(#f)" opacity=".8"/><path d="M0 32H256M0 96H256M0 160H256M0 224H256" stroke="#d0d0b0" stroke-opacity=".10" stroke-width="2"/></svg>""",
    "assets/denim.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#293b48"/><filter id="d"><feTurbulence type="fractalNoise" baseFrequency=".22 .8" numOctaves="3" seed="19"/><feColorMatrix values=".42 0 0 0 .08 .42 0 0 0 .12 .42 0 0 0 .16 0 0 0 .42 0"/></filter><rect width="256" height="256" filter="url(#d)" opacity=".75"/><path d="M0 0L256 256M-40 0L216 256M40 0L296 256" stroke="#a6b5bc" stroke-opacity=".12" stroke-width="2"/></svg>""",
    "assets/fish_scales.svg": """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#477d83"/><g fill="none" stroke="#b8d4c8" stroke-width="2" opacity=".7"><path d="M0 30q16 -16 32 0t32 0t32 0t32 0t32 0t32 0t32 0t32 0M0 78q16 -16 32 0t32 0t32 0t32 0t32 0t32 0t32 0t32 0M0 126q16 -16 32 0t32 0t32 0t32 0t32 0t32 0t32 0t32 0M0 174q16 -16 32 0t32 0t32 0t32 0t32 0t32 0t32 0t32 0M0 222q16 -16 32 0t32 0t32 0t32 0t32 0t32 0t32 0t32 0"/></g></svg>"""
}



# Texturas fotográficas geradas para a mata amazônica do NEXORA SURVIVAL.
TEXTURE_BINARY_FILES = {
    "assets/bark_pbr.jpg": base64.b64decode("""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"""),
    "assets/foliage_pbr.jpg": base64.b64decode("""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"""),
}

def create_game(data: GameRequest):
    GAMES_DIR.mkdir(parents=True, exist_ok=True)
    slug = safe_slug(data.title)
    project = GAMES_DIR / slug
    project.mkdir(parents=True, exist_ok=True)
    design = make_design(data)
    design["title"] = data.title
    design["request"] = data.description
    (project / "scripts").mkdir(exist_ok=True)
    (project / "assets").mkdir(exist_ok=True)
    files = {
        "project.godot": PROJECT_GODOT.replace("NEXORA Game", data.title.replace('"', "")),
        "Main.tscn": MAIN_SCENE,
        "scripts/main.gd": MAIN_SCRIPT,
        "scripts/player.gd": PLAYER_SCRIPT,
        "scripts/vehicle.gd": VEHICLE_SCRIPT,
        "scripts/enemy.gd": ENEMY_SCRIPT,
        "scripts/animal.gd": ANIMAL_SCRIPT,
        "scripts/inventory.gd": INVENTORY_SCRIPT,
        "scripts/quest_manager.gd": QUEST_SCRIPT,
        "scripts/save_manager.gd": SAVE_SCRIPT,
        "game_design.json": json.dumps(design, ensure_ascii=False, indent=2),
        "export_presets.cfg": "[preset.0]\nname=\"Android\"\nplatform=\"Android\"\nrunnable=true\nadvanced_options=false\ndedicated_server=false\ncustom_features=\"\"\nexport_filter=\"all_resources\"\ninclude_filter=\"\"\nexclude_filter=\"\"\nexport_path=\"build/nexora.apk\"\n\n[preset.0.options]\ncustom_template/debug=\"\"\ncustom_template/release=\"\"\ngradle_build/use_gradle_build=false\npackage/unique_name=\"com.nexora.game\"\npackage/name=\"NEXORA Game\"\npackage/signed=true\nscreen/immersive_mode=true\npermissions/internet=true\n",
        "README.md": f"""# {data.title}

Projeto 3D criado pela NEXORA CORE com Godot 4.

- Mundo 3D com iluminação, céu, sombras e cenário procedural.
- Personagem 3D articulado com cabelo, caminhada procedural e movimento amortecido dos braços e pernas, além de colisão, gravidade e câmera em terceira pessoa.
- Vestiário no lobby com quatro conjuntos de roupas selecionáveis.
- Botão de salto na tela, além do joystick e controle de câmera por toque.
- Botão de pausar e retomar a partida.
- Inventário funcional, gerenciador de missão e salvamento local da sessão.
- Inimigos perseguidores com ataque e sistema de vida em aventura, RPG, terror e sobrevivência.
- Multiplayer online e por Wi-Fi local para até 8 jogadores, com salas privadas por código, sincronização de jogadores e construções, salvamento do mundo compartilhado e retomada pelo anfitrião.
- Nos jogos de corrida, veículo dirigível com aceleração, marcha à ré, direção, colisão e controles touch.
- Objetivos distribuídos pelo mapa para incentivar exploração.
- No gênero sobrevivência: rio, lago e caverna rochosa explorável; animais selvagens caminham pelo mapa e fogem quando o jogador se aproxima; coleta de recursos, inventário visual, fome, sede, alimentação, água e pesca com 50 espécies de peixes que podem ser preparadas na fogueira.
- Cenário procedural com vegetação, construções ou formações rochosas conforme o bioma.
- Cenário baseado no pedido: {data.description}

## Abrir
Use Godot 4.3 ou superior e importe esta pasta pelo arquivo project.godot.

## APK Android
Este ZIP contém o projeto-fonte Godot. O APK Android é gerado separadamente pelo fluxo de compilação Android da NEXORA e publicado junto dos artefatos da versão.
""",
    }
    files.update(TEXTURE_FILES)
    for name, content in files.items():
        (project / name).write_text(content, encoding="utf-8")
    for name, content in TEXTURE_BINARY_FILES.items():
        (project / name).write_bytes(content)
    (project / "preview.html").write_text(make_browser_preview(data, design), encoding="utf-8")
    archive = GAMES_DIR / f"{slug}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in project.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(project))
    return {"success": True, "game": slug, "engine": "Godot 4", "genre": data.genre,
            "design": design, "files": list(files) + list(TEXTURE_BINARY_FILES) + ["preview.html"], "preview_url": f"/games/preview/{slug}", "download_url": f"/games/download/{slug}",
            "limitations": ["Modelos 3D profissionais, texturas PBR de alta resolução e animações esqueléticas avançadas ainda precisam ser desenvolvidos", "IA atual dos animais é simples: caminhada e fuga; ainda faltam comportamentos complexos de grupo, alimentação e ciclo dia/noite", "Multiplayer com salvamento e retomada implementados; ainda precisa de teste real em dois celulares para medir latência e estabilidade", "Veículos de sobrevivência estão em primeira versão visual; ainda faltam física própria, combustível, dano por colisão e persistência de garagem"],
            "quality_note": "Perfil mobile otimizado; FPS real depende do aparelho e deve ser medido em teste."}


@router.post("/games/create")
def generate_game(data: GameRequest, request: Request):
    user = current_user(request)
    try:
        result = create_game(data)
        with connect() as db:
            db.execute("INSERT INTO projects(user_id, name, project_type, download_url, created_at) VALUES (?, ?, ?, ?, ?)", (user["id"], result["game"], "game", result["download_url"], datetime.now(timezone.utc).isoformat()))
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Não foi possível criar o projeto de jogo.") from exc


@router.get("/games")
def list_games(request: Request):
    user = current_user(request)
    with connect() as db:
        rows = db.execute("SELECT name, download_url FROM projects WHERE user_id = ? AND project_type = 'game' ORDER BY id DESC", (user["id"],)).fetchall()
    return {"games": [dict(row) for row in rows]}


@router.get("/games/preview/{slug}")
def preview_game(slug: str):
    preview = GAMES_DIR / safe_slug(slug) / "preview.html"
    if not preview.is_file():
        raise HTTPException(status_code=404, detail="Prévia não encontrada. Gere o projeto novamente.")
    return FileResponse(preview, media_type="text/html", headers={"Cache-Control": "no-store"})


@router.get("/games/download/{slug}")
def download_game(slug: str, request: Request):
    user = current_user(request)
    with connect() as db:
        owned = db.execute("SELECT 1 FROM projects WHERE user_id = ? AND name = ? AND project_type = 'game'", (user["id"], safe_slug(slug))).fetchone()
    if owned is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado na sua conta.")
    archive = GAMES_DIR / f"{safe_slug(slug)}.zip"
    if not archive.is_file():
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")
    return FileResponse(archive, filename=archive.name, media_type="application/zip")


@router.post("/games/build-apk/{slug}")
def build_android_apk(slug: str, request: Request):
    user = current_user(request)
    with connect() as db:
        owned = db.execute("SELECT 1 FROM projects WHERE user_id = ? AND name = ? AND project_type = 'game'", (user["id"], safe_slug(slug))).fetchone()
    if owned is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado na sua conta.")
    token = os.getenv("NEXORA_GITHUB_TOKEN", "").strip()
    repo = os.getenv("NEXORA_GITHUB_REPO", "").strip()
    if not token or not repo or "/" not in repo:
        raise HTTPException(
            status_code=503,
            detail="Compilação em nuvem ainda não configurada. Faltam NEXORA_GITHUB_TOKEN e NEXORA_GITHUB_REPO no servidor."
        )

    project = GAMES_DIR / safe_slug(slug)
    if not (project / "project.godot").is_file():
        raise HTTPException(status_code=404, detail="Projeto Godot não encontrado.")

    api = "https://api.github.com"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }
    branch = "nexora-games"
    project_path = f"nexora_projects/games/{safe_slug(slug)}"

    try:
        with httpx.Client(timeout=60, headers=headers) as client:
            repo_info = client.get(f"{api}/repos/{repo}")
            repo_info.raise_for_status()
            default_branch = repo_info.json().get("default_branch", "main")

            branch_response = client.get(f"{api}/repos/{repo}/git/ref/heads/{branch}")
            if branch_response.status_code == 404:
                base = client.get(f"{api}/repos/{repo}/git/ref/heads/{default_branch}")
                base.raise_for_status()
                created = client.post(
                    f"{api}/repos/{repo}/git/refs",
                    json={"ref": f"refs/heads/{branch}", "sha": base.json()["object"]["sha"]}
                )
                created.raise_for_status()
            else:
                branch_response.raise_for_status()

            for local_file in project.rglob("*"):
                if not local_file.is_file():
                    continue
                relative = local_file.relative_to(project).as_posix()
                remote_path = f"{project_path}/{relative}"
                lookup = client.get(
                    f"{api}/repos/{repo}/contents/{remote_path}",
                    params={"ref": branch}
                )
                file_payload = {
                    "message": f"NEXORA: enviar arquivo do jogo {slug}",
                    "content": base64.b64encode(local_file.read_bytes()).decode("ascii"),
                    "branch": branch
                }
                if lookup.status_code == 200:
                    file_payload["sha"] = lookup.json()["sha"]
                elif lookup.status_code != 404:
                    lookup.raise_for_status()
                saved = client.put(
                    f"{api}/repos/{repo}/contents/{remote_path}",
                    json=file_payload
                )
                saved.raise_for_status()

            dispatched = client.post(
                f"{api}/repos/{repo}/actions/workflows/build-game-apk.yml/dispatches",
                json={"ref": branch, "inputs": {"project_path": project_path}}
            )
            if dispatched.status_code == 404:
                raise HTTPException(
                    status_code=409,
                    detail="O fluxo de APK ainda não está na versão principal. Integre a atualização nº 1 primeiro."
                )
            dispatched.raise_for_status()

        return {
            "success": True,
            "message": "Projeto enviado ao compilador em nuvem. O APK será publicado nos artefatos do GitHub Actions.",
            "branch": branch,
            "project_path": project_path,
            "artifact": "nexora-android-apk",
            "actions_url": f"https://github.com/{repo}/actions"
        }
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="Não foi possível enviar o projeto ou iniciar a compilação. Verifique o token e as permissões do GitHub."
        ) from exc