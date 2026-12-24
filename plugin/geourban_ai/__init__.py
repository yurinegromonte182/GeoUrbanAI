"""Ponto de entrada do plugin GeoUrban AI para o QGIS."""


def classFactory(iface):
    """Instancia o plugin principal quando carregado pelo QGIS."""
    from .main import GeoUrbanAIPlugin

    return GeoUrbanAIPlugin(iface)
