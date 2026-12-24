"""Testes do ambiente independente de IA (ai_engine)."""

from pathlib import Path
import sys

AI_ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(AI_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(AI_ENGINE_DIR))


def test_environment_info_reports_cuda() -> None:
    from inference_service import get_environment_info

    info = get_environment_info()
    assert info["status"] == "ok"
    assert info["cuda_available"] is True
    assert "3050" in (info["gpu_name"] or "")
