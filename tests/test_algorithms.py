"""Testes dos algoritmos de validação e fatiamento de ortomosaicos."""

from pathlib import Path
import sys

PLUGIN_PARENT = Path(__file__).resolve().parent.parent / "plugin"
if str(PLUGIN_PARENT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_PARENT))


def test_compute_tile_windows_covers_full_raster() -> None:
    from geourban_ai.ai.raster_tiles import compute_tile_windows

    windows = compute_tile_windows(
        raster_width=300,
        raster_height=250,
        tile_size=128,
        overlap=28,
    )
    # stride = 100 -> x_offsets: 0, 100, 200 (widths 128, 128, 100)
    # y_offsets: 0, 100, 200 (heights 128, 128, 50) -> 3x3 = 9 janelas
    assert len(windows) == 9
    assert windows[0] == (0, 0, 0, 0, 128, 128)
    assert windows[-1] == (2, 2, 200, 200, 100, 50)
