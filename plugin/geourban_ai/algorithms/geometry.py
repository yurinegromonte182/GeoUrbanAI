"""Validação topológica, correção de geometrias e limpeza de polígonos residuais."""

from typing import Optional

import processing
from qgis.core import (
    QgsFeature,
    QgsFields,
    QgsGeometry,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsVectorLayer,
    QgsWkbTypes,
)


def fix_layer_geometries(
    layer: QgsVectorLayer,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Corrige geometrias inválidas usando native:fixgeometries."""
    result = processing.run(
        "native:fixgeometries",
        {"INPUT": layer, "OUTPUT": "memory:"},
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    out = result["OUTPUT"]
    if isinstance(out, str) and context is not None:
        return context.getMapLayer(out)
    return out


def multipart_to_singleparts(
    layer: QgsVectorLayer,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Separa polígonos multiparte em feições individuais."""
    result = processing.run(
        "native:multiparttosingleparts",
        {"INPUT": layer, "OUTPUT": "memory:"},
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    out = result["OUTPUT"]
    if isinstance(out, str) and context is not None:
        return context.getMapLayer(out)
    return out


def snap_layer(
    layer: QgsVectorLayer,
    reference_layer: QgsVectorLayer,
    tolerance_m: float,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Ajusta vértices próximos (snap) para fechar pequenas lacunas em cruzamentos."""
    if tolerance_m <= 0:
        return layer
    result = processing.run(
        "native:snapgeometries",
        {
            "INPUT": layer,
            "REFERENCE_LAYER": reference_layer,
            "TOLERANCE": tolerance_m,
            "BEHAVIOR": 0,  # Prefer aligning nodes, insert extra vertices where required
            "OUTPUT": "memory:",
        },
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    out = result["OUTPUT"]
    if isinstance(out, str) and context is not None:
        return context.getMapLayer(out)
    return out


def filter_polygons_by_area(
    layer: QgsVectorLayer,
    min_area_m2: float,
) -> QgsVectorLayer:
    """Remove geometrias vazias, inválidas e polígonos menores que min_area_m2."""
    crs_authid = layer.crs().authid()
    out_layer = QgsVectorLayer(f"Polygon?crs={crs_authid}", "filtered_polygons", "memory")
    provider = out_layer.dataProvider()
    provider.addAttributes(list(layer.fields()))
    out_layer.updateFields()

    kept_features = []
    for feat in layer.getFeatures():
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        if not geom.isGeosValid():
            geom = geom.makeValid()
        if geom is None or geom.isEmpty():
            continue
        if QgsWkbTypes.geometryType(geom.wkbType()) != QgsWkbTypes.PolygonGeometry:
            continue
        if geom.area() < min_area_m2:
            continue

        new_feat = QgsFeature(out_layer.fields())
        new_feat.setGeometry(geom)
        new_feat.setAttributes(feat.attributes())
        kept_features.append(new_feat)

    if kept_features:
        provider.addFeatures(kept_features)
    out_layer.updateExtents()
    return out_layer


def clean_polygon_layer(
    layer: QgsVectorLayer,
    min_area_m2: float = 0.0,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Aplica correção geométrica, explosão para partes simples e filtro de área."""
    fixed = fix_layer_geometries(layer, context=context, feedback=feedback)
    single = multipart_to_singleparts(fixed, context=context, feedback=feedback)
    return filter_polygons_by_area(single, min_area_m2=min_area_m2)


def ensure_valid_geometry(geom: QgsGeometry) -> Optional[QgsGeometry]:
    """Garante geometria válida no nível de feição."""
    if geom is None or geom.isEmpty():
        return None
    if not geom.isGeosValid():
        geom = geom.makeValid()
    if geom is None or geom.isEmpty():
        return None
    return geom


def build_fields(field_defs: list) -> QgsFields:
    """Constrói QgsFields a partir de uma lista de QgsField."""
    fields = QgsFields()
    for field in field_defs:
        fields.append(field)
    return fields
