"""Serviço independente de inferência de IA do GeoUrban AI (fora do QGIS).

Executa em `ai_engine/.venv` (Python 3.12 + PyTorch/CUDA + SAMGeo) e se comunica
com o plugin QGIS via CLI, eventos JSON de progresso e arquivos georreferenciados.
"""

import argparse
import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULT_WEIGHTS_DIR = ENGINE_DIR / "weights"
VALID_MODES = ("quadra_lote", "logradouro", "geral")


def _emit_event(payload: Dict[str, Any]) -> None:
    """Imprime evento JSON por linha com flush imediato para leitura pelo QGIS."""
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def get_environment_info() -> Dict[str, Any]:
    """Coleta informações de saúde do ambiente de IA e GPU."""
    import samgeo
    import torch

    cuda_ok = bool(torch.cuda.is_available())
    gpu_name = torch.cuda.get_device_name(0) if cuda_ok else None
    vram_gb = (
        round(torch.cuda.get_device_properties(0).total_memory / (1024**3), 2)
        if cuda_ok
        else 0.0
    )
    return {
        "status": "ok",
        "python_version": sys.version.split()[0],
        "torch_version": torch.__version__,
        "cuda_available": cuda_ok,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "samgeo_version": getattr(samgeo, "__version__", "unknown"),
        "weights_dir": str(DEFAULT_WEIGHTS_DIR),
    }


def _area_m2_to_pixels(tile_path: Path, min_area_m2: float) -> int:
    """Converte área mínima em m² para pixels considerando o GSD real do tile."""
    if min_area_m2 <= 0:
        return 0
    import rasterio

    with rasterio.open(tile_path) as src:
        px = abs(src.transform.a)
        py = abs(src.transform.e)
        if src.crs and not src.crs.is_geographic and px > 0 and py > 0:
            pixel_area_m2 = px * py
            return max(10, int(math.floor(min_area_m2 / pixel_area_m2)))
    return max(10, int(min_area_m2))


def _enrich_and_merge_vectors(
    vector_files: List[tuple[str, Path]],
    output_path: Path,
    mode: str,
    min_area_m2: float = 0.0,
) -> int:
    """Consolida vetores dos tiles em um único arquivo com atributos cartográficos."""
    import geopandas as gpd
    import pandas as pd

    frames = []
    for tile_id, vec_path in vector_files:
        if not vec_path.is_file():
            continue
        gdf = gpd.read_file(vec_path)
        if gdf.empty:
            continue
        gdf = gdf[gdf.geometry.notnull() & ~gdf.geometry.is_empty].copy()
        if gdf.empty:
            continue
        gdf["tile_id"] = tile_id
        gdf["classe_alvo"] = mode
        frames.append(gdf)

    if not frames:
        empty_gdf = gpd.GeoDataFrame(
            {
                "tile_id": pd.Series(dtype="str"),
                "classe_alvo": pd.Series(dtype="str"),
                "area_m2": pd.Series(dtype="float64"),
                "perimetro_m": pd.Series(dtype="float64"),
                "compacidade": pd.Series(dtype="float64"),
            },
            geometry=[],
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        empty_gdf.to_file(output_path)
        return 0

    merged = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=frames[0].crs)
    if merged.crs and not merged.crs.is_geographic:
        areas = merged.geometry.area
        perims = merged.geometry.length
        merged["area_m2"] = areas.round(2)
        merged["perimetro_m"] = perims.round(2)
        merged["compacidade"] = (
            (4.0 * math.pi * areas) / (perims.pow(2).replace(0, float("nan")))
        ).fillna(0.0).round(4)

        if min_area_m2 > 0:
            merged = merged[merged["area_m2"] >= min_area_m2].copy()

        if mode == "logradouro":
            merged = merged[
                (merged["compacidade"] <= 0.45) & (merged["area_m2"] >= max(30.0, min_area_m2))
            ].copy()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_file(output_path)
    return int(len(merged))


def _resolve_input_tiles(input_path: Path, max_tiles: int = 0) -> List[tuple[str, Path]]:
    """Resolve lista de (tile_id, path) a partir de .tif, pasta ou tiles_manifest.json."""
    if not input_path.exists():
        raise FileNotFoundError(f"Entrada não encontrada: {input_path}")

    tiles: List[tuple[str, Path]] = []
    if input_path.is_file():
        if input_path.suffix.lower() == ".json":
            manifest = json.loads(input_path.read_text(encoding="utf-8"))
            for item in manifest.get("tiles", []):
                tile_file = Path(item["file_path"])
                if tile_file.is_file():
                    tiles.append((item["tile_id"], tile_file))
        else:
            tiles.append((input_path.stem, input_path))
    elif input_path.is_dir():
        manifest_file = input_path / "tiles_manifest.json"
        if manifest_file.is_file():
            return _resolve_input_tiles(manifest_file, max_tiles=max_tiles)
        for tif_file in sorted(input_path.glob("*.tif")):
            tiles.append((tif_file.stem, tif_file))

    if not tiles:
        raise ValueError(f"Nenhum tile GeoTIFF válido encontrado em: {input_path}")

    if max_tiles > 0:
        tiles = tiles[:max_tiles]
    return tiles


