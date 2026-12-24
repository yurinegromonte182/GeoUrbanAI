"""Algoritmos puros de geração e subdivisão de lotes urbanos dentro de quadras."""

import math
from typing import Dict, List, Optional, Tuple

import processing
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsSpatialIndex,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QVariant

from ..core.validation import (
    ValidationError,
    validate_projected_crs,
    validate_vector_layer,
)
from .geometry import ensure_valid_geometry
from .roads import _detect_first_field, reproject_vector_layer

PARCEL_STRATEGIES = ("ia_voronoi_hibrido", "subdivisao_geometrica", "ia_direto")


def _extract_polygon_parts(geom: Optional[QgsGeometry]) -> List[QgsGeometry]:
    """Extrai apenas partes poligonais válidas de uma geometria (inclusive GeometryCollection)."""
    valid = ensure_valid_geometry(geom)
    if valid is None:
        return []
    geom_type = QgsWkbTypes.geometryType(valid.wkbType())
    if geom_type == QgsWkbTypes.PolygonGeometry:
        if valid.isMultipart():
            parts = []
            for poly in valid.asMultiPolygon():
                part = ensure_valid_geometry(QgsGeometry.fromPolygonXY(poly))
                if part is not None and part.area() > 0:
                    parts.append(part)
            return parts
        return [valid] if valid.area() > 0 else []

    if QgsWkbTypes.flatType(valid.wkbType()) == QgsWkbTypes.GeometryCollection or valid.isMultipart():
        parts = []
        for sub in valid.asGeometryCollection():
            if QgsWkbTypes.geometryType(sub.wkbType()) == QgsWkbTypes.PolygonGeometry:
                parts.extend(_extract_polygon_parts(sub))
        return parts
    return []


def _merge_small_slivers(
    parcels: List[QgsGeometry],
    min_area_m2: float,
) -> List[QgsGeometry]:
    """Mescla polígonos menores que min_area_m2 ao vizinho com maior borda comum."""
    if len(parcels) <= 1 or min_area_m2 <= 0:
        return parcels

    working = list(parcels)
    changed = True
    while changed and len(working) > 1:
        changed = False
        small_idx = None
        smallest_area = float("inf")
        for idx, geom in enumerate(working):
            area = geom.area()
            if area < min_area_m2 and area < smallest_area:
                smallest_area = area
                small_idx = idx

        if small_idx is None:
            break

        sliver = working[small_idx]
        best_neighbor = None
        best_shared_len = -1.0
        best_dist = float("inf")

        for idx, candidate in enumerate(working):
            if idx == small_idx:
                continue
            shared_len = sliver.intersection(candidate).length()
            if shared_len > best_shared_len:
                best_shared_len = shared_len
                best_neighbor = idx
            elif best_shared_len <= 0:
                dist = sliver.distance(candidate)
                if dist < best_dist:
                    best_dist = dist
                    best_neighbor = idx

        if best_neighbor is None:
            break

        merged = ensure_valid_geometry(working[best_neighbor].combine(sliver))
        if merged is not None:
            working[best_neighbor] = merged
        working.pop(small_idx)
        changed = True

    return working


def _extract_ai_seeds_for_block(
    block_geom: QgsGeometry,
    ai_index: QgsSpatialIndex,
    ai_geoms: Dict[int, QgsGeometry],
    min_seed_area_m2: float,
) -> List[QgsGeometry]:
    """Recorta polígonos da IA na quadra e remove sobreposições internas."""
    candidate_ids = ai_index.intersects(block_geom.boundingBox())
    if not candidate_ids:
        return []

    raw_parts: List[QgsGeometry] = []
    for fid in candidate_ids:
        ai_geom = ai_geoms.get(fid)
        if ai_geom is None or not ai_geom.intersects(block_geom):
            continue
        clipped = ai_geom.intersection(block_geom)
        for part in _extract_polygon_parts(clipped):
            if part.area() >= min_seed_area_m2:
                raw_parts.append(part)

    if not raw_parts:
        return []

    # Mantém sementes disjuntas priorizando polígonos maiores
    raw_parts.sort(key=lambda g: g.area(), reverse=True)
    disjoint_seeds: List[QgsGeometry] = []
    occupied: Optional[QgsGeometry] = None

    for part in raw_parts:
        remaining = part if occupied is None else part.difference(occupied)
        for clean_part in _extract_polygon_parts(remaining):
            if clean_part.area() >= min_seed_area_m2:
                disjoint_seeds.append(clean_part)
                occupied = (
                    clean_part
                    if occupied is None
                    else ensure_valid_geometry(occupied.combine(clean_part))
                )

    return disjoint_seeds


