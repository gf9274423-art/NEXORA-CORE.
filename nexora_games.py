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
    if pending_world_entry and is_instance_valid(lobby_layer):
        lobby_layer.hide()

func _process(delta: float) -> void:
    if survival_enabled:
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
    _network_request("/multiplayer/rooms/%s/world" % room_code, HTTPClient.METHOD_POST,
        {"player_id": network_player_id, "world_data": snapshot}, next_action)

func _apply_multiplayer_world(snapshot: Dictionary, apply_player_position: bool = true) -> void:
    if snapshot.is_empty():
        return
    var apply_owner_state := network_is_host or (multiplayer.multiplayer_peer != null and multiplayer.is_server())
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
    var shade := ColorRect.new()
    # Fundo opaco: o mundo 3D não aparece atrás do lobby.
    shade.color = Color(0.012, 0.022, 0.038, 1.0)
    shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    lobby_layer.add_child(shade)
    # Marca NEXORA grande no topo, com gradiente animado por shader.
    var brand := Label.new()
    brand.text = "NEXORA"
    brand.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    brand.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
    brand.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    brand.offset_top = 12.0
    brand.offset_bottom = -500.0
    brand.add_theme_font_size_override("font_size", 88)
    brand.add_theme_color_override("font_color", Color.WHITE)
    var brand_shader := Shader.new()
    brand_shader.code = """
shader_type canvas_item;
void fragment() {
    vec4 glyph = texture(TEXTURE, UV);
    vec3 left_color = vec3(0.20, 0.88, 1.0);
    vec3 middle_color = vec3(0.55, 0.38, 1.0);
    vec3 right_color = vec3(1.0, 0.38, 0.72);
    vec3 gradient_color = UV.x < 0.5
        ? mix(left_color, middle_color, UV.x * 2.0)
        : mix(middle_color, right_color, (UV.x - 0.5) * 2.0);
    COLOR = vec4(gradient_color, glyph.a);
}
"""
    var brand_material := ShaderMaterial.new()
    brand_material.shader = brand_shader
    brand.material = brand_material
    lobby_layer.add_child(brand)
    var center := CenterContainer.new()
    center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    lobby_layer.add_child(center)
    var panel := PanelContainer.new()
    var screen_width := get_viewport().get_visible_rect().size.x
    panel.custom_minimum_size = Vector2(minf(560.0, screen_width - 28.0), 0)
    var panel_style := StyleBoxFlat.new()
    panel_style.bg_color = Color(0.035, 0.055, 0.065, 0.97)
    panel_style.border_color = Color(0.48, 0.62, 0.50, 0.9)
    panel_style.set_border_width_all(2)
    panel_style.set_corner_radius_all(18)
    panel_style.content_margin_left = 22.0
    panel_style.content_margin_right = 22.0
    panel_style.content_margin_top = 24.0
    panel_style.content_margin_bottom = 22.0
    panel.add_theme_stylebox_override("panel", panel_style)
    center.add_child(panel)
    var pages := VBoxContainer.new()
    pages.add_theme_constant_override("separation", 14)
    panel.add_child(pages)
    var title := Label.new()
    title.text = str(design.get("title", "NEXORA SURVIVAL")).to_upper()
    title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    title.add_theme_font_size_override("font_size", 34)
    title.add_theme_color_override("font_color", Color(0.93, 0.96, 0.88))
    pages.add_child(title)
    var subtitle := Label.new()
    subtitle.text = "MUNDO ABERTO • SOBREVIVA • EXPLORE • CONSTRUA"
    subtitle.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    subtitle.add_theme_font_size_override("font_size", 13)
    subtitle.add_theme_color_override("font_color", Color(0.65, 0.76, 0.67))
    pages.add_child(subtitle)
    pages.add_child(HSeparator.new())
    var home := VBoxContainer.new()
    home.add_theme_constant_override("separation", 12)
    pages.add_child(home)
    var play := Button.new()
    play.text = "JOGAR"
    play.custom_minimum_size = Vector2(0, 104)
    play.add_theme_font_size_override("font_size", 36)
    _style_lobby_button(play, true)
    home.add_child(play)
    var wardrobe := Button.new()
    wardrobe.text = "VESTIÁRIO"
    wardrobe.custom_minimum_size.y = 58
    wardrobe.add_theme_font_size_override("font_size", 20)
    _style_lobby_button(wardrobe, false)
    wardrobe.pressed.connect(_open_outfit_menu)
    home.add_child(wardrobe)
    var friends := Button.new()
    friends.text = "MULTIPLAYER"
    friends.custom_minimum_size.y = 54
    _style_lobby_button(friends, false)
    home.add_child(friends)
    var worlds := VBoxContainer.new()
    worlds.add_theme_constant_override("separation", 10)
    worlds.visible = false
    pages.add_child(worlds)
    var world_title := Label.new()
    world_title.text = "SELECIONAR MUNDO"
    world_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    world_title.add_theme_font_size_override("font_size", 24)
    worlds.add_child(world_title)
    var world_hint := Label.new()
    world_hint.text = "Escolha um mundo salvo ou crie um novo."
    world_hint.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    worlds.add_child(world_hint)
    var main_world := Button.new()
    main_world.text = "🌎  MUNDO PRINCIPAL\nContinuar sua aventura"
    main_world.custom_minimum_size.y = 78
    main_world.add_theme_font_size_override("font_size", 19)
    _style_lobby_button(main_world, true)
    main_world.pressed.connect(func(): _select_survival_world("main", 0))
    worlds.add_child(main_world)
    for saved_world in _load_survival_world_catalog():
        if not saved_world is Dictionary or str(saved_world.get("id", "main")) == "main":
            continue
        var saved_id := str(saved_world.get("id", ""))
        var saved_seed := int(saved_world.get("seed", 0))
        var saved_button := Button.new()
        saved_button.text = "🌲  " + str(saved_world.get("name", "Mundo salvo"))
        saved_button.custom_minimum_size.y = 66
        saved_button.add_theme_font_size_override("font_size", 18)
        _style_lobby_button(saved_button, false)
        saved_button.pressed.connect(_select_survival_world.bind(saved_id, saved_seed))
        worlds.add_child(saved_button)
    var create_world := Button.new()
    create_world.text = "＋  CRIAR NOVO MAPA"
    create_world.custom_minimum_size.y = 66
    create_world.add_theme_font_size_override("font_size", 20)
    _style_lobby_button(create_world, false)
    create_world.pressed.connect(_create_survival_world)
    worlds.add_child(create_world)
    var world_status := Label.new()
    world_status.text = "O mundo principal permanece preservado."
    world_status.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    world_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    worlds.add_child(world_status)
    var modes := VBoxContainer.new()
    modes.add_theme_constant_override("separation", 12)
    modes.visible = false
    pages.add_child(modes)
    var multiplayer_title := Label.new()
    multiplayer_title.text = "JOGAR COM AMIGOS"
    multiplayer_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    modes.add_child(multiplayer_title)
    var host := Button.new()
    host.text = "CRIAR MUNDO MULTIPLAYER"
    host.custom_minimum_size.y = 64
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
    join.custom_minimum_size.y = 60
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
    back_modes.pressed.connect(func(): modes.hide(); home.show())
    modes.add_child(back_modes)
    var back_worlds := Button.new()
    back_worlds.text = "VOLTAR"
    back_worlds.pressed.connect(func(): worlds.hide(); home.show())
    worlds.add_child(back_worlds)
    play.pressed.connect(_switch_lobby_page.bind(home, worlds))
    friends.pressed.connect(_switch_lobby_page.bind(home, modes))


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


