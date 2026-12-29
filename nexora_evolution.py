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
            "Redução de sombras em tempo real",
            "Limite conservador de objetos físicos",
            "Perfil de renderização mobile"
        ]
    else:
        design.setdefault("automatic_improvements", ["Perfil de renderização mobile"])
    return design


def assess_upgrade(request: str) -> dict:
    text = request.lower()
    supported = []
    missing = []
    actions = []
    if any(term in text for term in ("fps", "desempenho", "otimizar", "mais leve")):
        supported.extend(["Perfil mobile", "Redução de sombras", "Limite de objetos físicos"])
        actions.append("Aplicar perfil de desempenho ao próximo projeto gerado")
    if any(term in text for term in ("gráfico", "realista", "ultra", "visual")):
        supported.append("Iluminação e cenário procedural básico")
        missing.extend(["Modelos 3D profissionais", "Texturas PBR detalhadas", "Animações avançadas"])
        actions.append("Preparar estrutura para receber assets e animações avançadas")
    if any(term in text for term in ("multiplayer", "online", "multijogador")):
        missing.extend(["Servidor multiplayer", "Sincronização de jogadores", "Sistema de salas"])
    if any(term in text for term in ("física", "veículo", "carro")):
        missing.extend(["Física veicular avançada", "Suspensão e colisões especializadas"])
    if not supported and not missing:
        supported.append("Análise de requisitos e planejamento")
        actions.append("Converter o pedido em etapas verificáveis")
    return {
        "request": request,
        "supported_now": list(dict.fromkeys(supported)),
        "missing_capabilities": list(dict.fromkeys(missing)),
        "safe_actions": list(dict.fromkeys(actions)),
        "automatic_code_changes": False,
        "approval_required_for_code_changes": True,
        "honest_status": "A NEXORA só deve afirmar que melhorou uma ferramenta depois de alterar o código e passar nos testes."
    }


@router.post("/evolution/assess")
def evolution_assess(data: UpgradeRequest):
    return assess_upgrade(data.request)
