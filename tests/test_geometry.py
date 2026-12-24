"""Testes de validação topológica, caixa viária e fechamento de quadras."""

from pathlib import Path
import sys

PLUGIN_PARENT = Path(__file__).resolve().parent.parent / "plugin"
if str(PLUGIN_PARENT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_PARENT))


def test_generate_blocks_from_grid_roads() -> None:
    """Valida geração de 4 quadras fechadas a partir de uma malha viária 3x3."""
    import processing
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    roads = QgsVectorLayer(
        "LineString?crs=EPSG:31984&field=nome:string&field=largura:double",
        "vias",
        "memory",
    )
    provider = roads.dataProvider()

    # 3 ruas horizontais + 3 ruas verticais formando um grid 2x2 de quadras (cada célula 100x100m)
    lines = [
        ([(0, 0), (100, 0)], "Rua A", 10.0),
        ([(100, 0), (200, 0)], "Rua A", 10.0),
        ([(0, 100), (200, 100)], "Rua B", 10.0),
        ([(0, 200), (200, 200)], "Rua C", 10.0),
        ([(0, 0), (0, 200)], "", 10.0),
        ([(100, 0), (100, 200)], "Av. Central", 10.0),
        ([(200, 0), (200, 200)], "", 10.0),
    ]
    feats = []
    for coords, name, width in lines:
        feat = QgsFeature(roads.fields())
        feat.setGeometry(
            QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in coords])
        )
        feat.setAttributes([name, width])
        feats.append(feat)
    provider.addFeatures(feats)
    roads.updateExtents()

    boundary = QgsVectorLayer("Polygon?crs=EPSG:31984", "perimetro", "memory")
    b_feat = QgsFeature()
    b_feat.setGeometry(
        QgsGeometry.fromPolygonXY(
            [[QgsPointXY(-5, -5), QgsPointXY(205, -5), QgsPointXY(205, 205), QgsPointXY(-5, 205), QgsPointXY(-5, -5)]]
        )
    )
    boundary.dataProvider().addFeatures([b_feat])
    boundary.updateExtents()

    res = processing.run(
        "geourban_ai:generate_blocks_from_roads",
        {
            "ROADS": roads,
            "BOUNDARY": boundary,
            "WIDTH_FIELD": "largura",
            "DEFAULT_WIDTH": 10.0,
            "SNAP_TOLERANCE": 1.0,
            "MIN_BLOCK_AREA": 400.0,
            "OUTPUT_BLOCKS": "memory:",
            "OUTPUT_ROAD_CORRIDOR": "memory:",
        },
    )

    blocks_vl = res["OUTPUT_BLOCKS"]
    corridor_vl = res["OUTPUT_ROAD_CORRIDOR"]
    assert res["BLOCK_COUNT"] == 4
    assert blocks_vl.featureCount() == 4
    # 4 ruas nomeadas ("Rua A" agrupada de 2 trechos, "Rua B", "Rua C", "Av. Central") + 2 trechos sem nome = 6 feições
    assert corridor_vl.featureCount() == 6
    street_names = [feat["nome"] for feat in corridor_vl.getFeatures()]
    assert "Rua A" in street_names
    assert "Av. Central" in street_names
    assert street_names.count("") == 2

    # Também sem perímetro (BOUNDARY=None): deve gerar exatamente as mesmas 4 quadras
    # sem criar polígono de fundo externo gigante.
    res_no_boundary = processing.run(
        "geourban_ai:generate_blocks_from_roads",
        {
            "ROADS": roads,
            "WIDTH_FIELD": "largura",
            "DEFAULT_WIDTH": 10.0,
            "SNAP_TOLERANCE": 1.0,
            "MIN_BLOCK_AREA": 400.0,
            "OUTPUT_BLOCKS": "memory:",
        },
    )
    assert res_no_boundary["BLOCK_COUNT"] == 4

    areas = [feat["area_m2"] for feat in blocks_vl.getFeatures()]
    codes = [feat["codigo"] for feat in blocks_vl.getFeatures()]
    assert codes == ["Q0001", "Q0002", "Q0003", "Q0004"]
    # Cada célula de 100x100m menos 5m de cada lado -> 90x90 = 8100 m²
    assert all(8000.0 <= area <= 8200.0 for area in areas), areas


