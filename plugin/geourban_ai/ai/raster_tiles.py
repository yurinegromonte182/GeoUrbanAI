"""Recorte de ortomosaicos GeoTIFF em blocos (tiles) com sobreposição e GSD configurável."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import numpy as np
from osgeo import gdal, osr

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
    gsd_m: float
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
    src_pixel_x: Optional[float] = None,
    src_pixel_y: Optional[float] = None,
    target_gsd: float = 0.0,
) -> List[Tuple[int, int, int, int, int, int, int, int]]:
    """Calcula janelas (row, col, x_off, y_off, src_w, src_h, out_w, out_h)."""
    validate_tile_params(tile_size, overlap, target_gsd=target_gsd)
    if raster_width <= 0 or raster_height <= 0:
        raise ValueError("Dimensões do raster devem ser positivas.")

    if target_gsd > 0.0 and src_pixel_x and src_pixel_y:
        scale_x = target_gsd / abs(src_pixel_x)
        scale_y = target_gsd / abs(src_pixel_y)
    else:
        scale_x = 1.0
        scale_y = 1.0

    src_tile_w = max(1, int(round(tile_size * scale_x)))
    src_tile_h = max(1, int(round(tile_size * scale_y)))
    src_stride_x = max(1, int(round((tile_size - overlap) * scale_x)))
    src_stride_y = max(1, int(round((tile_size - overlap) * scale_y)))

    windows: List[Tuple[int, int, int, int, int, int, int, int]] = []
    y_offsets = list(range(0, raster_height, src_stride_y))
    x_offsets = list(range(0, raster_width, src_stride_x))

    for row, y_off in enumerate(y_offsets):
        src_h = min(src_tile_h, raster_height - y_off)
        if src_h <= 0:
            continue
        out_h = max(1, int(round(src_h / scale_y)))
        for col, x_off in enumerate(x_offsets):
            src_w = min(src_tile_w, raster_width - x_off)
            if src_w <= 0:
                continue
            out_w = max(1, int(round(src_w / scale_x)))
            windows.append((row, col, x_off, y_off, src_w, src_h, out_w, out_h))
            if x_off + src_w >= raster_width:
                break
        if y_off + src_h >= raster_height:
            break

    return windows


def _is_window_empty(
    dataset: gdal.Dataset,
    x_off: int,
    y_off: int,
    width: int,
    height: int,
) -> bool:
    """Verifica rapidamente se uma janela contém apenas sem dados ou fundo preto."""
    buf_w = min(width, 512)
    buf_h = min(height, 512)

    band1 = dataset.GetRasterBand(1)
    mask_band = band1.GetMaskBand()
    if mask_band is not None:
        mask_arr = mask_band.ReadAsArray(
            x_off, y_off, width, height, buf_xsize=buf_w, buf_ysize=buf_h
        )
        if mask_arr is not None and not np.any(mask_arr):
            return True

    nodata = band1.GetNoDataValue()
    arr = dataset.ReadAsArray(
        x_off, y_off, width, height, buf_xsize=buf_w, buf_ysize=buf_h
    )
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


def _resolve_crs_authid(projection_wkt: str, fallback: str) -> str:
    """Tenta identificar EPSG a partir do WKT caso o authid do QGIS venha vazio."""
    if fallback:
        return fallback
    if not projection_wkt:
        return ""
    srs = osr.SpatialReference()
    srs.ImportFromWkt(projection_wkt)
    srs.AutoIdentifyEPSG()
    auth_name = srs.GetAuthorityName(None)
    auth_code = srs.GetAuthorityCode(None)
    if auth_name and auth_code:
        return f"{auth_name}:{auth_code}"
    return ""


def slice_raster_to_tiles(
    raster_path: Path,
    output_dir: Path,
    tile_size: int = 1024,
    overlap: int = 128,
    target_gsd: float = 0.10,
    skip_empty: bool = True,
    crs_authid: str = "",
    progress_callback: ProgressCallback = None,
    is_canceled_callback: CancelCallback = None,
) -> Tuple[List[TileInfo], Path]:
    """Recorta um raster GeoTIFF em tiles georreferenciados e grava manifesto JSON."""
    validate_tile_params(tile_size, overlap, target_gsd=target_gsd)
    output_dir.mkdir(parents=True, exist_ok=True)

    dataset = gdal.Open(str(raster_path), gdal.GA_ReadOnly)
    if dataset is None:
        raise RuntimeError(f"Não foi possível abrir o raster com GDAL: {raster_path}")

    try:
        raster_width = dataset.RasterXSize
        raster_height = dataset.RasterYSize
        geotransform = dataset.GetGeoTransform()
        projection_wkt = dataset.GetProjection()
        resolved_crs = _resolve_crs_authid(projection_wkt, crs_authid)

        src_px = abs(geotransform[1])
        src_py = abs(geotransform[5])
        output_gsd = round(target_gsd if target_gsd > 0.0 else src_px, 4)

        windows = compute_tile_windows(
            raster_width=raster_width,
            raster_height=raster_height,
            tile_size=tile_size,
            overlap=overlap,
            src_pixel_x=src_px,
            src_pixel_y=src_py,
            target_gsd=target_gsd,
        )

        tiles: List[TileInfo] = []
        total_windows = len(windows)
        skipped_count = 0

        for idx, (row, col, x_off, y_off, src_w, src_h, out_w, out_h) in enumerate(
            windows
        ):
            if is_canceled_callback and is_canceled_callback():
                break

            if skip_empty and _is_window_empty(dataset, x_off, y_off, src_w, src_h):
                skipped_count += 1
            else:
                tile_id = f"tile_{len(tiles) + 1:04d}_r{row:03d}_c{col:03d}"
                tile_path = output_dir / f"{tile_id}.tif"

                translate_kwargs = {
                    "format": "GTiff",
                    "srcWin": [x_off, y_off, src_w, src_h],
                    "creationOptions": ["COMPRESS=LZW", "TILED=YES"],
                }
                if out_w != src_w or out_h != src_h:
                    translate_kwargs["width"] = out_w
                    translate_kwargs["height"] = out_h
                    translate_kwargs["resampleAlg"] = "bilinear"

                out_ds = gdal.Translate(
                    str(tile_path),
                    dataset,
                    options=gdal.TranslateOptions(**translate_kwargs),
                )
                if out_ds is None:
                    raise RuntimeError(f"Falha ao gravar tile: {tile_path}")
                out_ds.FlushCache()
                out_ds = None

                min_x, min_y, max_x, max_y = _window_bounds(
                    geotransform, x_off, y_off, src_w, src_h
                )
                tiles.append(
                    TileInfo(
                        tile_id=tile_id,
                        row=row,
                        col=col,
                        x_off=x_off,
                        y_off=y_off,
                        width=out_w,
                        height=out_h,
                        gsd_m=output_gsd,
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
            "crs_authid": resolved_crs,
            "projection_wkt": projection_wkt,
            "source_pixel_size_x": geotransform[1],
            "source_pixel_size_y": geotransform[5],
            "target_gsd_m": output_gsd,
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
