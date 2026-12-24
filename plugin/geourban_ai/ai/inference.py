"""Cliente de inferência que comunica o plugin QGIS ao ambiente ai_engine/.venv."""

import json
import os
from pathlib import Path
import subprocess
from typing import Any, Callable, Dict, List, Optional

from ..core.config import (
    EXTRACTION_MODES,
    INFERENCE_SERVICE_PATH,
    get_ai_engine_python,
)

ProgressCallback = Optional[Callable[[int, str], None]]
CancelCallback = Optional[Callable[[], bool]]


class InferenceError(RuntimeError):
    """Erro retornado durante a execução do motor independente de IA."""


def _subprocess_flags() -> int:
    """Evita abertura de janela de console preta no Windows."""
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _build_clean_env(python_exe: Path) -> Dict[str, str]:
    """Isola o ambiente do ai_engine removendo variáveis e DLLs do Python/GDAL do QGIS."""
    env = os.environ.copy()
    for var in (
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONNOUSERSITE",
        "QGIS_PREFIX_PATH",
        "QT_PLUGIN_PATH",
        "GDAL_DATA",
        "GDAL_DRIVER_PATH",
        "PROJ_LIB",
        "PROJ_DATA",
        "OSGEO4W_ROOT",
    ):
        env.pop(var, None)

    venv_scripts = str(python_exe.parent)
    venv_root = str(python_exe.parent.parent)
    clean_path_parts = [venv_scripts] + [
        part
        for part in env.get("PATH", "").split(os.pathsep)
        if part and "qgis" not in part.lower() and "osgeo4w" not in part.lower()
    ]
    env["PATH"] = os.pathsep.join(clean_path_parts)
    env["VIRTUAL_ENV"] = venv_root
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def validate_ai_engine_paths() -> tuple[Path, Path]:
    """Confirma que o Python isolado (.venv) e o inference_service.py existem."""
    python_exe = get_ai_engine_python()
    if not python_exe.is_file():
        raise InferenceError(
            f"Ambiente Python de IA não encontrado em: '{python_exe}'. "
            "Crie o ai_engine/.venv antes de executar."
        )
    if not INFERENCE_SERVICE_PATH.is_file():
        raise InferenceError(
            f"Serviço de inferência não encontrado em: '{INFERENCE_SERVICE_PATH}'."
        )
    return python_exe, INFERENCE_SERVICE_PATH


def check_ai_engine(timeout_s: int = 30) -> Dict[str, Any]:
    """Consulta saúde, PyTorch, CUDA e versão do SAMGeo no ai_engine."""
    python_exe, service_path = validate_ai_engine_paths()
    proc = subprocess.run(
        [str(python_exe), str(service_path), "info"],
        env=_build_clean_env(python_exe),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        creationflags=_subprocess_flags(),
    )
    if proc.returncode != 0:
        raise InferenceError(
            f"Falha ao consultar ai_engine (código {proc.returncode}): {proc.stderr.strip()}"
        )
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise InferenceError(f"Saída inesperada do ai_engine: {proc.stdout.strip()}")


def run_segmentation_batch(
    input_path: Path,
    masks_output_dir: Path,
    vector_output_path: Path,
    mode: str = "quadra_lote",
    model_type: str = "vit_b",
    min_area_m2: float = 25.0,
    simplify_tolerance: float = 0.20,
    max_tiles: int = 3,
    device: str = "auto",
    progress_callback: ProgressCallback = None,
    is_canceled_callback: CancelCallback = None,
) -> Dict[str, Any]:
    """Executa segmentação SAMGeo via subprocesso isolado com progresso em tempo real."""
    if mode not in EXTRACTION_MODES:
        raise InferenceError(
            f"Modo inválido '{mode}'. Opções válidas: {EXTRACTION_MODES}"
        )

    python_exe, service_path = validate_ai_engine_paths()

    cmd: List[str] = [
        str(python_exe),
        str(service_path),
        "segment-batch",
        "--input",
        str(input_path),
        "--output-dir",
        str(masks_output_dir),
        "--vector-output",
        str(vector_output_path),
        "--mode",
        mode,
        "--model-type",
        model_type,
        "--min-area-m2",
        str(min_area_m2),
        "--simplify-tolerance",
        str(simplify_tolerance),
        "--max-tiles",
        str(max_tiles),
        "--device",
        device,
    ]

    proc = subprocess.Popen(
        cmd,
        env=_build_clean_env(python_exe),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=_subprocess_flags(),
    )

    last_result: Optional[Dict[str, Any]] = None
    raw_lines: List[str] = []

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if is_canceled_callback and is_canceled_callback():
                proc.terminate()
                raise InferenceError("Processamento de IA cancelado pelo usuário.")

            line = raw_line.strip()
            if not line:
                continue
            raw_lines.append(line)

            if line.startswith("{"):
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue

                ev_type = event.get("event")
                if ev_type == "status" and progress_callback:
                    progress_callback(0, event.get("message", ""))
                elif ev_type == "progress" and progress_callback:
                    progress_callback(
                        int(event.get("percent", 0)),
                        f"Tile {event.get('current')}/{event.get('total')}: "
                        f"{event.get('tile_id')}",
                    )
                elif ev_type == "result":
                    last_result = event

        return_code = proc.wait()
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.poll() is None:
            proc.terminate()

    if return_code != 0:
        tail = "\n".join(raw_lines[-15:])
        raise InferenceError(
            f"O motor de IA falhou (código {return_code}). Últimas mensagens:\n{tail}"
        )

    if last_result is None:
        raise InferenceError(
            "O motor de IA terminou sem retornar o resumo estruturado da execução."
        )

    return last_result
