import re
import json
import zipfile
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent
PROJECTS_DIR = BASE_DIR / "nexora_projects"


def clean_name(name):
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", str(name))
    return name[:60] or "projeto_nexora"


def create_project(name, project_type, description, files):
    if not isinstance(files, dict) or not files:
        raise ValueError("O projeto precisa ter arquivos.")

    project_type = str(project_type).lower()

    if project_type not in ["jogo", "aplicativo", "site"]:
        raise ValueError("Tipo de projeto inválido.")

    project_name = clean_name(name)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)

    project_dir = PROJECTS_DIR / project_name
    project_dir.mkdir(exist_ok=True)

    for filename, content in files.items():
        filename = str(filename).replace("\\", "/")
        path = Path(filename)

        if path.is_absolute() or ".." in path.parts:
            raise ValueError("Caminho de arquivo inválido.")

        if not isinstance(content, str):
            raise ValueError("Conteúdo de arquivo inválido.")

        destination = (project_dir / path).resolve()

        if not destination.is_relative_to(project_dir.resolve()):
            raise ValueError("Caminho não autorizado.")

        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")

    metadata = {
        "nome": project_name,
        "tipo": project_type,
        "descricao": description,
        "criado_em": datetime.now().isoformat(),
        "arquivos": list(files.keys())
    }

    (project_dir / "nexora_project.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    zip_path = PROJECTS_DIR / f"{project_name}.zip"

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in project_dir.rglob("*"):
            if file.is_file():
                archive.write(
                    file,
                    file.relative_to(project_dir)
                )

    return {
        "sucesso": True,
        "projeto": project_name,
        "tipo": project_type,
        "arquivos": len(files),
        "download": str(zip_path)
    }


def list_projects():
    if not PROJECTS_DIR.exists():
        return []

    projects = []

    for folder in PROJECTS_DIR.iterdir():
        if folder.is_dir():
            metadata_file = folder / "nexora_project.json"

            if metadata_file.exists():
                projects.append(
                    json.loads(metadata_file.read_text(encoding="utf-8"))
                )

    return projects


def get_project(name):
    project_dir = PROJECTS_DIR / clean_name(name)
    metadata_file = project_dir / "nexora_project.json"

    if not metadata_file.exists():
        return None

    return json.loads(metadata_file.read_text(encoding="utf-8"))


def status():
    return {
        "sistema": "NEXORA BUILDER",
        "status": "Online",
        "criacao_de_jogos": True,
        "criacao_de_aplicativos": True,
        "criacao_de_sites": True,
        "exportacao_zip": True,
        "biblioteca_de_projetos": True
    }