def _partition_block_with_voronoi(
    block_geom: QgsGeometry,
    seeds: List[QgsGeometry],
    min_parcel_area_m2: float,
    sample_spacing_m: float = 2.5,
) -> List[QgsGeometry]:
    """Particiona 100% da quadra via Voronoi das sementes IA sem buracos nem sobreposição."""
    if len(seeds) == 1:
        return [block_geom]

    unique_pts: List[QgsPointXY] = []
    pt_seed_ids: List[int] = []
    seen_coords = set()

    for seed_id, seed_geom in enumerate(seeds, start=1):
        candidates: List[QgsPointXY] = []
        interior = seed_geom.pointOnSurface()
        if interior is not None and not interior.isEmpty():
            candidates.append(interior.asPoint())

        densified = seed_geom.densifyByDistance(sample_spacing_m)
        if densified is not None and not densified.isEmpty():
            rings = (
                densified.asMultiPolygon()[0]
                if densified.isMultipart()
                else densified.asPolygon()
            )
            if rings:
                candidates.extend(rings[0][:-1])

        for pt in candidates:
            key = (round(pt.x(), 2), round(pt.y(), 2))
            if key in seen_coords:
                continue
            seen_coords.add(key)
            unique_pts.append(pt)
            pt_seed_ids.append(seed_id)

    if len(unique_pts) < 2:
        return [block_geom]

    bbox = block_geom.boundingBox()
    pad = max(bbox.width(), bbox.height(), 50.0)
    envelope = QgsGeometry.fromRect(bbox.buffered(pad))
    voronoi_geom = QgsGeometry.fromMultiPointXY(unique_pts).voronoiDiagram(envelope)
    if voronoi_geom is None or voronoi_geom.isEmpty():
        return [block_geom]

    pt_index = QgsSpatialIndex()
    pt_geoms: Dict[int, QgsGeometry] = {}
    for idx, pt in enumerate(unique_pts, start=1):
        f = QgsFeature(idx)
        g = QgsGeometry.fromPointXY(pt)
        f.setGeometry(g)
        pt_index.addFeature(f)
        pt_geoms[idx] = g

    raw_cells = (
        voronoi_geom.asGeometryCollection()
        if voronoi_geom.isMultipart()
        else [voronoi_geom]
    )

    cells_by_seed: Dict[int, List[QgsGeometry]] = {}
    for cell in raw_cells:
        if cell is None or cell.isEmpty():
            continue
        cleaned_cell = cell if cell.isGeosValid() else cell.buffer(0, 1)
        poly_cells = _extract_polygon_parts(cleaned_cell)
        if not poly_cells:
            continue
        valid_cell = (
            poly_cells[0]
            if len(poly_cells) == 1
            else ensure_valid_geometry(QgsGeometry.unaryUnion(poly_cells))
        )
        if valid_cell is None or valid_cell.isEmpty():
            continue

        clipped = valid_cell.intersection(block_geom)
        clipped_parts = _extract_polygon_parts(clipped)
        if not clipped_parts:
            continue

        matched_seed: Optional[int] = None
        for cand_fid in pt_index.intersects(valid_cell.boundingBox()):
            if valid_cell.intersects(pt_geoms[cand_fid]):
                matched_seed = pt_seed_ids[cand_fid - 1]
                break
        if matched_seed is None:
            cell_center = valid_cell.centroid()
            if cell_center is not None and not cell_center.isEmpty():
                nearest = pt_index.nearestNeighbor(cell_center.asPoint(), 1)
                if nearest:
                    matched_seed = pt_seed_ids[nearest[0] - 1]

        if matched_seed is not None:
            cells_by_seed.setdefault(matched_seed, []).extend(clipped_parts)

    parcels: List[QgsGeometry] = []
    for cell_geoms in cells_by_seed.values():
        merged_cell = (
            cell_geoms[0]
            if len(cell_geoms) == 1
            else ensure_valid_geometry(QgsGeometry.unaryUnion(cell_geoms))
        )
        if merged_cell is not None:
            parcels.extend(_extract_polygon_parts(merged_cell))

    if not parcels:
        return [block_geom]

    return _merge_small_slivers(parcels, min_area_m2=min_parcel_area_m2)