func _style_lobby_button(button: Button, primary: bool) -> void:
    var normal := StyleBoxFlat.new()
    normal.bg_color = Color(0.34, 0.49, 0.34, 1.0) if primary else Color(0.10, 0.16, 0.16, 1.0)
    normal.border_color = Color(0.76, 0.86, 0.67, 1.0) if primary else Color(0.35, 0.49, 0.39, 1.0)
    normal.set_border_width_all(2)
    normal.set_corner_radius_all(10)
    normal.content_margin_left = 18.0
    normal.content_margin_right = 18.0
    var hover := normal.duplicate() as StyleBoxFlat
    hover.bg_color = Color(0.43, 0.59, 0.41, 1.0) if primary else Color(0.16, 0.24, 0.21, 1.0)
    var pressed := normal.duplicate() as StyleBoxFlat
    pressed.bg_color = Color(0.24, 0.36, 0.25, 1.0) if primary else Color(0.07, 0.11, 0.12, 1.0)
    button.add_theme_stylebox_override("normal", normal)
    button.add_theme_stylebox_override("hover", hover)
    button.add_theme_stylebox_override("pressed", pressed)
    button.add_theme_color_override("font_color", Color(0.97, 0.98, 0.93))
    button.add_theme_color_override("font_hover_color", Color.WHITE)
    button.add_theme_color_override("font_pressed_color", Color(0.88, 0.94, 0.85))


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
    else:
        inventory_label.text = item_name + "  •  quantidade: " + str(inventory.call("get_count", item_name))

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

