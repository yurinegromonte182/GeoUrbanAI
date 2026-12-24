"""Serialização de feições PyQGIS para registros compatíveis com Supabase/PostGIS."""

from typing import Any, Dict, List, Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
)

from ..algorithms.geometry import ensure_valid_geometry
from ..algorithms.roads import _detect_first_field
from ..core.validation import ValidationError, validate_vector_layer

TARGET_SUPABASE_TABLES = ("lotes", "quadras", "logradouros", "curvas_nivel", "drenagem")


def _clean_value(value: Any) -> Any:
    """Converte QVariant/nulos do PyQGIS para tipos JSON nativos."""
    if value is None:
        return None
    if hasattr(value, "isNull") and value.isNull():
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _feature_code(
    feat: Any,
    table_name: str,
    code_field: Optional[str],
    seq_idx: int,
) -> str:
    """Garante código cadastral determinístico e não vazio para upsert."""
    if code_field:
        raw = _clean_value(feat[code_field])
        if raw not in (None, ""):
            return str(raw).strip()
    prefix = {
        "lotes": "L",
        "quadras": "Q",
        "logradouros": "R",
        "curvas_nivel": "CN",
        "drenagem": "DR",
    }.get(table_name, "F")
    return f"{prefix}{seq_idx:05d}"


def layer_to_supabase_records(
    layer: QgsVectorLayer,
    table_name: str,
    municipio_id: int,
    code_field: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Converte camada PyQGIS para lista de registros com geom EWKT EPSG:4326."""
    if table_name not in TARGET_SUPABASE_TABLES:
        raise ValidationError(
            f"Tabela '{table_name}' inválida. Use uma de: {TARGET_SUPABASE_TABLES}"
        )
    if municipio_id <= 0:
        raise ValidationError("O ID do município (municipio_id) deve ser positivo.")

    validate_vector_layer(layer, require_projected=False)

    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    transform = (
        QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance())
        if layer.crs() != wgs84
        else None
    )

    resolved_code_field = _detect_first_field(
        layer,
        ("codigo", "cod_lote", "quadra_id", "logradouro_id", "logradouro", "ID", "fid"),
        explicit=code_field,
    )

    field_names = [f.name() for f in layer.fields()]
    records: List[Dict[str, Any]] = []

    for idx, feat in enumerate(layer.getFeatures(), start=1):
        geom = ensure_valid_geometry(feat.geometry())
        if geom is None or geom.isEmpty():
            continue

        geom_4326 = QgsGeometry(geom)
        if transform is not None:
            geom_4326.transform(transform)

        # PostGIS espera geometrias 2D (geometry(Geometry, 4326)) — remove Z/M se existir (ex.: curvas 3D).
        abs_geom = geom_4326.constGet().clone()
        abs_geom.dropZValue()
        abs_geom.dropMValue()
        geom_4326 = QgsGeometry(abs_geom)

        attrs = {name: _clean_value(feat[name]) for name in field_names}
        codigo = _feature_code(feat, table_name, resolved_code_field, idx)

        row: Dict[str, Any] = {
            "municipio_id": int(municipio_id),
            "codigo": codigo,
            "atributos": attrs,
            "geom": f"SRID=4326;{geom_4326.asWkt(precision=6)}",
        }

        if table_name == "lotes":
            row.update(
                {
                    "quadra_cod": attrs.get("quadra_cod") or "",
                    "logradouro": attrs.get("logradouro") or "",
                    "origem": attrs.get("origem") or "",
                    "area_m2": attrs.get("area_m2"),
                    "perimetro_m": attrs.get("perimetro_m") or attrs.get("perimetro_"),
                    "testada_est_m": attrs.get("testada_est_m") or attrs.get("testada_es"),
                }
            )
        elif table_name == "quadras":
            row.update(
                {
                    "area_m2": attrs.get("area_m2"),
                    "perimetro_m": attrs.get("perimetro_m") or attrs.get("perimetro_"),
                }
            )
        elif table_name == "logradouros":
            row.update(
                {
                    "nome": attrs.get("nome") or "",
                    "tipo_via": attrs.get("tipo_via") or "",
                    "largura_m": attrs.get("largura_m"),
                    "extensao_m": attrs.get("extensao_m"),
                    "area_m2": attrs.get("area_m2"),
                    "osm_ids": attrs.get("osm_ids") or "",
                }
            )
        elif table_name == "curvas_nivel":
            row.update({"elev": attrs.get("ELEV") or attrs.get("elev")})
        elif table_name == "drenagem":
            row.update(
                {
                    "stream_typ": attrs.get("stream_typ") or "",
                    "network": attrs.get("network") or "",
                }
            )

        records.append(row)

    if not records:
        raise ValidationError("Nenhuma feição geométrica válida encontrada para enviar.")

    return records
