from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(tags=["evolution"])


class UpgradeRequest(BaseModel):
    request: str = Field(min_length=3, max_length=4000)


def apply_safe_profile(description: str, design: dict) -> dict:
    text = description.lower()
    if any(term in text for term in ("fps", "mais leve", "desempenho", "otimizar", "celular fraco")):
        design["performance_profile"] = "performance"
        design["quality_profile"] = "mobile_optimized"
        design["shadows"] = False
        design["obstacles"] = min(int(design.get("obstacles", 12)), 10)
        design["target_fps"] = 60
        design["automatic_improvements"] = [
            "Sombras desativadas para reduzir custo de renderização",
            "Quantidade de objetos limitada para celulares",
            "Perfil de renderização mobile"
        ]
    else:
        design.setdefault("automatic_improvements", ["Perfil mobile equilibrado"])
    return design


def assess_upgrade(request: str) -> dict:
    text = request.lower()
    supported = []
    missing = []
    actions = []
    priorities = []
    if any(term in text for term in ("fps", "desempenho", "otimizar", "mais leve", "celular fraco")):
        supported.extend(["Perfil mobile", "Controle de sombras", "Limite de objetos do cenário"])
        actions.append("Aplicar perfil de desempenho ao próximo jogo criado")
        priorities.append({"priority": 1, "task": "Medir FPS em aparelho real", "status": "needs_device_test"})
    if any(term in text for term in ("gráfico", "realista", "ultra", "visual", "qualidade")):
        supported.extend([
            "Geração de cenário 3D procedural",
            "Iluminação, céu, sombras configuráveis e perfil de desempenho mobile",
            "Personagem 3D com câmera em terceira pessoa e controles touch"
        ])
        missing.extend([
            "Biblioteca de modelos 3D profissionais e licenciados",
            "Materiais PBR completos (albedo, normal, roughness e ambient occlusion)",
            "Animações avançadas com esqueleto e captura de movimento",
            "Terreno detalhado com LOD e streaming de mundo",
            "Pós-processamento avançado validado em aparelhos Android"
        ])
        actions.append("Usar um perfil de alta fidelidade mobile e validar cada asset e efeito por desempenho")
        priorities.append({"priority": 1, "task": "Criar pipeline de assets PBR, modelos otimizados e LOD", "status": "not_implemented"})
        priorities.append({"priority": 2, "task": "Adicionar animações avançadas e efeitos climáticos", "status": "not_implemented"})
    if any(term in text for term in ("multiplayer", "online", "multijogador")):
        supported.append("Salas privadas online e em rede local para até 8 jogadores, com sincronização básica de posição")
        missing.extend(["Servidor autoritativo para validar movimentos e ações", "Autenticação de jogadores vinculada a contas e aprovação de entrada pelo anfitrião", "Sincronização de construções, inventário, animais e salvamento compartilhado do mundo", "Reconexão e hospedagem persistente do mundo"])
        priorities.append({"priority": 1, "task": "Criar servidor autoritativo e sincronizar o estado completo do mundo", "status": "not_implemented"})
    if any(term in text for term in ("física", "veículo", "carro", "corrida")):
        missing.extend(["Física veicular avançada", "Suspensão e colisões especializadas"])
        priorities.append({"priority": 2, "task": "Implementar física específica do gênero", "status": "not_implemented"})
    if any(term in text for term in ("sobrevivência", "sobreviver", "pesca", "pescar", "caça", "caçar", "agricultura", "fazenda", "fome", "sede")):
        supported.extend([
            "Ambiente 3D com rio, lago e terreno procedural",
            "Coleta de frutas, madeira e pedra",
            "Fome e sede com consumo ao longo do tempo",
            "Comer frutas e beber perto do rio",
            "Pesca simples no rio e preparo de peixe na fogueira"
        ])
        missing.extend([
            "Pesca avançada com varas, iscas e espécies diferentes",
            "Caça interativa e fauna com comportamento",
            "Plantio, colheita e crescimento de culturas",
            "Criação e manejo de animais",
            "Veículos, barcos e sistema de combustível"
        ])
        priorities.append({"priority": 1, "task": "Adicionar pesca, fogueira e caça interativa", "status": "not_implemented"})
        priorities.append({"priority": 2, "task": "Adicionar agricultura e criação de animais", "status": "not_implemented"})
    if any(term in text for term in ("rpg", "missão", "inventário", "inimigo")):
        supported.extend(["Inventário básico", "Missões com progresso", "Salvamento local", "Inimigos perseguidores básicos"])
        missing.extend(["Progressão de campanha e equipamentos", "IA de inimigos com estados e comportamento avançado"])
        priorities.append({"priority": 2, "task": "Expandir progressão, equipamentos e IA de inimigos", "status": "not_implemented"})
    if not supported and not missing:
        supported.append("Análise de requisitos e planejamento")
        actions.append("Converter o pedido em etapas verificáveis")
        priorities.append({"priority": 1, "task": "Definir critérios de aceitação", "status": "ready"})
    return {
        "request": request,
        "supported_now": list(dict.fromkeys(supported)),
        "missing_capabilities": list(dict.fromkeys(missing)),
        "safe_actions": list(dict.fromkeys(actions)),
        "improvement_roadmap": priorities,
        "automatic_code_changes": False,
        "approval_required_for_code_changes": True,
        "honest_status": "A NEXORA não altera o próprio código automaticamente nesta versão. Só declara uma melhoria concluída depois de implementar e testar."
    }


@router.post("/evolution/assess")
def evolution_assess(data: UpgradeRequest):
    return assess_upgrade(data.request)


@router.post("/evolution/plan")
def evolution_plan(data: UpgradeRequest):
    plan = assess_upgrade(data.request)
    return {
        "status": "plan_created",
        "plan": plan,
        "next_step": "Executar uma melhoria por vez, validar os testes e só então publicar."
    }