func _terrain_height(x: float, z: float) -> float:
    var rolling := sin(x * 0.075) * cos(z * 0.068) * 1.05 + sin((x + z) * 0.038) * 0.62 + sin(x * 0.31 + cos(z * 0.19)) * 0.11 + cos(z * 0.27 - sin(x * 0.16)) * 0.08
    var ridge: float = abs(sin(x * 0.052 + z * 0.031)) * 1.15
    var mountains := 0.0
    var peaks := [Vector3(-36.0, 0.0, -34.0), Vector3(35.0, 0.0, -36.0), Vector3(-37.0, 0.0, 34.0), Vector3(36.0, 0.0, 35.0), Vector3(0.0, 0.0, 41.0), Vector3(-88.0, 0.0, -82.0), Vector3(88.0, 0.0, -78.0), Vector3(-92.0, 0.0, 78.0), Vector3(90.0, 0.0, 88.0)]
    for peak in peaks:
        var dx: float = (x - peak.x) / 10.5
        var dz: float = (z - peak.z) / 13.0
        mountains += 12.0 * exp(-((dx * dx) + (dz * dz)) * 0.5)
    var river_flatten: float = clampf((abs(z + 22.0) - 6.0) / 8.0, 0.0, 1.0)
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
    visual.material_override = _material(tint)
    body.add_child(visual)
    var collision := CollisionShape3D.new()
    var box_shape := BoxShape3D.new()
    box_shape.size = box_size
    collision.shape = box_shape
    body.add_child(collision)
    parent.add_child(body)
    return body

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
        var depth := clampf(float(site.get("depth", 1.5)), 1.0, 12.0)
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
        var ore_names := ["Carvão", "Ferro", "Cobre", "Ouro", "Cristal"]
        var ore_colors := [Color(0.12, 0.12, 0.13), Color(0.62, 0.58, 0.52), Color(0.72, 0.34, 0.16), Color(0.92, 0.70, 0.18), Color(0.24, 0.72, 0.88)]
        var ore_depths := [4.5, 5.5, 7.0, 9.0, 10.5]
        var ore_count := 5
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
            ore_area.body_entered.connect(func(body: Node3D):
                if body != player or not is_instance_valid(inventory):
                    return
                inventory.call("add_item", ore_name, 1)
                var updated_mined: Array = excavation_sites[site_index].get("mined_ores", [])
                updated_mined.append(ore_id)
                excavation_sites[site_index]["mined_ores"] = updated_mined
                ore_area.queue_free()
                win_label.text = "Minério coletado: " + ore_name
                _refresh_inventory_ui()
                _save_multiplayer_world()
            )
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
    if existing_depth >= 12.0:
        win_label.text = "Esta escavação chegou a 12 m. Amplie a entrada antes de aprofundar."
        return
    var surface_y := _terrain_height(ground_x, ground_z)
    if site_index < 0:
        excavation_sites.append({"x": ground_x, "z": ground_z, "surface_y": surface_y, "depth": 1.5, "radius": 1.4, "mined_ores": []})
    else:
        excavation_sites[site_index]["depth"] = minf(existing_depth + 1.5, 12.0)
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
    world_terrain_segments = 320 if str(design.get("genre", "")) == "sobrevivência" else 72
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
    safety_floor.position = Vector3(0.0, -0.65, 0.0)
    var safety_collision := CollisionShape3D.new()
    var safety_shape := BoxShape3D.new()
    safety_shape.size = Vector3(size + 8.0, 1.0, size + 8.0)
    safety_collision.shape = safety_shape
    safety_collision.disabled = str(design.get("genre", "")) == "sobrevivência"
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
            trunk.material_override = _asset_material("res://assets/bark.svg", Color(0.28, 0.19, 0.12), 0.98)
            prop.add_child(trunk)
            # Copa em vários volumes e galhos visíveis para quebrar a aparência de árvore geométrica.
            for branch_index in range(8):
                var branch := MeshInstance3D.new()
                var branch_mesh := CylinderMesh.new()
                branch_mesh.top_radius = 0.035
                branch_mesh.bottom_radius = 0.085
                branch_mesh.height = rng.randf_range(0.85, 1.35)
                branch.mesh = branch_mesh
                var branch_angle := TAU * float(branch_index) / 6.0
                branch.position = Vector3(cos(branch_angle) * 0.32, trunk_mesh.height * rng.randf_range(0.55, 0.82), sin(branch_angle) * 0.32)
                branch.rotation.z = -0.85
                branch.rotation.y = -branch_angle
                branch.material_override = _asset_material("res://assets/bark.svg", Color(0.25, 0.16, 0.10), 0.98)
                prop.add_child(branch)
            for crown_index in range(12):
                var crown := MeshInstance3D.new()
                var crown_mesh := SphereMesh.new()
                crown_mesh.radius = rng.randf_range(0.62, 1.12)
                crown_mesh.height = crown_mesh.radius * rng.randf_range(1.45, 2.0)
                crown.mesh = crown_mesh
                var crown_angle := TAU * float(crown_index) / 9.0
                crown.position = Vector3(cos(crown_angle) * rng.randf_range(0.25, 0.72), trunk_mesh.height + rng.randf_range(0.25, 1.1), sin(crown_angle) * rng.randf_range(0.25, 0.72))
                crown.scale = Vector3(rng.randf_range(0.86, 1.18), rng.randf_range(0.82, 1.22), rng.randf_range(0.86, 1.18))
                crown.material_override = _asset_material("res://assets/leaves.svg", Color(rng.randf_range(0.055, 0.12), rng.randf_range(0.19, 0.34), rng.randf_range(0.055, 0.13)), 0.96)
                prop.add_child(crown)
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
    grass_batch.instance_count = 10000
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
    for i in range(680 if str(design.get("genre", "")) == "sobrevivência" else 170):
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
                shrub.material_override = _wind_material("res://assets/leaves.svg", Color(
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
        var ground := MeshInstance3D.new()
        var patch := PlaneMesh.new()
        patch.size = Vector2(size * 0.24, size * 0.92)
        ground.mesh = patch
        ground.position = region["center"]
        ground.material_override = _material(region["color"])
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
                trunk.material_override = _asset_material("res://assets/bark.svg", Color(0.25, 0.20, 0.16))
                prop.add_child(trunk)
                for tier in range(3):
                    var pine := MeshInstance3D.new()
                    var cone := CylinderMesh.new()
                    cone.top_radius = 0.0
                    cone.bottom_radius = 1.05 - float(tier) * 0.20
                    cone.height = 1.35
                    pine.mesh = cone
                    pine.position.y = trunk_mesh.height * 0.55 + float(tier) * 0.72
                    pine.material_override = _wind_material("res://assets/leaves.svg", Color(0.70, 0.82, 0.88), 0.07, 0.62)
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
    # Folhas da copa e pequenos folíolos das lianas tropicais.
    leaf_batch.instance_count = 4608
    var leaf_cursor := 0
    var vine_material := _wind_material("", Color(0.10, 0.24, 0.075), 0.035, 0.72)
    for side in [-1.0, 1.0]:
        for i in range(64):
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
            trunk.material_override = _asset_material("res://assets/bark.svg", Color(0.25, 0.16, 0.09), 0.98)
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
                root.material_override = _asset_material("res://assets/bark.svg", Color(0.22, 0.14, 0.075), 0.98)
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
                branch.material_override = _asset_material("res://assets/bark.svg", Color(0.24, 0.15, 0.085), 0.98)
                tree.add_child(branch)
            for crown_index in range(12):
                var crown := MeshInstance3D.new()
                var crown_mesh := SphereMesh.new()
                crown_mesh.radius = rng.randf_range(1.05, 1.95)
                crown_mesh.height = crown_mesh.radius * rng.randf_range(1.2, 1.8)
                crown.mesh = crown_mesh
                var crown_angle := TAU * float(crown_index) / 10.0
                crown.position = Vector3(cos(crown_angle) * rng.randf_range(0.35, 1.0), height * 0.70 + rng.randf_range(-0.15, 1.15), sin(crown_angle) * rng.randf_range(0.35, 1.0))
                crown.scale = Vector3(rng.randf_range(0.82, 1.22), rng.randf_range(0.78, 1.28), rng.randf_range(0.82, 1.22))
                crown.material_override = _wind_material("res://assets/leaves.svg", Color(rng.randf_range(0.035, 0.10), rng.randf_range(0.22, 0.39), rng.randf_range(0.055, 0.15)), 0.19, 0.58)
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

            # Lianas pendentes quebram a repetição das copas e acrescentam
            # vegetação vertical entre os troncos da mata tropical.
            if i % 2 == 0:
                var vine_length := rng.randf_range(1.7, 3.4)
                var vine := MeshInstance3D.new()
                var vine_mesh := CylinderMesh.new()
                vine_mesh.top_radius = 0.012
                vine_mesh.bottom_radius = 0.028
                vine_mesh.height = vine_length
                vine_mesh.radial_segments = 5
                vine.mesh = vine_mesh
                var vine_x := rng.randf_range(-1.35, 1.35)
                var vine_z := rng.randf_range(-1.25, 1.25)
                vine.position = Vector3(vine_x, height * 0.76 - vine_length * 0.5, vine_z)
                vine.rotation.z = rng.randf_range(-0.13, 0.13)
                vine.rotation.x = rng.randf_range(-0.13, 0.13)
                vine.material_override = vine_material
                tree.add_child(vine)

                # Folíolos instanciados em GPU acompanham cada liana.
                for leaflet_index in range(8):
                    var leaflet_y := height * 0.76 - vine_length * (float(leaflet_index) + 0.5) / 8.0
                    var leaflet_angle := rng.randf_range(0.0, TAU)
                    var leaflet_position := tree.position + Vector3(
                        vine_x + cos(leaflet_angle) * 0.075,
                        leaflet_y,
                        vine_z + sin(leaflet_angle) * 0.075
                    )
                    var leaflet_scale := Vector3(0.34, 0.24, 0.58)
                    var leaflet_basis := Basis(Vector3.UP, leaflet_angle).scaled(leaflet_scale)
                    leaf_batch.set_instance_transform(leaf_cursor, Transform3D(leaflet_basis, leaflet_position))
                    leaf_batch.set_instance_color(leaf_cursor, Color(
                        rng.randf_range(0.68, 0.92),
                        rng.randf_range(0.82, 1.12),
                        rng.randf_range(0.62, 0.88),
                        1.0
                    ))
                    leaf_cursor += 1

    var leaf_instance := MultiMeshInstance3D.new()
    leaf_instance.name = "Folhas_Individuais_GPU"
    leaf_instance.multimesh = leaf_batch
    leaf_instance.material_override = _wind_material("res://assets/leaves.svg", Color(0.075, 0.29, 0.095), 0.19, 0.58)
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
    flower_batch.instance_count = 900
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
    fern_batch.instance_count = 1800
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
    fern_instance.material_override = _wind_material("res://assets/leaves.svg", Color(0.48, 0.78, 0.34, 0.92), 0.075, 0.82)
    add_child(fern_instance)

    # Troncos caídos e musgosos quebram a repetição do chão da floresta.
    for log_index in range(22):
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
        log.material_override = _asset_material("res://assets/bark.svg", Color(0.19, 0.13, 0.075), 0.98)
        add_child(log)

    # Serapilheira: folhas caídas quebram a aparência uniforme do solo da mata.
    var litter_mesh := PlaneMesh.new()
    litter_mesh.size = Vector2(0.34, 0.22)
    var litter_batch := MultiMesh.new()
    litter_batch.transform_format = MultiMesh.TRANSFORM_3D
    litter_batch.use_colors = true
    litter_batch.mesh = litter_mesh
    litter_batch.instance_count = 2600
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
    mushroom_stems.instance_count = 150
    var mushroom_caps := MultiMesh.new()
    mushroom_caps.transform_format = MultiMesh.TRANSFORM_3D
    mushroom_caps.mesh = mushroom_cap_mesh
    mushroom_caps.instance_count = 150
    for mushroom_index in range(150):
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
    if absf(z + 22.0) < 17.0 and absf(x) < 35.0:
        biome_label.text = "Bioma: Mata Amazônica • Rio"
    elif x < -14.0:
        biome_label.text = "Bioma: Tundra gelada • Inverno"
    elif x > 14.0:
        biome_label.text = "Bioma: Deserto das dunas"
    else:
        biome_label.text = "Bioma: Floresta temperada"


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


func _build_survival_environment() -> void:
    # Rio navegável visualmente, margens rochosas e água com material translúcido.
    var water := MeshInstance3D.new()
    water.name = "Rio"
    var water_mesh := PlaneMesh.new()
    water_mesh.size = Vector2(176.0, 12.0)
    water_mesh.subdivide_width = 112
    water_mesh.subdivide_depth = 12
    water.mesh = water_mesh
    var water_material := _water_material(Color(0.10, 0.39, 0.55), 0.86)
    water.material_override = water_material
    water.position = Vector3(0, 0.09, -22.0)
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
        animal.position = Vector3(spawn_x, 0.0, spawn_z)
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
        fish.position = Vector3(-27.0 + float(i) * 8.5, 0.34 + float(i % 2) * 0.08, -22.0 + float(i % 3) * 1.8)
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
        log.material_override = _asset_material("res://assets/bark.svg", Color(0.25, 0.13, 0.07))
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
            var boulder := MeshInstance3D.new()
            var boulder_mesh := SphereMesh.new()
            boulder_mesh.radius = 1.65 if j % 2 == 0 else 1.25
            boulder_mesh.height = boulder_mesh.radius * 1.5
            boulder.mesh = boulder_mesh
            boulder.position = Vector3(side * (2.2 + float(j % 2) * 0.3), 1.2 + float(j) * 0.72, -float(j) * 1.6)
            boulder.material_override = cave_material
            cave.add_child(boulder)
    var roof := MeshInstance3D.new()
    var roof_mesh := SphereMesh.new()
    roof_mesh.radius = 3.5
    roof_mesh.height = 3.0
    roof.mesh = roof_mesh
    roof.scale = Vector3(1.0, 0.7, 2.4)
    roof.position = Vector3(0, 3.5, -4.0)
    roof.material_override = cave_material
    cave.add_child(roof)
    var inner := MeshInstance3D.new()
    var inner_mesh := BoxMesh.new()
    inner_mesh.size = Vector3(3.4, 0.15, 15.0)
    inner.mesh = inner_mesh
    inner.position = Vector3(0, 0.04, -8.0)
    inner.material_override = _material(Color(0.12, 0.12, 0.11))
    cave.add_child(inner)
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
    if not is_instance_valid(player) or player.global_position.distance_to(Vector3(0, 0, -22)) > 12.0:
        win_label.text = "Chegue perto do rio para beber."
        return
    thirst = min(100.0, thirst + 35.0)
    _refresh_survival_hud()
    win_label.text = "Você bebeu água do rio."

func _fish() -> void:
    if not is_instance_valid(player) or player.global_position.distance_to(Vector3(0, 0, -22)) > 12.0:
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
    stump.material_override = _asset_material("res://assets/bark.svg", Color(0.30, 0.19, 0.11))
    add_child(stump)
    tree.queue_free()
    inventory.call("add_item", "Madeira", 5)
    inventory.call("add_item", "Fibra", 2)
    win_label.text = "Árvore derrubada! +5 madeiras, +2 fibras. O toco ficou no local."
    _refresh_inventory_ui()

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
    joystick_base.size = Vector2(132, 132)
    joystick_base.set_anchors_preset(Control.PRESET_BOTTOM_LEFT)
    joystick_base.position = Vector2(34, -166)
    joystick_base.mouse_filter = Control.MOUSE_FILTER_IGNORE
    layer.add_child(joystick_base)
    joystick_knob = ColorRect.new()
    joystick_knob.name = "JoystickKnob"
    joystick_knob.color = Color(0.78, 0.84, 0.88, 0.72)
    joystick_knob.size = Vector2(54, 54)
    joystick_knob.position = Vector2(39, 39)
    joystick_knob.mouse_filter = Control.MOUSE_FILTER_IGNORE
    joystick_base.add_child(joystick_knob)
    jump_button = Button.new()
    jump_button.text = "PULAR"
    jump_button.custom_minimum_size = Vector2(112, 64)
    jump_button.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
    jump_button.position = Vector2(-132, -104)
    jump_button.add_theme_font_size_override("font_size", 18)
    layer.add_child(jump_button)
    jump_button.pressed.connect(_jump)
    crouch_button = Button.new()
    crouch_button.text = "AGACHAR"
    crouch_button.custom_minimum_size = Vector2(116, 52)
    crouch_button.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
    crouch_button.position = Vector2(-270, -104)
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
        if event.pressed and event.position.x <= minf(220.0, split) and event.position.y >= viewport_size.y - 250.0:
            touch_origin = Vector2(100.0, viewport_size.y - 100.0)
            touch_active = true
            touch_move = ((event.position - touch_origin) / 58.0).limit_length(1.0)
            _update_joystick_visual()
        elif not event.pressed:
            touch_active = false
            touch_move = Vector2.ZERO
            _update_joystick_visual()
    elif event is InputEventScreenDrag:
        if event.position.x > split:
            look_delta += event.relative
        elif touch_active:
            touch_move = ((event.position - touch_origin) / 58.0).limit_length(1.0)
            _update_joystick_visual()

func _update_joystick_visual() -> void:
    if not is_instance_valid(joystick_knob):
        return
    joystick_knob.position = Vector2(39, 39) + touch_move * 36.0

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
    (project / "preview.html").write_text(make_browser_preview(data, design), encoding="utf-8")
    archive = GAMES_DIR / f"{slug}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in project.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(project))
    return {"success": True, "game": slug, "engine": "Godot 4", "genre": data.genre,
            "design": design, "files": list(files) + ["preview.html"], "preview_url": f"/games/preview/{slug}", "download_url": f"/games/download/{slug}",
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