def test_overpass_json_to_road_layer() -> None:
    """Valida conversão de resposta Overpass JSON para camada projetada."""
    from qgis.core import QgsCoordinateReferenceSystem
    from geourban_ai.algorithms.roads import (
        build_overpass_highway_query,
        overpass_json_to_road_layer,
    )

    query = build_overpass_highway_query((-6.99, -36.71, -6.98, -36.70))
    assert 'way["highway"]' in query

    sample = {
        "elements": [
            {
                "type": "way",
                "id": 123456,
                "tags": {"highway": "residential", "name": "Rua Teste"},
                "geometry": [
                    {"lat": -6.985, "lon": -36.708},
                    {"lat": -6.985, "lon": -36.705},
                ],
            }
        ]
    }
    vl = overpass_json_to_road_layer(sample, QgsCoordinateReferenceSystem("EPSG:31984"))
    assert vl.isValid()
    assert vl.crs().authid() == "EPSG:31984"
    assert vl.featureCount() == 1
    feat = next(vl.getFeatures())
    assert feat["nome"] == "Rua Teste"
    assert feat["tipo_via"] == "residential"
    assert feat["largura_est_m"] == 8.0


def test_generate_parcels_geometric_and_voronoi() -> None:
    """Valida subdivisão geométrica padrão e particionamento híbrido IA+Voronoi."""
    import processing
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    blocks = QgsVectorLayer(
        "Polygon?crs=EPSG:31984&field=quadra_id:integer&field=codigo:string",
        "quadras",
        "memory",
    )
    b1 = QgsFeature(blocks.fields())
    b1.setGeometry(
        QgsGeometry.fromPolygonXY(
            [[QgsPointXY(0, 0), QgsPointXY(100, 0), QgsPointXY(100, 50), QgsPointXY(0, 50), QgsPointXY(0, 0)]]
        )
    )
    b1.setAttributes([1, "Q0001"])
    blocks.dataProvider().addFeatures([b1])
    blocks.updateExtents()

    roads = QgsVectorLayer("LineString?crs=EPSG:31984&field=nome:string", "vias", "memory")
    r1 = QgsFeature(roads.fields())
    r1.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(0, -5), QgsPointXY(100, -5)]))
    r1.setAttributes(["Rua Modelo"])
    roads.dataProvider().addFeatures([r1])
    roads.updateExtents()

    # 1) Subdivisão geométrica (100x50m, frente 10m, prof 25m -> 2x10 = 20 lotes de 250 m²)
    geom_res = processing.run(
        "geourban_ai:generate_parcels_in_blocks",
        {
            "BLOCKS": blocks,
            "ROADS": roads,
            "STRATEGY": 1,
            "TARGET_FRONTAGE": 10.0,
            "TARGET_DEPTH": 25.0,
            "MIN_PARCEL_AREA": 40.0,
            "OUTPUT_PARCELS": "memory:",
        },
    )
    geom_vl = geom_res["OUTPUT_PARCELS"]
    assert geom_vl.featureCount() == 20
    total_area = sum(f["area_m2"] for f in geom_vl.getFeatures())
    assert abs(total_area - 5000.0) < 1.0
    assert all(f["logradouro"] == "Rua Modelo" for f in geom_vl.getFeatures())

    # 2) Híbrido IA + Voronoi com 4 sementes dentro da quadra
    ai_seeds = QgsVectorLayer("Polygon?crs=EPSG:31984", "ia", "memory")
    seed_feats = []
    for cx in (12.5, 37.5, 62.5, 87.5):
        f = QgsFeature()
        f.setGeometry(
            QgsGeometry.fromPolygonXY(
                [[
                    QgsPointXY(cx - 5, 15),
                    QgsPointXY(cx + 5, 15),
                    QgsPointXY(cx + 5, 35),
                    QgsPointXY(cx - 5, 35),
                    QgsPointXY(cx - 5, 15),
                ]]
            )
        )
        seed_feats.append(f)
    ai_seeds.dataProvider().addFeatures(seed_feats)
    ai_seeds.updateExtents()

    hyb_res = processing.run(
        "geourban_ai:generate_parcels_in_blocks",
        {
            "BLOCKS": blocks,
            "AI_POLYGONS": ai_seeds,
            "ROADS": roads,
            "STRATEGY": 0,
            "TARGET_FRONTAGE": 10.0,
            "TARGET_DEPTH": 25.0,
            "MIN_PARCEL_AREA": 40.0,
            "OUTPUT_PARCELS": "memory:",
        },
    )
    hyb_vl = hyb_res["OUTPUT_PARCELS"]
    assert hyb_vl.featureCount() == 4
    assert abs(sum(f["area_m2"] for f in hyb_vl.getFeatures()) - 5000.0) < 1.0
    assert all(f["origem"] == "ia_voronoi" for f in hyb_vl.getFeatures())
