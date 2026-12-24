"""Validações de CRS, camadas de entrada e parâmetros de processamento."""

from pathlib import Path
from typing import Iterable, Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsRasterLayer,
    QgsVectorLayer,
)


class ValidationError(ValueError):
    """Erro de validação com mensagem amigável para o usuário."""


def validate_crs_defined(
    crs: Optional[QgsCoordinateReferenceSystem],
    label: str = "Camada",
) -> None:
    """Garante que a camada possui um CRS válido definido."""
    if crs is None or not crs.isValid():
        raise ValidationError(
            f"{label} não possui um Sistema de Referência Espacial (CRS) válido."
        )


def validate_projected_crs(
    crs: Optional[QgsCoordinateReferenceSystem],
    label: str = "Camada",
) -> None:
    """Garante que o CRS é projetado (unidades métricas, ex.: SIRGAS 2000 / UTM)."""
    validate_crs_defined(crs, label=label)
    if crs.isGeographic():
        raise ValidationError(
            f"{label} está em CRS geográfico ({crs.authid()}). "
            "Reprojete para um CRS projetado em metros (ex.: SIRGAS 2000 / UTM) "
            "antes de executar este processamento."
        )


def validate_raster_layer(
    layer: Optional[QgsRasterLayer],
    require_projected: bool = True,
) -> Path:
    """Valida camada raster local e retorna o caminho do arquivo no disco."""
    if layer is None or not layer.isValid():
        raise ValidationError("A camada raster selecionada é inválida ou não está carregada.")

    if require_projected:
        validate_projected_crs(layer.crs(), label=f"Ortomosaico '{layer.name()}'")
    else:
        validate_crs_defined(layer.crs(), label=f"Ortomosaico '{layer.name()}'")

    source = layer.source().split("|", 1)[0]
    raster_path = Path(source)
    if not raster_path.is_file():
        raise ValidationError(
            f"O arquivo raster não foi encontrado localmente: '{source}'. "
            "Somente arquivos locais (ex.: GeoTIFF) são suportados nesta etapa."
        )

    return raster_path


def validate_vector_layer(
    layer: Optional[QgsVectorLayer],
    required_fields: Iterable[str] = (),
    require_projected: bool = False,
) -> None:
    """Valida camada vetorial, CRS e presença de atributos obrigatórios."""
    if layer is None or not layer.isValid():
        raise ValidationError("A camada vetorial selecionada é inválida.")

    if require_projected:
        validate_projected_crs(layer.crs(), label=f"Camada '{layer.name()}'")
    else:
        validate_crs_defined(layer.crs(), label=f"Camada '{layer.name()}'")

    existing = {field.name() for field in layer.fields()}
    missing = [name for name in required_fields if name not in existing]
    if missing:
        raise ValidationError(
            f"A camada '{layer.name()}' não possui os campos obrigatórios: "
            f"{', '.join(missing)}."
        )


def validate_tile_params(
    tile_size: int,
    overlap: int,
    target_gsd: float = 0.0,
) -> None:
    """Valida dimensões de fatiamento, sobreposição e GSD alvo."""
    if tile_size < 64:
        raise ValidationError("O tamanho do tile deve ser de pelo menos 64 pixels.")
    if overlap < 0:
        raise ValidationError("A sobreposição (overlap) não pode ser negativa.")
    if overlap >= tile_size:
        raise ValidationError(
            "A sobreposição (overlap) deve ser menor que o tamanho do tile."
        )
    if target_gsd < 0:
        raise ValidationError("O GSD alvo (m/px) não pode ser negativo.")
