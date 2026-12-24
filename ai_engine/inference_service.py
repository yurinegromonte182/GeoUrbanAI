"""Serviço independente de inferência de IA do GeoUrban AI (fora do QGIS).

Executa em `ai_engine/.venv` (Python 3.12 + PyTorch/CUDA + SAMGeo) e se comunica
com o plugin QGIS via CLI e arquivos georreferenciados (GeoTIFF / GeoPackage / GeoJSON).
"""

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULT_WEIGHTS_DIR = ENGINE_DIR / "weights"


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


def segment_tile(
    input_path: Path,
    mask_output: Path,
    vector_output: Path | None = None,
    model_type: str = "vit_b",
    checkpoint_dir: Path = DEFAULT_WEIGHTS_DIR,
    device: str = "auto",
    batch: bool = False,
    min_size: int = 100,
    simplify_tolerance: float | None = None,
) -> Dict[str, Any]:
    """Executa segmentação automática SAMGeo em um tile GeoTIFF e opcionalmente vetoriza."""
    if not input_path.is_file():
        raise FileNotFoundError(f"Tile de entrada não encontrado: {input_path}")

    import torch
    from samgeo import SamGeo

    resolved_device = (
        ("cuda" if torch.cuda.is_available() else "cpu")
        if device == "auto"
        else device
    )

    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    mask_output.parent.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    sam = SamGeo(
        model_type=model_type,
        automatic=True,
        device=resolved_device,
        checkpoint_dir=str(checkpoint_dir),
    )

    sam.generate(
        source=str(input_path),
        output=str(mask_output),
        foreground=True,
        batch=batch,
        erosion_kernel=(3, 3),
        unique=True,
        min_size=min_size,
    )

    vector_path_str = None
    if vector_output is not None:
        vector_output.parent.mkdir(parents=True, exist_ok=True)
        sam.tiff_to_vector(
            tiff_path=str(mask_output),
            output=str(vector_output),
            simplify_tolerance=simplify_tolerance,
        )
        vector_path_str = str(vector_output)

    elapsed = round(time.perf_counter() - started, 2)
    return {
        "status": "ok",
        "input": str(input_path),
        "mask_output": str(mask_output),
        "vector_output": vector_path_str,
        "model_type": model_type,
        "device": resolved_device,
        "elapsed_s": elapsed,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GeoUrban AI — Engine de Inferência")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("info", help="Verifica PyTorch, CUDA/GPU e SAMGeo.")

    seg = subparsers.add_parser(
        "segment-tile",
        help="Segmenta um recorte GeoTIFF com SAMGeo e opcionalmente vetoriza.",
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
    seg.add_argument(
        "--model-type",
        default="vit_b",
        choices=("vit_b", "vit_l", "vit_h"),
        help="Backbone SAM (padrão vit_b recomendado para 6 GB VRAM)",
    )
    seg.add_argument(
        "--checkpoint-dir",
        type=Path,
        default=DEFAULT_WEIGHTS_DIR,
        help="Pasta de cache dos pesos do modelo",
    )
    seg.add_argument(
        "--device",
        default="auto",
        choices=("auto", "cuda", "cpu"),
        help="Dispositivo de execução",
    )
    seg.add_argument(
        "--batch",
        action="store_true",
        help="Ativa modo em lotes internos do SAMGeo",
    )
    seg.add_argument(
        "--min-size",
        type=int,
        default=100,
        help="Área mínima em pixels para manter objetos segmentados",
    )
    seg.add_argument(
        "--simplify-tolerance",
        type=float,
        default=None,
        help="Tolerância de simplificação geométrica na vetorização",
    )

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
            checkpoint_dir=args.checkpoint_dir,
            device=args.device,
            batch=args.batch,
            min_size=args.min_size,
            simplify_tolerance=args.simplify_tolerance,
        )
    else:
        parser.error(f"Comando desconhecido: {args.command}")
        return 2

    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
