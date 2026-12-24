"""Algoritmo Processing para baixar eixos de logradouros do OSM via Overpass API."""

from qgis.core import (
    QgsFeatureSink,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterCrs,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSink,
    QgsProject,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QCoreApplication

from ...algorithms.roads import fetch_osm_roads
from ...core.validation import ValidationError


class DownloadOSMRoadsAlgorithm(QgsProcessingAlgorithm):
    """Baixa eixos viários (highway) do OpenStreetMap pela extensão do mapa/camada."""

    EXTENT = "EXTENT"
    TARGET_CRS = "TARGET_CRS"
    INCLUDE_SERVICE = "INCLUDE_SERVICE"
    OUTPUT = "OUTPUT"

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return DownloadOSMRoadsAlgorithm()

    def name(self) -> str:
        return "download_osm_roads"

    def displayName(self) -> str:
        return self.tr("00 — Baixar Eixos de Logradouros (OSM / Overpass)")

    def group(self) -> str:
        return self.tr("03 - Logradouros, Quadras e Lotes")

    def groupId(self) -> str:
        return "urban_topology"

    def shortHelpString(self) -> str:
        return self.tr(
            "Consulta a API Overpass (OpenStreetMap / Overpass Turbo) na extensão "
            "informada e baixa automaticamente os eixos de logradouros já com nome, "
            "tipo de via e largura estimada (largura_est_m).\n"
            "• Dica: em Extensão, selecione a extensão do seu ortomosaico (ex.: junco_orto).\n"
            "• O resultado já sai pronto para entrar no Algoritmo 03 (Gerar Quadras)."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterExtent(
                self.EXTENT,
                self.tr("Extensão da área (ex.: extensão do ortomosaico ou tela)"),
            )
        )
        self.addParameter(
            QgsProcessingParameterCrs(
                self.TARGET_CRS,
                self.tr("CRS de saída (opcional; padrão = CRS da extensão/projeto)"),
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.INCLUDE_SERVICE,
                self.tr("Incluir vias de serviço / vicinais (service, track)"),
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                self.tr("Eixos de logradouros (OSM)"),
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        extent = self.parameterAsExtent(parameters, self.EXTENT, context)
        extent_crs = self.parameterAsExtentCrs(parameters, self.EXTENT, context)
        target_crs = self.parameterAsCrs(parameters, self.TARGET_CRS, context)
        include_service = self.parameterAsBool(parameters, self.INCLUDE_SERVICE, context)

        if extent_crs is None or not extent_crs.isValid():
            if target_crs is not None and target_crs.isValid():
                extent_crs = target_crs
            else:
                extent_crs = QgsProject.instance().crs()

        if target_crs is None or not target_crs.isValid():
            target_crs = extent_crs

        feedback.pushInfo(
            f"Consultando Overpass API (OSM) | CRS saída: {target_crs.authid()}"
        )
        feedback.setProgress(15)

        try:
            roads_layer = fetch_osm_roads(
                extent=extent,
                source_crs=extent_crs,
                target_crs=target_crs,
                include_service=include_service,
            )
        except ValidationError as exc:
            raise QgsProcessingException(str(exc)) from exc

        feedback.setProgress(80)
        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            roads_layer.fields(),
            QgsWkbTypes.LineString,
            roads_layer.crs(),
        )
        if sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.OUTPUT)
            )

        for feat in roads_layer.getFeatures():
            if feedback.isCanceled():
                break
            sink.addFeature(feat, QgsFeatureSink.FastInsert)

        feedback.setProgress(100)
        feedback.pushInfo(
            f"Concluído: {roads_layer.featureCount()} trecho(s) de logradouro baixados."
        )
        return {
            self.OUTPUT: dest_id,
            "ROAD_COUNT": roads_layer.featureCount(),
        }
