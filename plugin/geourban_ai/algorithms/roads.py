"""Algoritmos puros de preparação de logradouros, download OSM e caixa viária."""

import json
from typing import Any, Dict, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import processing
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant

from ..core.validation import (
    ValidationError,
    validate_crs_defined,
    validate_projected_crs,
    validate_vector_layer,
)
from .geometry import fix_layer_geometries, snap_layer

OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)

EXCLUDED_HIGHWAYS = {
    "footway",
    "steps",
    "path",
    "cycleway",
    "pedestrian",
    "bridleway",
    "corridor",
    "proposed",
    "construction",
}

HIGHWAY_DEFAULT_WIDTHS_M = {
    "motorway": 14.0,
    "trunk": 12.0,
    "primary": 12.0,
    "secondary": 10.0,
    "tertiary": 9.0,
    "residential": 8.0,
    "unclassified": 8.0,
    "living_street": 6.0,
    "service": 6.0,
    "track": 6.0,
}


def extent_to_wgs84_bbox(
    extent: QgsRectangle,
    source_crs: QgsCoordinateReferenceSystem,
) -> Tuple[float, float, float, float]:
    """Converte uma extensão (QgsRectangle) para (south, west, north, east) em EPSG:4326."""
    validate_crs_defined(source_crs, label="Extensão de consulta")
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    if source_crs != wgs84:
        transform = QgsCoordinateTransform(
            source_crs, wgs84, QgsProject.instance()
        )
        rect_4326 = transform.transformBoundingBox(extent)
    else:
        rect_4326 = extent

    return (
        rect_4326.yMinimum(),
        rect_4326.xMinimum(),
        rect_4326.yMaximum(),
        rect_4326.xMaximum(),
    )


def build_overpass_highway_query(
    bbox: Tuple[float, float, float, float],
    include_service: bool = True,
    timeout_s: int = 60,
) -> str:
    """Constrói consulta Overpass QL para eixos viários (way['highway'])."""
    south, west, north, east = bbox
    excluded = set(EXCLUDED_HIGHWAYS)
    if not include_service:
        excluded.update({"service", "track"})
    excluded_pattern = "|".join(sorted(excluded))
    return (
        f"[out:json][timeout:{int(timeout_s)}];"
        f"("
        f'way["highway"]["highway"!~"^({excluded_pattern})$"]'
        f"({south:.6f},{west:.6f},{north:.6f},{east:.6f});"
        f");"
        f"out body geom;"
    )


def _estimate_road_width_m(tags: Dict[str, Any], default_width_m: float = 8.0) -> float:
    """Estima largura da via a partir da tag 'width' ou da classe 'highway'."""
    raw_width = tags.get("width")
    if raw_width is not None:
        cleaned = str(raw_width).replace("m", "").replace(",", ".").strip()
        try:
            val = float(cleaned)
            if 2.0 <= val <= 60.0:
                return round(val, 2)
        except ValueError:
            pass
    highway_type = str(tags.get("highway", "")).strip()
    return HIGHWAY_DEFAULT_WIDTHS_M.get(highway_type, default_width_m)


def overpass_json_to_road_layer(
    data: Dict[str, Any],
    target_crs: QgsCoordinateReferenceSystem,
) -> QgsVectorLayer:
    """Converte resposta JSON do Overpass (out geom) em camada vetorial de linhas."""
    validate_crs_defined(target_crs, label="CRS de saída")
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    transform = (
        QgsCoordinateTransform(wgs84, target_crs, QgsProject.instance())
        if target_crs != wgs84
        else None
    )

    layer = QgsVectorLayer("LineString", "logradouros_osm", "memory")
    layer.setCrs(target_crs)
    provider = layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("osm_id", QVariant.LongLong),
            QgsField("nome", QVariant.String),
            QgsField("tipo_via", QVariant.String),
            QgsField("largura_est_m", QVariant.Double),
        ]
    )
    layer.updateFields()

    features = []
    for element in data.get("elements", []):
        if element.get("type") != "way":
            continue
        raw_geom = element.get("geometry") or []
        if len(raw_geom) < 2:
            continue

        points = []
        for node in raw_geom:
            pt = QgsPointXY(float(node["lon"]), float(node["lat"]))
            if transform is not None:
                pt = transform.transform(pt)
            points.append(pt)

        geom = QgsGeometry.fromPolylineXY(points)
        if geom is None or geom.isEmpty():
            continue

        tags = element.get("tags") or {}
        nome = str(tags.get("name") or tags.get("alt_name") or "").strip()
        tipo_via = str(tags.get("highway") or "").strip()
        largura_est = _estimate_road_width_m(tags)

        feat = QgsFeature(layer.fields())
        feat.setGeometry(geom)
        feat.setAttributes([int(element["id"]), nome, tipo_via, largura_est])
        features.append(feat)

    if features:
        provider.addFeatures(features)
    layer.updateExtents()
    return layer


