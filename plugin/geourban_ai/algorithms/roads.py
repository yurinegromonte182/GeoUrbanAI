"""Algoritmos puros de preparação de logradouros e geração de caixa viária."""

from typing import Optional

import processing
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant

from ..core.validation import ValidationError, validate_projected_crs, validate_vector_layer
from .geometry import fix_layer_geometries, snap_layer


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


def build_road_corridor(
    roads_layer: QgsVectorLayer,
    default_width_m: float = 10.0,
    width_field: Optional[str] = None,
    snap_tolerance_m: float = 1.5,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Gera a caixa viária (polígono dissolvido) a partir dos eixos dos logradouros."""
    if default_width_m <= 0:
        raise ValidationError("A largura padrão da via deve ser maior que zero.")

    prepared_roads = prepare_road_centerlines(
        roads_layer=roads_layer,
        snap_tolerance_m=snap_tolerance_m,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )

    crs_authid = prepared_roads.crs().authid()
    buffered_layer = QgsVectorLayer(
        f"Polygon?crs={crs_authid}", "road_corridor_parts", "memory"
    )
    provider = buffered_layer.dataProvider()
    provider.addAttributes([QgsField("largura_m", QVariant.Double)])
    buffered_layer.updateFields()

    if width_field and width_field not in {f.name() for f in prepared_roads.fields()}:
        raise ValidationError(
            f"Campo de largura '{width_field}' não encontrado na camada de logradouros."
        )

    buffered_features = []
    for feat in prepared_roads.getFeatures():
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        half_w = _resolve_half_width(feat, width_field, default_width_m)
        poly_geom = geom.buffer(half_w, 8)
        if poly_geom is None or poly_geom.isEmpty():
            continue
        out_feat = QgsFeature(buffered_layer.fields())
        out_feat.setGeometry(poly_geom)
        out_feat.setAttributes([round(half_w * 2.0, 2)])
        buffered_features.append(out_feat)

    if not buffered_features:
        raise ValidationError(
            "Nenhuma geometria válida encontrada na camada de logradouros."
        )

    provider.addFeatures(buffered_features)
    buffered_layer.updateExtents()

    dissolved_result = processing.run(
        "native:dissolve",
        {"INPUT": buffered_layer, "FIELD": [], "SEPARATE_DISJOINT": False, "OUTPUT": "memory:"},
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    out = dissolved_result["OUTPUT"]
    if isinstance(out, str) and context is not None:
        return context.getMapLayer(out)
    return out
