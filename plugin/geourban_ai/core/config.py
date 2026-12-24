"""Constantes e configurações centrais do plugin GeoUrban AI."""

from pathlib import Path

PLUGIN_ID = "geourban_ai"
PLUGIN_NAME = "GeoUrban AI"
PLUGIN_MENU_NAME = "&GeoUrban AI"
PLUGIN_VERSION = "0.1.0"

PLUGIN_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLUGIN_DIR.parent.parent
AI_ENGINE_DIR = PROJECT_ROOT / "ai_engine"
