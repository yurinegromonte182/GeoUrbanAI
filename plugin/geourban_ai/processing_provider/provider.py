"""Registro do Processing Provider GeoUrban AI no QGIS."""

from qgis.core import QgsProcessingProvider

from ..core.config import PLUGIN_ID, PLUGIN_NAME
from .algorithms.test_copy_vector import TestCopyVectorAlgorithm


class GeoUrbanAIProvider(QgsProcessingProvider):
    """Expõe os algoritmos do GeoUrban AI na Caixa de Ferramentas."""

    def loadAlgorithms(self) -> None:
        self.addAlgorithm(TestCopyVectorAlgorithm())

    def id(self) -> str:
        return PLUGIN_ID

    def name(self) -> str:
        return PLUGIN_NAME

    def longName(self) -> str:
        return self.name()
