import uvicorn
import importlib.util
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def check_files():
    required = [
        "main.py",
        "nexora_core.py",
        "nexora_update.py",
        "nexora_builder.py",
        "nexora_training.py",
        "nexora_studio.py",
        "nexora_chat.py",
        "nexora_system.py"
    ]

    result = {}

    for filename in required:
        result[filename] = (BASE_DIR / filename).is_file()

    return result


def check_modules():
    modules = [
        "nexora_update",
        "nexora_builder",
        "nexora_training",
        "nexora_studio",
        "nexora_chat",
        "nexora_system"
    ]

    result = {}

    for module in modules:
        try:
            result[module] = (
                importlib.util.find_spec(module) is not None
            )
        except (ImportError, ValueError):
            result[module] = False

    return result


def launch():
    files = check_files()
    missing = [name for name, exists in files.items() if not exists]

    if missing:
        raise RuntimeError(
            "Arquivos ausentes: " + ", ".join(missing)
        )

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=False
    )


if __name__ == "__main__":
    launch()
