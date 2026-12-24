"""Algoritmo puro de geração de quadras fechadas a partir da caixa viária."""

from typing import Optional, Tuple

import processing
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant

from ..core.validation import ValidationError, validate_vector_layer
from .geometry import clean_polygon_layer
from .roads import (
    build_road_layers,
    prepare_road_centerlines,
    reproject_vector_layer,
)


def _polygonize_closed_blocks(
    roads_layer: QgsVectorLayer,
    snap_tolerance_m: float,
    target_crs: Optional[QgsCoordinateReferenceSystem],
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Fecha exclusivamente os polígonos internos cercados por eixos viários."""
    prepared = prepare_road_centerlines(
        roads_layer=roads_layer,
        snap_tolerance_m=snap_tolerance_m,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )
    split_res = processing.run(
        "native:splitwithlines",
        {"INPUT": prepared, "LINES": prepared, "OUTPUT": "memory:"},
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    split_layer = split_res["OUTPUT"]
    if isinstance(split_layer, str) and context is not None:
        split_layer = context.getMapLayer(split_layer)

    poly_res = processing.run(
        "native:polygonize",
        {"INPUT": split_layer, "KEEP_FIELDS": False, "OUTPUT": "memory:"},
        context=context,
        feedback=feedback,
        is_child_algorithm=context is not None,
    )
    poly_layer = poly_res["OUTPUT"]
    if isinstance(poly_layer, str) and context is not None:
        poly_layer = context.getMapLayer(poly_layer)
    return poly_layer


def _prepare_boundary_polygons(
    boundary_layer: QgsVectorLayer,
    target_crs: QgsCoordinateReferenceSystem,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Valida, reprojeta e limpa o perímetro urbano fornecido."""
    validate_vector_layer(boundary_layer, require_projected=False)
    reprojected = reproject_vector_layer(
        boundary_layer,
        target_crs,
        context=context,
        feedback=feedback,
    )
    cleaned = clean_polygon_layer(
        reprojected, min_area_m2=1.0, context=context, feedback=feedback
    )
    if cleaned.featureCount() == 0:
        raise ValidationError(
            "A camada de perímetro urbano não possui polígonos válidos."
        )
    return cleaned


def generate_blocks_from_roads(
    roads_layer: QgsVectorLayer,
    boundary_layer: Optional[QgsVectorLayer] = None,
    default_road_width_m: float = 10.0,
    width_field: Optional[str] = None,
    name_field: Optional[str] = None,
    snap_tolerance_m: float = 1.5,
    min_block_area_m2: float = 400.0,
    target_crs: Optional[QgsCoordinateReferenceSystem] = None,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> Tuple[QgsVectorLayer, QgsVectorLayer]:
    """Gera (quadras_layer, logradouros_por_rua_layer) via poligonização limpa."""
    if min_block_area_m2 < 0:
        raise ValidationError("A área mínima de quadra não pode ser negativa.")

    streets_layer, road_mask = build_road_layers(
        roads_layer=roads_layer,
        default_width_m=default_road_width_m,
        width_field=width_field,
        name_field=name_field,
        snap_tolerance_m=snap_tolerance_m,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )

    if boundary_layer is not None:
        base_polygons = _prepare_boundary_polygons(
            boundary_layer=boundary_layer,
            target_crs=road_mask.crs(),
            context=context,
            feedback=feedback,
        )
    else:
        base_polygons = _polygonize_closed_blocks(
            roads_layer=roads_layer,
            snap_tolerance_m=snap_tolerance_m,
            target_crs=road_mask.crs(),
            context=context,
            feedback=feedback,
        )

    diff_result = processing.run(
        "native:difference",
        {
            "INPUT": base_polygons,
            "OVERLAY": road_mask,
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

    blocks_layer = QgsVectorLayer("Polygon", "quadras", "memory")
    blocks_layer.setCrs(cleaned_blocks.crs())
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

    return blocks_layer, streets_layer
