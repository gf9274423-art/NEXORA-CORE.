import os
import re

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexora_accounts import current_user

router = APIRouter(prefix="/tripo", tags=["tripo"])
BASE_URL = "https://openapi.tripo3d.ai/v3"
MODEL_ID = os.getenv("TRIPO_MODEL", "v3.5-20261108")


class TextTo3DRequest(BaseModel):
    prompt: str = Field(min_length=8, max_length=2000)


def _api_key():
    return os.getenv("TRIPO_API_KEY", "").strip()


def _headers():
    key = _api_key()
    if not key:
        raise HTTPException(
            status_code=503,
            detail="Integração Tripo ainda não configurada no servidor (TRIPO_API_KEY).",
        )
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _tripo_data(response):
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Resposta inválida recebida do Tripo.") from exc
    if response.is_error or payload.get("code", 0) != 0:
        message = payload.get("message", "O Tripo recusou a solicitação.")
        raise HTTPException(status_code=502, detail=str(message)[:300])
    return payload.get("data", {})


@router.get("/status")
def tripo_status(request: Request):
    current_user(request)
    configured = bool(_api_key())
    return {
        "connected": configured,
        "provider": "Tripo API v3",
        "model": MODEL_ID,
        "message": "Pronto para testar" if configured else "Aguardando configuração segura da chave no servidor.",
    }


@router.post("/generate")
async def tripo_generate(data: TextTo3DRequest, request: Request):
    current_user(request)
    headers = _headers()
    payload = {
        "prompt": data.prompt.strip(),
        "model": MODEL_ID,
        "texture": True,
        "pbr": True,
    }
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                f"{BASE_URL}/generation/text-to-model",
                headers=headers,
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Não foi possível conectar ao Tripo.") from exc
    result = _tripo_data(response)
    task_id = str(result.get("task_id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", task_id):
        raise HTTPException(status_code=502, detail="O Tripo não retornou um identificador de tarefa válido.")
    return {"success": True, "task_id": task_id, "model": MODEL_ID, "status_url": f"/tripo/tasks/{task_id}"}


@router.get("/tasks/{task_id}")
async def tripo_task(task_id: str, request: Request):
    current_user(request)
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", task_id):
        raise HTTPException(status_code=400, detail="Identificador de tarefa inválido.")
    headers = _headers()
    headers.pop("Content-Type", None)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(f"{BASE_URL}/tasks/{task_id}", headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Não foi possível consultar a tarefa no Tripo.") from exc
    result = _tripo_data(response)
    output = result.get("output") or {}
    return {
        "task_id": task_id,
        "status": result.get("status", "unknown"),
        "progress": result.get("progress", 0),
        "model_url": output.get("model_url") if result.get("status") == "success" else None,
        "preview_url": output.get("rendered_image_url") if result.get("status") == "success" else None,
        "error": result.get("error") if result.get("status") in {"failed", "cancelled", "banned", "expired"} else None,
    }
