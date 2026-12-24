"""Testes básicos de carregamento, metadados e registro do plugin GeoUrban AI."""

from pathlib import Path
import sys

PLUGIN_DIR = Path(__file__).resolve().parent.parent / "plugin" / "geourban_ai"
PLUGIN_PARENT = PLUGIN_DIR.parent
if str(PLUGIN_PARENT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_PARENT))


def test_required_plugin_files_exist() -> None:
    for filename in ("__init__.py", "metadata.txt", "main.py", "resources.py"):
        assert (PLUGIN_DIR / filename).is_file(), f"Arquivo ausente: {filename}"
    assert not (
        PLUGIN_DIR / "processing_provider" / "algorithms" / "test_copy_vector.py"
    ).exists()


def test_provider_registers_expected_algorithms() -> None:
    from geourban_ai.processing_provider.provider import GeoUrbanAIProvider

    provider = GeoUrbanAIProvider()
    provider.loadAlgorithms()
    ids = {alg.name() for alg in provider.algorithms()}
    assert ids == {
        "download_osm_roads",
        "tile_orthomosaic",
        "segment_tiles_ai",
        "generate_blocks_from_roads",
        "generate_parcels_in_blocks",
        "sync_supabase",
    }
