"""Testes básicos de carregamento e metadados do plugin GeoUrban AI."""

from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent / "plugin" / "geourban_ai"


def test_required_plugin_files_exist() -> None:
    for filename in ("__init__.py", "metadata.txt", "main.py", "resources.py"):
        assert (PLUGIN_DIR / filename).is_file(), f"Arquivo ausente: {filename}"