def segment_tile(
    input_path: Path,
    mask_output: Path,
    vector_output: Path | None = None,
    model_type: str = "vit_b",
    mode: str = "quadra_lote",
    checkpoint_dir: Path = DEFAULT_WEIGHTS_DIR,
    device: str = "auto",
    batch: bool = False,
    min_area_m2: float = 25.0,
    simplify_tolerance: float | None = 0.20,
) -> Dict[str, Any]:
    """Executa segmentação SAMGeo em um único tile GeoTIFF."""
    return segment_batch(
        input_path=input_path,
        output_dir=mask_output.parent,
        vector_output=vector_output,
        single_mask_output=mask_output,
        model_type=model_type,
        mode=mode,
        checkpoint_dir=checkpoint_dir,
        device=device,
        batch=batch,
        min_area_m2=min_area_m2,
        simplify_tolerance=simplify_tolerance,
        max_tiles=1,
    )


def segment_batch(
    input_path: Path,
    output_dir: Path,
    vector_output: Path | None = None,
    single_mask_output: Path | None = None,
    model_type: str = "vit_b",
    mode: str = "quadra_lote",
    checkpoint_dir: Path = DEFAULT_WEIGHTS_DIR,
    device: str = "auto",
    batch: bool = False,
    min_area_m2: float = 25.0,
    simplify_tolerance: float | None = 0.20,
    max_tiles: int = 0,
) -> Dict[str, Any]:
    """Carrega o modelo SAMGeo uma única vez e processa um ou mais tiles."""
    if mode not in VALID_MODES:
        raise ValueError(f"Modo inválido '{mode}'. Use um de: {VALID_MODES}")

    tiles = _resolve_input_tiles(input_path, max_tiles=max_tiles)

    import tempfile
    import rasterio
    import torch
    from samgeo import SamGeo

    max_dim = 2048
    if not batch:
        for _tile_id, tile_path in tiles:
            with rasterio.open(tile_path) as src:
                if src.width > max_dim or src.height > max_dim:
                    raise ValueError(
                        f"O arquivo '{tile_path.name}' tem {src.width}x{src.height} px "
                        f"(acima do limite de {max_dim}x{max_dim} px para a GPU). "
                        "Execute primeiro '01 — Recortar Ortomosaico em Tiles' e "
                        "selecione o arquivo 'tiles_manifest.json' gerado ou um tile individual."
                    )

    resolved_device = (
        ("cuda" if torch.cuda.is_available() else "cpu")
        if device == "auto"
        else device
    )

    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    _emit_event(
        {
            "event": "status",
            "message": (
                f"Carregando SAMGeo ({model_type}) em {resolved_device} | "
                f"Alvo: {mode} | Área mínima: {min_area_m2:.1f} m²"
            ),
        }
    )

    sam = SamGeo(
        model_type=model_type,
        automatic=True,
        device=resolved_device,
        checkpoint_dir=str(checkpoint_dir),
    )

    total = len(tiles)
    generated_masks: List[str] = []
    temp_vectors: List[tuple[str, Path]] = []

    with tempfile.TemporaryDirectory(prefix="geourban_ai_tmp_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        for idx, (tile_id, tile_path) in enumerate(tiles, start=1):
            mask_path = (
                single_mask_output
                if (single_mask_output is not None and total == 1)
                else (output_dir / f"{tile_id}_mask.tif")
            )
            mask_path.parent.mkdir(parents=True, exist_ok=True)

            min_size_px = _area_m2_to_pixels(tile_path, min_area_m2)
            sam.generate(
                source=str(tile_path),
                output=str(mask_path),
                foreground=True,
                batch=batch,
                erosion_kernel=(3, 3),
                unique=True,
                min_size=min_size_px,
            )
            generated_masks.append(str(mask_path))

            if vector_output is not None:
                tile_vec_path = tmp_dir / f"{tile_id}.gpkg"
                sam.tiff_to_vector(
                    tiff_path=str(mask_path),
                    output=str(tile_vec_path),
                    simplify_tolerance=simplify_tolerance,
                )
                temp_vectors.append((tile_id, tile_vec_path))

            _emit_event(
                {
                    "event": "progress",
                    "current": idx,
                    "total": total,
                    "percent": int((idx / total) * 100),
                    "tile_id": tile_id,
                }
            )

        feature_count = 0
        vector_path_str = None
        if vector_output is not None:
            feature_count = _enrich_and_merge_vectors(
                temp_vectors,
                vector_output,
                mode=mode,
                min_area_m2=min_area_m2,
            )
            vector_path_str = str(vector_output)

    elapsed = round(time.perf_counter() - started, 2)
    return {
        "event": "result",
        "status": "ok",
        "mode": mode,
        "model_type": model_type,
        "device": resolved_device,
        "tiles_processed": total,
        "mask_output": generated_masks[0] if total == 1 else str(output_dir),
        "vector_output": vector_path_str,
        "feature_count": feature_count,
        "elapsed_s": elapsed,
    }


def _add_common_seg_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mode",
        default="quadra_lote",
        choices=VALID_MODES,
        help="Alvo cartográfico: quadra_lote, logradouro ou geral",
    )
    parser.add_argument(
        "--model-type",
        default="vit_b",
        choices=("vit_b", "vit_l", "vit_h"),
        help="Backbone SAM (padrão vit_b recomendado para 6 GB VRAM)",
    )
    parser.add_argument(
        "--checkpoint-dir",
        type=Path,
        default=DEFAULT_WEIGHTS_DIR,
        help="Pasta de cache dos pesos do modelo",
    )
    parser.add_argument(
        "--device",
        default="auto",
        choices=("auto", "cuda", "cpu"),
        help="Dispositivo de execução",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="Ativa modo em lotes internos do SAMGeo",
    )
    parser.add_argument(
        "--min-area-m2",
        type=float,
        default=25.0,
        help="Área mínima do objeto em metros quadrados (convertida pelo GSD do tile)",
    )
    parser.add_argument(
        "--simplify-tolerance",
        type=float,
        default=0.20,
        help="Tolerância de simplificação geométrica na vetorização",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GeoUrban AI — Engine de Inferência")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("info", help="Verifica PyTorch, CUDA/GPU e SAMGeo.")

    seg = subparsers.add_parser(
        "segment-tile",
        help="Segmenta um único recorte GeoTIFF com SAMGeo.",
    )
    seg.add_argument("--input", required=True, type=Path, help="Caminho do tile .tif")
    seg.add_argument(
        "--mask-output",
        required=True,
        type=Path,
        help="Caminho da máscara GeoTIFF de saída",
    )
    seg.add_argument(
        "--vector-output",
        type=Path,
        default=None,
        help="Caminho vetorial de saída (.gpkg ou .geojson)",
    )
    _add_common_seg_args(seg)

    batch_cmd = subparsers.add_parser(
        "segment-batch",
        help="Segmenta um tile, pasta ou tiles_manifest.json carregando o modelo uma vez.",
    )
    batch_cmd.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Tile .tif, pasta de tiles ou arquivo tiles_manifest.json",
    )
    batch_cmd.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Pasta onde serão gravadas as máscaras .tif",
    )
    batch_cmd.add_argument(
        "--vector-output",
        required=True,
        type=Path,
        help="Arquivo vetorial consolidado (.gpkg)",
    )
    batch_cmd.add_argument(
        "--max-tiles",
        type=int,
        default=0,
        help="Limite máximo de tiles (0 = todos)",
    )
    _add_common_seg_args(batch_cmd)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "info":
        result = get_environment_info()
    elif args.command == "segment-tile":
        result = segment_tile(
            input_path=args.input,
            mask_output=args.mask_output,
            vector_output=args.vector_output,
            model_type=args.model_type,
            mode=args.mode,
            checkpoint_dir=args.checkpoint_dir,
            device=args.device,
            batch=args.batch,
            min_area_m2=args.min_area_m2,
            simplify_tolerance=args.simplify_tolerance,
        )
    elif args.command == "segment-batch":
        result = segment_batch(
            input_path=args.input,
            output_dir=args.output_dir,
            vector_output=args.vector_output,
            model_type=args.model_type,
            mode=args.mode,
            checkpoint_dir=args.checkpoint_dir,
            device=args.device,
            batch=args.batch,
            min_area_m2=args.min_area_m2,
            simplify_tolerance=args.simplify_tolerance,
            max_tiles=args.max_tiles,
        )
    else:
        parser.error(f"Comando desconhecido: {args.command}")
        return 2

    _emit_event(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
