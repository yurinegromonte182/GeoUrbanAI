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
    # stride = 100 -> x_offsets: 0, 100, 200; y_offsets: 0, 100, 200 -> 3x3 = 9 janelas
    assert len(windows) == 9
    assert windows[0] == (0, 0, 0, 0, 128, 128, 128, 128)
    assert windows[-1] == (2, 2, 200, 200, 100, 50, 100, 50)


def test_compute_tile_windows_with_target_gsd_resampling() -> None:
    from geourban_ai.ai.raster_tiles import compute_tile_windows

    windows = compute_tile_windows(
        raster_width=4000,
        raster_height=4000,
        tile_size=1000,
        overlap=0,
        src_pixel_x=0.05,
        src_pixel_y=0.05,
        target_gsd=0.10,
    )
    # scale=2 -> 2000x2000 pixels fonte viram 1000x1000 pixels saída -> 2x2 = 4 tiles
    assert len(windows) == 4
    assert windows[0] == (0, 0, 0, 0, 2000, 2000, 1000, 1000)
