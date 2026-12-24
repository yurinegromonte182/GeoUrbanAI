"""Testes de serialização GeoJSON/EWKT para Supabase/PostGIS."""

from pathlib import Path
import sys

PLUGIN_PARENT = Path(__file__).resolve().parent.parent / "plugin"
if str(PLUGIN_PARENT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_PARENT))


def test_layer_to_supabase_records_reprojects_and_maps_fields() -> None:
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
    from geourban_ai.database.serializer import layer_to_supabase_records

    layer = QgsVectorLayer(
        "Polygon?crs=EPSG:31984&field=codigo:string&field=quadra_cod:string&field=logradouro:string&field=area_m2:double",
        "lotes_teste",
        "memory",
    )
    feat = QgsFeature(layer.fields())
    feat.setGeometry(
        QgsGeometry.fromPolygonXY(
            [[
                QgsPointXY(752230, 9226450),
                QgsPointXY(752240, 9226450),
                QgsPointXY(752240, 9226470),
                QgsPointXY(752230, 9226470),
                QgsPointXY(752230, 9226450),
            ]]
        )
    )
    feat.setAttributes(["Q0001-L001", "Q0001", "Rua Teste", 200.0])
    layer.dataProvider().addFeatures([feat])
    layer.updateExtents()

    records = layer_to_supabase_records(layer, table_name="lotes", municipio_id=1)
    assert len(records) == 1
    row = records[0]
    assert row["municipio_id"] == 1
    assert row["codigo"] == "Q0001-L001"
    assert row["quadra_cod"] == "Q0001"
    assert row["logradouro"] == "Rua Teste"
    assert row["area_m2"] == 200.0
    assert row["geom"].startswith("SRID=4326;Polygon")
    # Verifica que coordenada UTM foi reprojetada para graus (~ -36.7, -6.9)
    assert "-36." in row["geom"]


def test_normalize_supabase_url_strips_rest_and_dashboard_paths() -> None:
    from geourban_ai.database.auth import normalize_supabase_url

    assert normalize_supabase_url("https://abc123.supabase.co/rest/v1/") == "https://abc123.supabase.co"
    assert normalize_supabase_url("https://supabase.com/dashboard/project/abc123/editor") == "https://abc123.supabase.co"
    assert normalize_supabase_url("abc123.supabase.co") == "https://abc123.supabase.co"
