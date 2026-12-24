"""Registro do Processing Provider GeoUrban AI no QGIS."""

from qgis.core import QgsProcessingProvider

from ..core.config import PLUGIN_ID, PLUGIN_NAME
from .algorithms.download_osm_roads import DownloadOSMRoadsAlgorithm
from .algorithms.generate_blocks import GenerateBlocksAlgorithm
from .algorithms.generate_parcels import GenerateParcelsAlgorithm
from .algorithms.segment_tiles import SegmentTilesAIAlgorithm
from .algorithms.sync_supabase import SyncSupabaseAlgorithm
from .algorithms.tile_orthomosaic import TileOrthomosaicAlgorithm


class GeoUrbanAIProvider(QgsProcessingProvider):
    """Expõe os algoritmos do GeoUrban AI na Caixa de Ferramentas."""

    def loadAlgorithms(self) -> None:
        self.addAlgorithm(DownloadOSMRoadsAlgorithm())
        self.addAlgorithm(TileOrthomosaicAlgorithm())
        self.addAlgorithm(SegmentTilesAIAlgorithm())
        self.addAlgorithm(GenerateBlocksAlgorithm())
        self.addAlgorithm(GenerateParcelsAlgorithm())
        self.addAlgorithm(SyncSupabaseAlgorithm())

    def id(self) -> str:
        return PLUGIN_ID

    def name(self) -> str:
        return PLUGIN_NAME

    def longName(self) -> str:
        return self.name()
