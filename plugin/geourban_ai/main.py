"""Classe principal do plugin GeoUrban AI no QGIS."""

import os

import processing
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QAction

from .core.config import PLUGIN_MENU_NAME, PLUGIN_NAME
from .core.logger import log_info
from .processing_provider.provider import GeoUrbanAIProvider


class GeoUrbanAIPlugin:
    """Gerencia ciclo de vida, menu e Processing Provider do plugin."""

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.provider = None
        self.actions = []

    @staticmethod
    def tr(message: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", message)

    def initProcessing(self) -> None:
        """Registra o provedor de algoritmos na Caixa de Ferramentas."""
        if self.provider is None:
            self.provider = GeoUrbanAIProvider()
            QgsApplication.processingRegistry().addProvider(self.provider)
            log_info("Processing Provider 'GeoUrban AI' registrado com sucesso.")

    def initGui(self) -> None:
        """Inicializa provedor, ações de menu e barra de ferramentas."""
        self.initProcessing()

        menu_specs = [
            ("00 — Baixar Eixos de Logradouros (OSM)", self.open_osm_roads_algorithm),
            ("01 — Recortar Ortomosaico em Tiles", self.open_tile_algorithm),
            ("02 — Segmentar Tiles com IA (SAMGeo)", self.open_ai_algorithm),
            ("03 — Gerar Quadras e Logradouros", self.open_blocks_algorithm),
            ("04 — Gerar Lotes dentro das Quadras", self.open_parcels_algorithm),
            ("05 — Sincronizar Camada com Supabase", self.open_sync_supabase_algorithm),
        ]
        for label, callback in menu_specs:
            action = QAction(self.tr(label), self.iface.mainWindow())
            action.triggered.connect(callback)
            self.iface.addPluginToMenu(PLUGIN_MENU_NAME, action)
            self.iface.addToolBarIcon(action)
            self.actions.append(action)

    def unload(self) -> None:
        """Remove ações da interface e desregistra o Processing Provider."""
        for action in self.actions:
            self.iface.removePluginMenu(PLUGIN_MENU_NAME, action)
            self.iface.removeToolBarIcon(action)
        self.actions.clear()

        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
            log_info(f"Processing Provider '{PLUGIN_NAME}' removido.")

    def open_osm_roads_algorithm(self) -> None:
        """Abre o diálogo para baixar eixos viários do OSM via Overpass."""
        processing.execAlgorithmDialog("geourban_ai:download_osm_roads", {})

    def open_tile_algorithm(self) -> None:
        """Abre o diálogo do algoritmo de recorte em tiles no Processing."""
        processing.execAlgorithmDialog("geourban_ai:tile_orthomosaic", {})

    def open_ai_algorithm(self) -> None:
        """Abre o diálogo de segmentação com IA no Processing."""
        processing.execAlgorithmDialog("geourban_ai:segment_tiles_ai", {})

    def open_blocks_algorithm(self) -> None:
        """Abre o diálogo de geração de quadras e logradouros."""
        processing.execAlgorithmDialog("geourban_ai:generate_blocks_from_roads", {})

    def open_parcels_algorithm(self) -> None:
        """Abre o diálogo de geração e subdivisão de lotes nas quadras."""
        processing.execAlgorithmDialog("geourban_ai:generate_parcels_in_blocks", {})

    def open_sync_supabase_algorithm(self) -> None:
        """Abre o diálogo de sincronização cadastral com Supabase."""
        processing.execAlgorithmDialog("geourban_ai:sync_supabase", {})