def fetch_osm_roads(
    extent: QgsRectangle,
    source_crs: QgsCoordinateReferenceSystem,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    include_service: bool = True,
    timeout_s: int = 60,
) -> QgsVectorLayer:
    """Baixa eixos de logradouros do OpenStreetMap via Overpass API."""
    bbox = extent_to_wgs84_bbox(extent, source_crs)
    query = build_overpass_highway_query(
        bbox, include_service=include_service, timeout_s=timeout_s
    )
    payload = urlencode({"data": query}).encode("utf-8")

    last_error = None
    data = None
    for endpoint in OVERPASS_ENDPOINTS:
        req = Request(
            endpoint,
            data=payload,
            headers={"User-Agent": "GeoUrbanAI-QGIS-Plugin/0.1"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=timeout_s + 10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc

    if data is None:
        raise ValidationError(
            f"Não foi possível baixar os eixos do Overpass/OSM: {last_error}"
        )

    resolved_target = target_crs if (target_crs and target_crs.isValid()) else source_crs
    return overpass_json_to_road_layer(data, target_crs=resolved_target)


def reproject_vector_layer(
    layer: QgsVectorLayer,
    target_crs: QgsCoordinateReferenceSystem,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Reprojeta camada vetorial caso o CRS seja diferente do CRS alvo."""
    if layer.crs() == target_crs:
        return layer
    result = processing.run(
        "native:reprojectlayer",
        {"INPUT": layer, "TARGET_CRS": target_crs, "OUTPUT": "memory:"},
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    out = result["OUTPUT"]
    if isinstance(out, str) and context is not None:
        return context.getMapLayer(out)
    return out


def prepare_road_centerlines(
    roads_layer: QgsVectorLayer,
    snap_tolerance_m: float = 1.5,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Valida, reprojeta (se necessário), corrige e fecha pequenas lacunas nos eixos."""
    validate_vector_layer(roads_layer, require_projected=target_crs is None)

    working = roads_layer
    if target_crs is not None:
        validate_projected_crs(target_crs, label="CRS de processamento")
        working = reproject_vector_layer(
            working, target_crs, context=context, feedback=feedback
        )
    else:
        validate_projected_crs(working.crs(), label=f"Logradouros '{working.name()}'")

    fixed = fix_layer_geometries(working, context=context, feedback=feedback)
    if snap_tolerance_m > 0:
        return snap_layer(
            fixed,
            fixed,
            tolerance_m=snap_tolerance_m,
            context=context,
            feedback=feedback,
        )
    return fixed


def _resolve_half_width(
    feature: QgsFeature,
    width_field: Optional[str],
    default_width_m: float,
) -> float:
    """Resolve metade da largura da via em metros (buffer por lado)."""
    if width_field:
        raw = feature[width_field]
        if raw is not None:
            try:
                val = float(raw)
                if val > 0.5:
                    return val / 2.0
            except (TypeError, ValueError):
                pass
    return default_width_m / 2.0


def _detect_first_field(
    layer: QgsVectorLayer,
    candidates: Tuple[str, ...],
    explicit: Optional[str] = None,
) -> Optional[str]:
    """Retorna o nome do campo explícito ou o primeiro existente entre os candidatos."""
    existing = {f.name() for f in layer.fields()}
    if explicit:
        if explicit not in existing:
            raise ValidationError(
                f"Campo '{explicit}' não encontrado na camada '{layer.name()}'."
            )
        return explicit
    lower_map = {name.lower(): name for name in existing}
    for candidate in candidates:
        if candidate in existing:
            return candidate
        if candidate.lower() in lower_map:
            return lower_map[candidate.lower()]
    return None


def build_road_layers(
    roads_layer: QgsVectorLayer,
    default_width_m: float = 10.0,
    width_field: Optional[str] = None,
    name_field: Optional[str] = None,
    snap_tolerance_m: float = 1.5,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> Tuple[QgsVectorLayer, QgsVectorLayer]:
    """Gera (logradouros_por_rua, mascara_viaria_dissolvida) preservando nomes OSM."""
    if default_width_m <= 0:
        raise ValidationError("A largura padrão da via deve ser maior que zero.")

    prepared_roads = prepare_road_centerlines(
        roads_layer=roads_layer,
        snap_tolerance_m=snap_tolerance_m,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )

    if width_field and width_field not in {f.name() for f in prepared_roads.fields()}:
        raise ValidationError(
            f"Campo de largura '{width_field}' não encontrado na camada de logradouros."
        )

    resolved_name_field = _detect_first_field(
        prepared_roads,
        ("nome", "name", "nm_logra", "logradouro", "rua"),
        explicit=name_field,
    )
    resolved_type_field = _detect_first_field(
        prepared_roads,
        ("tipo_via", "highway", "tipo"),
    )
    resolved_id_field = _detect_first_field(
        prepared_roads,
        ("osm_id", "id"),
    )

    grouped: Dict[str, Dict[str, Any]] = {}
    all_poly_geoms = []

    for idx, feat in enumerate(prepared_roads.getFeatures(), start=1):
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        half_w = _resolve_half_width(feat, width_field, default_width_m)
        poly_geom = geom.buffer(half_w, 8)
        if poly_geom is None or poly_geom.isEmpty():
            continue

        all_poly_geoms.append(poly_geom)

        raw_name = feat[resolved_name_field] if resolved_name_field else None
        nome = str(raw_name).strip() if raw_name not in (None, "") else ""
        if nome.lower() in ("null", "none"):
            nome = ""

        raw_type = feat[resolved_type_field] if resolved_type_field else None
        tipo_via = str(raw_type).strip() if raw_type not in (None, "") else ""
        if tipo_via.lower() in ("null", "none"):
            tipo_via = ""

        raw_osm_id = feat[resolved_id_field] if resolved_id_field else None
        osm_id = str(raw_osm_id).strip() if raw_osm_id not in (None, "") else ""

        group_key = f"NAME::{nome.casefold()}" if nome else f"SEG::{idx}"
        if group_key not in grouped:
            grouped[group_key] = {
                "nome": nome,
                "tipo_via": tipo_via,
                "widths": [round(half_w * 2.0, 2)],
                "extensao_m": geom.length(),
                "osm_ids": [osm_id] if osm_id else [],
                "geoms": [poly_geom],
            }
        else:
            entry = grouped[group_key]
            entry["widths"].append(round(half_w * 2.0, 2))
            entry["extensao_m"] += geom.length()
            if not entry["tipo_via"] and tipo_via:
                entry["tipo_via"] = tipo_via
            if osm_id and osm_id not in entry["osm_ids"]:
                entry["osm_ids"].append(osm_id)
            entry["geoms"].append(poly_geom)

    if not all_poly_geoms:
        raise ValidationError(
            "Nenhuma geometria válida encontrada na camada de logradouros."
        )

    streets_layer = QgsVectorLayer("Polygon", "logradouros", "memory")
    streets_layer.setCrs(prepared_roads.crs())
    streets_provider = streets_layer.dataProvider()
    streets_provider.addAttributes(
        [
            QgsField("logradouro_id", QVariant.Int),
            QgsField("nome", QVariant.String),
            QgsField("tipo_via", QVariant.String),
            QgsField("largura_m", QVariant.Double),
            QgsField("extensao_m", QVariant.Double),
            QgsField("area_m2", QVariant.Double),
            QgsField("osm_ids", QVariant.String),
        ]
    )
    streets_layer.updateFields()

    street_features = []
    # Ordena com ruas nomeadas primeiro (alfabética) e depois trechos sem nome
    ordered_entries = sorted(
        grouped.values(),
        key=lambda e: (0 if e["nome"] else 1, e["nome"].casefold()),
    )
    for lid, entry in enumerate(ordered_entries, start=1):
        geoms = entry["geoms"]
        merged_geom = geoms[0] if len(geoms) == 1 else QgsGeometry.unaryUnion(geoms)
        if merged_geom is None or merged_geom.isEmpty():
            continue
        if not merged_geom.isGeosValid():
            merged_geom = merged_geom.makeValid()
        avg_width = round(sum(entry["widths"]) / len(entry["widths"]), 2)
        out_feat = QgsFeature(streets_layer.fields())
        out_feat.setGeometry(merged_geom)
        out_feat.setAttributes(
            [
                lid,
                entry["nome"],
                entry["tipo_via"],
                avg_width,
                round(entry["extensao_m"], 2),
                round(merged_geom.area(), 2),
                ",".join(entry["osm_ids"])[:250],
            ]
        )
        street_features.append(out_feat)

    streets_provider.addFeatures(street_features)
    streets_layer.updateExtents()

    mask_geom = (
        all_poly_geoms[0]
        if len(all_poly_geoms) == 1
        else QgsGeometry.unaryUnion(all_poly_geoms)
    )
    if not mask_geom.isGeosValid():
        mask_geom = mask_geom.makeValid()

    mask_layer = QgsVectorLayer("Polygon", "road_mask", "memory")
    mask_layer.setCrs(prepared_roads.crs())
    mask_feat = QgsFeature()
    mask_feat.setGeometry(mask_geom)
    mask_layer.dataProvider().addFeatures([mask_feat])
    mask_layer.updateExtents()

    return streets_layer, mask_layer


def build_road_corridor(
    roads_layer: QgsVectorLayer,
    default_width_m: float = 10.0,
    width_field: Optional[str] = None,
    name_field: Optional[str] = None,
    snap_tolerance_m: float = 1.5,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Gera a camada de logradouros poligonizados com uma feição por rua."""
    streets_layer, _mask_layer = build_road_layers(
        roads_layer=roads_layer,
        default_width_m=default_width_m,
        width_field=width_field,
        name_field=name_field,
        snap_tolerance_m=snap_tolerance_m,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )
    return streets_layer
