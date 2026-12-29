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
        supported.append("Cenário procedural e iluminação básica")
        missing.extend(["Modelos 3D profissionais", "Texturas PBR", "Animações avançadas", "Pós-processamento avançado"])
        actions.append("Separar o projeto em cenário, personagem, câmera e sistemas de jogo")
        priorities.append({"priority": 2, "task": "Adicionar assets 3D licenciados e animações", "status": "not_implemented"})
    if any(term in text for term in ("multiplayer", "online", "multijogador")):
        missing.extend(["Servidor multiplayer", "Sincronização de jogadores", "Sistema de salas"])
        priorities.append({"priority": 3, "task": "Projetar servidor e salas multiplayer", "status": "not_implemented"})
    if any(term in text for term in ("física", "veículo", "carro", "corrida")):
        missing.extend(["Física veicular avançada", "Suspensão e colisões especializadas"])
        priorities.append({"priority": 2, "task": "Implementar física específica do gênero", "status": "not_implemented"})
    if any(term in text for term in ("rpg", "missão", "inventário", "inimigo")):
        missing.extend(["Sistema de inventário", "IA de inimigos", "Progressão e salvamento de campanha"])
        priorities.append({"priority": 2, "task": "Implementar sistemas centrais de RPG", "status": "not_implemented"})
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
