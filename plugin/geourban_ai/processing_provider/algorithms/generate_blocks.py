"""Algoritmo Processing para geração de caixa viária e quadras a partir de logradouros."""

from qgis.core import (
    QgsFeatureSink,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterCrs,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterNumber,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QCoreApplication

from ...algorithms.blocks import generate_blocks_from_roads
from ...core.validation import ValidationError


class GenerateBlocksAlgorithm(QgsProcessingAlgorithm):
    """Gera caixa viária e quadras fechadas a partir dos eixos dos logradouros."""

    ROADS = "ROADS"
    BOUNDARY = "BOUNDARY"
    WIDTH_FIELD = "WIDTH_FIELD"
    DEFAULT_WIDTH = "DEFAULT_WIDTH"
    SNAP_TOLERANCE = "SNAP_TOLERANCE"
    MIN_BLOCK_AREA = "MIN_BLOCK_AREA"
    TARGET_CRS = "TARGET_CRS"
    OUTPUT_BLOCKS = "OUTPUT_BLOCKS"
    OUTPUT_ROAD_CORRIDOR = "OUTPUT_ROAD_CORRIDOR"

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return GenerateBlocksAlgorithm()

    def name(self) -> str:
        return "generate_blocks_from_roads"

    def displayName(self) -> str:
        return self.tr("03 — Gerar Quadras e Caixa Viária a partir de Logradouros")

    def group(self) -> str:
        return self.tr("03 - Logradouros, Quadras e Lotes")

    def groupId(self) -> str:
        return "urban_topology"

    def shortHelpString(self) -> str:
        return self.tr(
            "Constrói automaticamente a caixa viária (largura das ruas) e fecha as quadras "
            "urbanas com topologia limpa a partir dos eixos de logradouros.\n"
            "• Eixos de logradouros: aceita eixos do OpenStreetMap ou traçados no QGIS.\n"
            "• Perímetro urbano (opcional): delimita a área de fechamento; se omitido, "
            "usa a envoltória da malha viária.\n"
            "• Dica: se os eixos estiverem em EPSG:4326 (graus), informe o CRS projetado "
            "(ex.: EPSG:31984) ou forneça um perímetro já projetado."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.ROADS,
                self.tr("Eixos dos logradouros (linhas)"),
                [QgsProcessing.TypeVectorLine],
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.BOUNDARY,
                self.tr("Perímetro urbano / área de estudo (opcional)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.WIDTH_FIELD,
                self.tr("Campo com largura da via em metros (opcional)"),
                parentLayerParameterName=self.ROADS,
                type=QgsProcessingParameterField.Numeric,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.DEFAULT_WIDTH,
                self.tr("Largura padrão da via (metros)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=10.0,
                minValue=1.0,
                maxValue=100.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SNAP_TOLERANCE,
                self.tr("Tolerância de ajuste/fechamento de cruzamentos (metros)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=1.5,
                minValue=0.0,
                maxValue=20.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_BLOCK_AREA,
                self.tr("Área mínima da quadra (m²) — filtra ilhas/slivers"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=400.0,
                minValue=0.0,
                maxValue=100000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterCrs(
                self.TARGET_CRS,
                self.tr("CRS projetado de saída (opcional; obrigatório se eixos estiverem em graus)"),
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT_BLOCKS,
                self.tr("Quadras fechadas (saída)"),
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT_ROAD_CORRIDOR,
                self.tr("Caixa viária / Logradouros poligonizados (opcional)"),
                optional=True,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        roads_layer = self.parameterAsVectorLayer(parameters, self.ROADS, context)
        if roads_layer is None:
            raise QgsProcessingException(
                self.invalidSourceError(parameters, self.ROADS)
            )

        boundary_layer = self.parameterAsVectorLayer(parameters, self.BOUNDARY, context)
        width_fields = self.parameterAsStrings(parameters, self.WIDTH_FIELD, context)
        width_field = width_fields[0] if width_fields else None
        default_width = self.parameterAsDouble(parameters, self.DEFAULT_WIDTH, context)
        snap_tolerance = self.parameterAsDouble(parameters, self.SNAP_TOLERANCE, context)
        min_block_area = self.parameterAsDouble(parameters, self.MIN_BLOCK_AREA, context)
        target_crs = self.parameterAsCrs(parameters, self.TARGET_CRS, context)

        if (target_crs is None or not target_crs.isValid()) and (
            boundary_layer is not None and not boundary_layer.crs().isGeographic()
        ):
            target_crs = boundary_layer.crs()
        if target_crs is not None and not target_crs.isValid():
            target_crs = None

        feedback.pushInfo(
            f"Gerando quadras | Largura padrão: {default_width:.1f} m | "
            f"Snap: {snap_tolerance:.1f} m | Área mín. quadra: {min_block_area:.1f} m²"
        )

        try:
            blocks_layer, road_corridor_layer = generate_blocks_from_roads(
                roads_layer=roads_layer,
                boundary_layer=boundary_layer,
                default_road_width_m=default_width,
                width_field=width_field,
                snap_tolerance_m=snap_tolerance,
                min_block_area_m2=min_block_area,
                target_crs=target_crs,
                context=context,
                feedback=feedback,
            )
        except ValidationError as exc:
            raise QgsProcessingException(str(exc)) from exc

        blocks_sink, blocks_dest = self.parameterAsSink(
            parameters,
            self.OUTPUT_BLOCKS,
            context,
            blocks_layer.fields(),
            QgsWkbTypes.Polygon,
            blocks_layer.crs(),
        )
        if blocks_sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.OUTPUT_BLOCKS)
            )

        for feat in blocks_layer.getFeatures():
            blocks_sink.addFeature(feat, QgsFeatureSink.FastInsert)

        corridor_dest = None
        if self.OUTPUT_ROAD_CORRIDOR in parameters and parameters[self.OUTPUT_ROAD_CORRIDOR]:
            corridor_sink, corridor_dest = self.parameterAsSink(
                parameters,
                self.OUTPUT_ROAD_CORRIDOR,
                context,
                road_corridor_layer.fields(),
                QgsWkbTypes.Polygon,
                road_corridor_layer.crs(),
            )
            if corridor_sink is not None:
                for feat in road_corridor_layer.getFeatures():
                    corridor_sink.addFeature(feat, QgsFeatureSink.FastInsert)

        feedback.pushInfo(
            f"Concluído: {blocks_layer.featureCount()} quadra(s) fechada(s) "
            f"em {blocks_layer.crs().authid()}."
        )

        results = {
            self.OUTPUT_BLOCKS: blocks_dest,
            "BLOCK_COUNT": blocks_layer.featureCount(),
        }
        if corridor_dest is not None:
            results[self.OUTPUT_ROAD_CORRIDOR] = corridor_dest
        return results