def _subdivide_block_geometrically(
    block_geom: QgsGeometry,
    target_frontage_m: float,
    target_depth_m: float,
    min_parcel_area_m2: float,
) -> List[QgsGeometry]:
    """Subdivide a quadra por frente e profundidade usando a caixa orientada (OMBB)."""
    if block_geom.area() < max(min_parcel_area_m2 * 1.5, target_frontage_m * target_depth_m * 0.7):
        return [block_geom]

    obbox_geom, _area, _angle, _w, _h = block_geom.orientedMinimumBoundingBox()
    if obbox_geom is None or obbox_geom.isEmpty():
        return [block_geom]

    ring = obbox_geom.asPolygon()[0]
    if len(ring) < 4:
        return [block_geom]

    p0, p1, p2 = ring[0], ring[1], ring[2]
    v1 = (p1.x() - p0.x(), p1.y() - p0.y())
    v2 = (p2.x() - p1.x(), p2.y() - p1.y())
    len1 = math.hypot(v1[0], v1[1])
    len2 = math.hypot(v2[0], v2[1])

    if len1 == 0 or len2 == 0:
        return [block_geom]

    if len1 >= len2:
        origin = (p0.x(), p0.y())
        u_long = (v1[0] / len1, v1[1] / len1)
        u_short = (v2[0] / len2, v2[1] / len2)
        length_m, width_m = len1, len2
    else:
        origin = (p1.x(), p1.y())
        u_long = (v2[0] / len2, v2[1] / len2)
        u_short = (-v1[0] / len1, -v1[1] / len1)
        length_m, width_m = len2, len1

    n_cols = max(1, int(round(length_m / target_frontage_m)))
    n_rows = 2 if width_m >= (1.75 * target_depth_m) else 1

    if n_cols == 1 and n_rows == 1:
        return [block_geom]

    # Pequena margem nas bordas para garantir cobertura total do polígono
    pad = 1.0
    col_step = length_m / n_cols
    row_step = width_m / n_rows

    def _to_world(s: float, t: float) -> QgsPointXY:
        return QgsPointXY(
            origin[0] + s * u_long[0] + t * u_short[0],
            origin[1] + s * u_long[1] + t * u_short[1],
        )

    parcels: List[QgsGeometry] = []
    for r in range(n_rows):
        t0 = -pad if r == 0 else r * row_step
        t1 = (width_m + pad) if r == n_rows - 1 else (r + 1) * row_step
        for c in range(n_cols):
            s0 = -pad if c == 0 else c * col_step
            s1 = (length_m + pad) if c == n_cols - 1 else (c + 1) * col_step
            cell = QgsGeometry.fromPolygonXY(
                [[
                    _to_world(s0, t0),
                    _to_world(s1, t0),
                    _to_world(s1, t1),
                    _to_world(s0, t1),
                    _to_world(s0, t0),
                ]]
            )
            clipped = ensure_valid_geometry(cell.intersection(block_geom))
            parcels.extend(_extract_polygon_parts(clipped))

    if not parcels:
        return [block_geom]

    return _merge_small_slivers(parcels, min_area_m2=min_parcel_area_m2)


