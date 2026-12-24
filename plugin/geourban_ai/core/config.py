"""Constantes e configurações centrais do plugin GeoUrban AI."""

import os
from pathlib import Path

PLUGIN_ID = "geourban_ai"
PLUGIN_NAME = "GeoUrban AI"
PLUGIN_MENU_NAME = "&GeoUrban AI"
PLUGIN_VERSION = "0.1.0"

PLUGIN_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLUGIN_DIR.parent.parent
AI_ENGINE_DIR = PROJECT_ROOT / "ai_engine"
INFERENCE_SERVICE_PATH = AI_ENGINE_DIR / "inference_service.py"

EXTRACTION_MODES = ("quadra_lote", "logradouro", "geral")


def get_ai_engine_python() -> Path:
    """Retorna o executável Python do ambiente virtual independente (ai_engine)."""
    if os.name == "nt":
        return AI_ENGINE_DIR / ".venv" / "Scripts" / "python.exe"
    return AI_ENGINE_DIR / ".venv" / "bin" / "python"
