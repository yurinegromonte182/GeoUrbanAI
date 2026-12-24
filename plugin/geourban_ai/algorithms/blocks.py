"""Algoritmo puro de geração de quadras fechadas a partir da caixa viária."""

from typing import Optional, Tuple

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

from ..core.validation import ValidationError, validate_vector_layer
from .geometry import clean_polygon_layer
from .roads import build_road_corridor, reproject_vector_layer


def _build_study_boundary(
    road_corridor: QgsVectorLayer,
    boundary_layer: Optional[QgsVectorLayer],
    margin_m: float = 25.0,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Usa o perímetro urbano fornecido ou cria envoltória retangular da malha viária."""
    if boundary_layer is not None:
        validate_vector_layer(boundary_layer, require_projected=False)
        reprojected = reproject_vector_layer(
            boundary_layer,
            road_corridor.crs(),
            context=context,
            feedback=feedback,
        )
        cleaned = clean_polygon_layer(
            reprojected, min_area_m2=1.0, context=context, feedback=feedback
        )
        if cleaned.featureCount() == 0:
            raise ValidationError("A camada de perímetro urbano não possui polígonos válidos.")
        return cleaned

    extent = road_corridor.extent()
    if extent.isEmpty():
        raise ValidationError("Extensão da caixa viária está vazia.")

    buffered_rect = extent.buffered(margin_m)
    boundary = QgsVectorLayer(
        f"Polygon?crs={road_corridor.crs().authid()}", "study_boundary", "memory"
    )
    feat = QgsFeature()
    feat.setGeometry(QgsGeometry.fromRect(buffered_rect))
    boundary.dataProvider().addFeatures([feat])
    boundary.updateExtents()
    return boundary


def generate_blocks_from_roads(
    roads_layer: QgsVectorLayer,
    boundary_layer: Optional[QgsVectorLayer] = None,
    default_road_width_m: float = 10.0,
    width_field: Optional[str] = None,
    snap_tolerance_m: float = 1.5,
    min_block_area_m2: float = 400.0,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> Tuple[QgsVectorLayer, QgsVectorLayer]:
    """Gera (quadras_layer, caixa_viaria_layer) via diferença topológica limpa."""
    if min_block_area_m2 < 0:
        raise ValidationError("A área mínima de quadra não pode ser negativa.")

    road_corridor = build_road_corridor(
        roads_layer=roads_layer,
        default_width_m=default_road_width_m,
        width_field=width_field,
        snap_tolerance_m=snap_tolerance_m,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )

    study_boundary = _build_study_boundary(
        road_corridor=road_corridor,
        boundary_layer=boundary_layer,
        context=context,
        feedback=feedback,
    )

    diff_result = processing.run(
        "native:difference",
        {
            "INPUT": study_boundary,
            "OVERLAY": road_corridor,
            "OUTPUT": "memory:",
        },
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    diff_layer = diff_result["OUTPUT"]
    if isinstance(diff_layer, str) and context is not None:
        diff_layer = context.getMapLayer(diff_layer)

    cleaned_blocks = clean_polygon_layer(
        diff_layer,
        min_area_m2=min_block_area_m2,
        context=context,
        feedback=feedback,
    )

    # Ordena de cima para baixo (Norte -> Sul) e esquerda para direita (Oeste -> Leste)
    features_with_pos = []
    for feat in cleaned_blocks.getFeatures():
        geom = feat.geometry()
        centroid = geom.centroid().asPoint()
        features_with_pos.append((-centroid.y(), centroid.x(), geom))
    features_with_pos.sort(key=lambda item: (round(item[0], 1), round(item[1], 1)))

    crs_authid = cleaned_blocks.crs().authid()
    blocks_layer = QgsVectorLayer(f"Polygon?crs={crs_authid}", "quadras", "memory")
    provider = blocks_layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("quadra_id", QVariant.Int),
            QgsField("codigo", QVariant.String),
            QgsField("area_m2", QVariant.Double),
            QgsField("perimetro_m", QVariant.Double),
        ]
    )
    blocks_layer.updateFields()

    out_features = []
    for idx, (_ny, _x, geom) in enumerate(features_with_pos, start=1):
        feat = QgsFeature(blocks_layer.fields())
        feat.setGeometry(geom)
        feat.setAttributes(
            [
                idx,
                f"Q{idx:04d}",
                round(geom.area(), 2),
                round(geom.length(), 2),
            ]
        )
        out_features.append(feat)

    if out_features:
        provider.addFeatures(out_features)
    blocks_layer.updateExtents()

    return blocks_layer, road_corridor