def _prepare_road_lookup(
    roads_layer: Optional[QgsVectorLayer],
    target_crs: QgsCoordinateReferenceSystem,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> Tuple[Optional[QgsSpatialIndex], Dict[int, str]]:
    """Indexa eixos/polígonos de logradouros para atribuir nome da rua aos lotes."""
    if roads_layer is None:
        return None, {}

    validate_vector_layer(roads_layer, require_projected=False)
    working = reproject_vector_layer(
        roads_layer, target_crs, context=context, feedback=feedback
    )
    name_field = _detect_first_field(
        working, ("nome", "name", "nm_logra", "logradouro", "rua")
    )
    if name_field is None:
        return None, {}

    index = QgsSpatialIndex()
    names_by_id: Dict[int, str] = {}
    for feat in working.getFeatures():
        raw_name = feat[name_field]
        name = str(raw_name).strip() if raw_name not in (None, "") else ""
        if not name or name.lower() in ("null", "none"):
            continue
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        index.addFeature(feat)
        names_by_id[feat.id()] = name

    return (index, names_by_id) if names_by_id else (None, {})


def _nearest_road_name(
    parcel_geom: QgsGeometry,
    road_index: Optional[QgsSpatialIndex],
    names_by_id: Dict[int, str],
) -> str:
    """Retorna o nome do logradouro mais próximo do lote."""
    if road_index is None or not names_by_id:
        return ""
    centroid = parcel_geom.centroid()
    if centroid is None or centroid.isEmpty():
        return ""
    nearest = road_index.nearestNeighbor(centroid.asPoint(), 1)
    if not nearest:
        return ""
    return names_by_id.get(nearest[0], "")


def generate_parcels_in_blocks(
    blocks_layer: QgsVectorLayer,
    ai_layer: Optional[QgsVectorLayer] = None,
    roads_layer: Optional[QgsVectorLayer] = None,
    strategy: str = "ia_voronoi_hibrido",
    target_frontage_m: float = 10.0,
    target_depth_m: float = 25.0,
    min_parcel_area_m2: float = 40.0,
    context: Optional[QgsProcessingContext] = None,
    feedback: Optional[QgsProcessingFeedback] = None,
) -> QgsVectorLayer:
    """Gera camada de lotes dentro das quadras combinando IA e subdivisão geométrica."""
    if strategy not in PARCEL_STRATEGIES:
        raise ValidationError(
            f"Estratégia inválida '{strategy}'. Opções: {PARCEL_STRATEGIES}"
        )
    if target_frontage_m <= 0 or target_depth_m <= 0:
        raise ValidationError("Frente e profundidade padrão devem ser maiores que zero.")

    validate_vector_layer(blocks_layer, require_projected=True)
    target_crs = blocks_layer.crs()
    validate_projected_crs(target_crs, label=f"Quadras '{blocks_layer.name()}'")

    if strategy == "ia_direto" and ai_layer is None:
        raise ValidationError(
            "O modo 'ia_direto' exige uma camada vetorial segmentada pela IA."
        )

    ai_index: Optional[QgsSpatialIndex] = None
    ai_geoms: Dict[int, QgsGeometry] = {}
    if ai_layer is not None:
        validate_vector_layer(ai_layer, require_projected=False)
        ai_reproj = reproject_vector_layer(
            ai_layer, target_crs, context=context, feedback=feedback
        )
        ai_index = QgsSpatialIndex()
        for feat in ai_reproj.getFeatures():
            geom = ensure_valid_geometry(feat.geometry())
            if geom is not None and geom.area() >= min_parcel_area_m2 * 0.5:
                ai_geoms[feat.id()] = geom
                ai_index.addFeature(feat)

    road_index, road_names = _prepare_road_lookup(
        roads_layer=roads_layer,
        target_crs=target_crs,
        context=context,
        feedback=feedback,
    )

    quadra_id_field = _detect_first_field(blocks_layer, ("quadra_id", "id"))
    quadra_code_field = _detect_first_field(blocks_layer, ("codigo", "cod_quadra"))

    parcels_layer = QgsVectorLayer("Polygon", "lotes", "memory")
    parcels_layer.setCrs(target_crs)
    provider = parcels_layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("lote_id", QVariant.Int),
            QgsField("quadra_id", QVariant.Int),
            QgsField("quadra_cod", QVariant.String),
            QgsField("codigo", QVariant.String),
            QgsField("logradouro", QVariant.String),
            QgsField("origem", QVariant.String),
            QgsField("area_m2", QVariant.Double),
            QgsField("perimetro_m", QVariant.Double),
            QgsField("testada_est_m", QVariant.Double),
        ]
    )
    parcels_layer.updateFields()

    block_features = list(blocks_layer.getFeatures())
    total_blocks = len(block_features)
    out_features: List[QgsFeature] = []
    global_lote_id = 0

    for idx, block_feat in enumerate(block_features, start=1):
        if feedback and feedback.isCanceled():
            break

        block_parts = _extract_polygon_parts(block_feat.geometry())
        if not block_parts:
            continue

        raw_qid = block_feat[quadra_id_field] if quadra_id_field else None
        quadra_id = int(raw_qid) if raw_qid not in (None, "") else idx
        raw_qcode = block_feat[quadra_code_field] if quadra_code_field else None
        quadra_cod = (
            str(raw_qcode).strip()
            if raw_qcode not in (None, "")
            else f"Q{quadra_id:04d}"
        )

        block_parcels: List[Tuple[QgsGeometry, str]] = []
        for block_geom in block_parts:
            seeds: List[QgsGeometry] = []
            if ai_index is not None and strategy in ("ia_voronoi_hibrido", "ia_direto"):
                seeds = _extract_ai_seeds_for_block(
                    block_geom=block_geom,
                    ai_index=ai_index,
                    ai_geoms=ai_geoms,
                    min_seed_area_m2=min_parcel_area_m2,
                )

            if strategy == "ia_direto":
                for seed in seeds:
                    block_parcels.append((seed, "ia_direto"))
            elif strategy == "ia_voronoi_hibrido" and seeds:
                voronoi_parcels = _partition_block_with_voronoi(
                    block_geom=block_geom,
                    seeds=seeds,
                    min_parcel_area_m2=min_parcel_area_m2,
                )
                for geom in voronoi_parcels:
                    block_parcels.append((geom, "ia_voronoi"))
            else:
                geom_parcels = _subdivide_block_geometrically(
                    block_geom=block_geom,
                    target_frontage_m=target_frontage_m,
                    target_depth_m=target_depth_m,
                    min_parcel_area_m2=min_parcel_area_m2,
                )
                origin_label = (
                    "quadra_inteira"
                    if len(geom_parcels) == 1
                    else "subdivisao_geom"
                )
                for geom in geom_parcels:
                    block_parcels.append((geom, origin_label))

        # Ordena lotes dentro da quadra de cima para baixo, esquerda para direita
        block_parcels.sort(
            key=lambda item: (
                round(-item[0].centroid().asPoint().y(), 1),
                round(item[0].centroid().asPoint().x(), 1),
            )
        )

        block_boundary = QgsGeometry.unaryUnion(
            [QgsGeometry.fromPolylineXY(p.asPolygon()[0]) for p in block_parts if p.asPolygon()]
        )

        for local_idx, (parcel_geom, origin) in enumerate(block_parcels, start=1):
            if parcel_geom.area() < min_parcel_area_m2 * 0.5:
                continue
            global_lote_id += 1
            testada = 0.0
            if block_boundary is not None and not block_boundary.isEmpty():
                parcel_ring = parcel_geom.asPolygon()
                if parcel_ring:
                    parcel_border = QgsGeometry.fromPolylineXY(parcel_ring[0])
                    testada = round(parcel_border.intersection(block_boundary).length(), 2)

            road_name = _nearest_road_name(parcel_geom, road_index, road_names)
            feat = QgsFeature(parcels_layer.fields())
            feat.setGeometry(parcel_geom)
            feat.setAttributes(
                [
                    global_lote_id,
                    quadra_id,
                    quadra_cod,
                    f"{quadra_cod}-L{local_idx:03d}",
                    road_name,
                    origin,
                    round(parcel_geom.area(), 2),
                    round(parcel_geom.length(), 2),
                    testada,
                ]
            )
            out_features.append(feat)

        if feedback and total_blocks > 0:
            feedback.setProgress(int((idx / total_blocks) * 100))

    if out_features:
        provider.addFeatures(out_features)
    parcels_layer.updateExtents()
    return parcels_layer
