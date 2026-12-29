import html
import re
import zipfile
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

router = APIRouter(tags=["projects"])
ROOT = Path(__file__).resolve().parent
PROJECTS_DIR = ROOT / "nexora_projects" / "web"


class WebProjectRequest(BaseModel):
    title: str = Field(default="Projeto NEXORA", min_length=1, max_length=60)
    description: str = Field(min_length=5, max_length=4000)
    kind: str = Field(pattern="^(site|app)$")


def safe_slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_").lower()[:48] or "projeto_nexora"


def create_web_project(data: WebProjectRequest):
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    slug = safe_slug(data.title)
    folder = PROJECTS_DIR / slug
    folder.mkdir(parents=True, exist_ok=True)
    title = html.escape(data.title)
    description = html.escape(data.description)
    label = "Aplicativo web" if data.kind == "app" else "Site"
    page = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#080808"><title>__TITLE__</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#080808;color:#f5f5f5;font:16px Arial,sans-serif}
header{padding:22px 7%;border-bottom:1px solid #333}main{max-width:900px;margin:9vh auto;padding:24px}
.tag{color:#aaa;text-transform:uppercase;letter-spacing:3px;font-size:12px}
h1{font-size:clamp(34px,7vw,64px);margin:12px 0}p{line-height:1.7;color:#ccc}
.panel{background:#151515;border:1px solid #333;border-radius:18px;padding:24px;margin-top:28px}
button{background:#f5f5f5;color:#080808;border:0;border-radius:10px;padding:13px 18px;font-weight:bold}
</style></head><body><header><strong>NEXORA PROJECT</strong></header>
<main><div class="tag">__LABEL__ criado pela NEXORA CORE</div><h1>__TITLE__</h1>
<div class="panel"><p>__DESCRIPTION__</p><button id="action">Começar</button><p id="feedback" aria-live="polite"></p></div></main>
<script>document.getElementById('action').addEventListener('click',()=>{document.getElementById('feedback').textContent='Seu projeto está pronto para personalização.'});</script>
</body></html>"""
    page = page.replace("__TITLE__", title).replace("__DESCRIPTION__", description).replace("__LABEL__", label)
    (folder / "index.html").write_text(page, encoding="utf-8")
    (folder / "README.md").write_text(
        f"# {data.title}\n\n{label} inicial criado pela NEXORA CORE.\n\n"
        f"Pedido original: {data.description}\n\nAbra index.html no navegador. "
        "Este é um ponto de partida funcional; integrações, banco de dados e publicação ainda precisam ser configurados.\n",
        encoding="utf-8",
    )
    archive = PROJECTS_DIR / f"{slug}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in folder.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(folder))
    return {"success": True, "project": slug, "kind": data.kind,
            "files": ["index.html", "README.md"], "download_url": f"/projects/download/{slug}"}


@router.post("/projects/create")
def generate_web_project(data: WebProjectRequest):
    try:
        return create_web_project(data)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Não foi possível criar o projeto web.") from exc


@router.get("/projects/download/{slug}")
def download_web_project(slug: str):
    archive = PROJECTS_DIR / f"{safe_slug(slug)}.zip"
    if not archive.is_file():
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")
    return FileResponse(archive, filename=archive.name, media_type="application/zip")
