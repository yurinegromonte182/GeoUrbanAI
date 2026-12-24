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

        test_action = QAction(
            self.tr("Teste 01 — Copiar Camada para GeoPackage"),
            self.iface.mainWindow(),
        )
        test_action.triggered.connect(self.open_test_algorithm)
        self.iface.addPluginToMenu(PLUGIN_MENU_NAME, test_action)
        self.iface.addToolBarIcon(test_action)
        self.actions.append(test_action)

        tile_action = QAction(
            self.tr("01 — Recortar Ortomosaico em Tiles"),
            self.iface.mainWindow(),
        )
        tile_action.triggered.connect(self.open_tile_algorithm)
        self.iface.addPluginToMenu(PLUGIN_MENU_NAME, tile_action)
        self.iface.addToolBarIcon(tile_action)
        self.actions.append(tile_action)

        ai_action = QAction(
            self.tr("02 — Segmentar Tiles com IA (SAMGeo)"),
            self.iface.mainWindow(),
        )
        ai_action.triggered.connect(self.open_ai_algorithm)
        self.iface.addPluginToMenu(PLUGIN_MENU_NAME, ai_action)
        self.iface.addToolBarIcon(ai_action)
        self.actions.append(ai_action)

        osm_action = QAction(
            self.tr("00 — Baixar Eixos de Logradouros (OSM)"),
            self.iface.mainWindow(),
        )
        osm_action.triggered.connect(self.open_osm_roads_algorithm)
        self.iface.addPluginToMenu(PLUGIN_MENU_NAME, osm_action)
        self.iface.addToolBarIcon(osm_action)
        self.actions.append(osm_action)

        blocks_action = QAction(
            self.tr("03 — Gerar Quadras a partir de Logradouros"),
            self.iface.mainWindow(),
        )
        blocks_action.triggered.connect(self.open_blocks_algorithm)
        self.iface.addPluginToMenu(PLUGIN_MENU_NAME, blocks_action)
        self.iface.addToolBarIcon(blocks_action)
        self.actions.append(blocks_action)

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

    def open_test_algorithm(self) -> None:
        """Abre o diálogo do algoritmo de teste inicial no Processing."""
        processing.execAlgorithmDialog("geourban_ai:test_copy_vector", {})

    def open_tile_algorithm(self) -> None:
        """Abre o diálogo do algoritmo de recorte em tiles no Processing."""
        processing.execAlgorithmDialog("geourban_ai:tile_orthomosaic", {})

    def open_ai_algorithm(self) -> None:
        """Abre o diálogo de segmentação com IA no Processing."""
        processing.execAlgorithmDialog("geourban_ai:segment_tiles_ai", {})

    def open_osm_roads_algorithm(self) -> None:
        """Abre o diálogo para baixar eixos viários do OSM via Overpass."""
        processing.execAlgorithmDialog("geourban_ai:download_osm_roads", {})

    def open_blocks_algorithm(self) -> None:
        """Abre o diálogo de geração de quadras e caixa viária."""
        processing.execAlgorithmDialog("geourban_ai:generate_blocks_from_roads", {})
