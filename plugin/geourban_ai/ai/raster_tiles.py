"""Recorte de ortomosaicos GeoTIFF em blocos (tiles) com sobreposição e metadados."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import numpy as np
from osgeo import gdal

from ..core.validation import validate_tile_params

gdal.UseExceptions()

ProgressCallback = Optional[Callable[[int, str], None]]
CancelCallback = Optional[Callable[[], bool]]


@dataclass
class TileInfo:
    """Metadados georreferenciados de um tile gerado."""

    tile_id: str
    row: int
    col: int
    x_off: int
    y_off: int
    width: int
    height: int
    min_x: float
    min_y: float
    max_x: float
    max_y: float
    file_path: str


def compute_tile_windows(
    raster_width: int,
    raster_height: int,
    tile_size: int,
    overlap: int,
) -> List[Tuple[int, int, int, int, int, int]]:
    """Calcula janelas (row, col, x_off, y_off, width, height) com overlap."""
    validate_tile_params(tile_size, overlap)
    if raster_width <= 0 or raster_height <= 0:
        raise ValueError("Dimensões do raster devem ser positivas.")

    stride = tile_size - overlap
    windows: List[Tuple[int, int, int, int, int, int]] = []

    y_offsets = list(range(0, raster_height, stride))
    x_offsets = list(range(0, raster_width, stride))

    for row, y_off in enumerate(y_offsets):
        height = min(tile_size, raster_height - y_off)
        if height <= 0:
            continue
        for col, x_off in enumerate(x_offsets):
            width = min(tile_size, raster_width - x_off)
            if width <= 0:
                continue
            windows.append((row, col, x_off, y_off, width, height))
            if x_off + width >= raster_width:
                break
        if y_off + height >= raster_height:
            break

    return windows


def _is_window_empty(
    dataset: gdal.Dataset,
    x_off: int,
    y_off: int,
    width: int,
    height: int,
) -> bool:
    """Verifica se uma janela contém apenas pixels sem dados ou fundo preto."""
    band1 = dataset.GetRasterBand(1)
    mask_band = band1.GetMaskBand()
    if mask_band is not None:
        mask_arr = mask_band.ReadAsArray(x_off, y_off, width, height)
        if mask_arr is not None and not np.any(mask_arr):
            return True

    nodata = band1.GetNoDataValue()
    arr = dataset.ReadAsArray(x_off, y_off, width, height)
    if arr is None:
        return True

    if nodata is not None:
        if np.isnan(nodata):
            return bool(np.all(np.isnan(arr)))
        return bool(np.all(arr == nodata))

    return bool(np.all(arr == 0))


def _window_bounds(
    geotransform: Tuple[float, float, float, float, float, float],
    x_off: int,
    y_off: int,
    width: int,
    height: int,
) -> Tuple[float, float, float, float]:
    """Calcula (min_x, min_y, max_x, max_y) a partir do GeoTransform GDAL."""
    gt0, gt1, gt2, gt3, gt4, gt5 = geotransform
    corners_x = []
    corners_y = []
    for px, py in (
        (x_off, y_off),
        (x_off + width, y_off),
        (x_off, y_off + height),
        (x_off + width, y_off + height),
    ):
        corners_x.append(gt0 + px * gt1 + py * gt2)
        corners_y.append(gt3 + px * gt4 + py * gt5)
    return min(corners_x), min(corners_y), max(corners_x), max(corners_y)


def slice_raster_to_tiles(
    raster_path: Path,
    output_dir: Path,
    tile_size: int = 1024,
    overlap: int = 128,
    skip_empty: bool = True,
    crs_authid: str = "",
    progress_callback: ProgressCallback = None,
    is_canceled_callback: CancelCallback = None,
) -> Tuple[List[TileInfo], Path]:
    """Recorta um raster GeoTIFF em tiles georreferenciados e grava manifesto JSON."""
    validate_tile_params(tile_size, overlap)
    output_dir.mkdir(parents=True, exist_ok=True)

    dataset = gdal.Open(str(raster_path), gdal.GA_ReadOnly)
    if dataset is None:
        raise RuntimeError(f"Não foi possível abrir o raster com GDAL: {raster_path}")

    try:
        raster_width = dataset.RasterXSize
        raster_height = dataset.RasterYSize
        geotransform = dataset.GetGeoTransform()
        projection_wkt = dataset.GetProjection()
        windows = compute_tile_windows(raster_width, raster_height, tile_size, overlap)

        tiles: List[TileInfo] = []
        total_windows = len(windows)
        skipped_count = 0

        for idx, (row, col, x_off, y_off, width, height) in enumerate(windows):
            if is_canceled_callback and is_canceled_callback():
                break

            if skip_empty and _is_window_empty(dataset, x_off, y_off, width, height):
                skipped_count += 1
            else:
                tile_id = f"tile_{len(tiles) + 1:04d}_r{row:03d}_c{col:03d}"
                tile_path = output_dir / f"{tile_id}.tif"

                translate_opts = gdal.TranslateOptions(
                    format="GTiff",
                    srcWin=[x_off, y_off, width, height],
                    creationOptions=["COMPRESS=LZW", "TILED=YES"],
                )
                out_ds = gdal.Translate(str(tile_path), dataset, options=translate_opts)
                if out_ds is None:
                    raise RuntimeError(f"Falha ao gravar tile: {tile_path}")
                out_ds.FlushCache()
                out_ds = None

                min_x, min_y, max_x, max_y = _window_bounds(
                    geotransform, x_off, y_off, width, height
                )
                tiles.append(
                    TileInfo(
                        tile_id=tile_id,
                        row=row,
                        col=col,
                        x_off=x_off,
                        y_off=y_off,
                        width=width,
                        height=height,
                        min_x=min_x,
                        min_y=min_y,
                        max_x=max_x,
                        max_y=max_y,
                        file_path=str(tile_path),
                    )
                )

            if progress_callback and total_windows > 0:
                percent = int(((idx + 1) / total_windows) * 100)
                progress_callback(
                    percent,
                    f"Processando janela {idx + 1}/{total_windows} "
                    f"(gerados: {len(tiles)}, ignorados: {skipped_count})",
                )

        manifest_path = output_dir / "tiles_manifest.json"
        manifest = {
            "source_raster": str(raster_path),
            "raster_width": raster_width,
            "raster_height": raster_height,
            "crs_authid": crs_authid,
            "projection_wkt": projection_wkt,
            "pixel_size_x": geotransform[1],
            "pixel_size_y": geotransform[5],
            "tile_size": tile_size,
            "overlap": overlap,
            "skip_empty": skip_empty,
            "total_tiles": len(tiles),
            "skipped_empty_tiles": skipped_count,
            "tiles": [asdict(tile) for tile in tiles],
        }
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return tiles, manifest_path
    finally:
        dataset = None
