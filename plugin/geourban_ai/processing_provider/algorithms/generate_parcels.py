"""Algoritmo Processing para geração e subdivisão de lotes dentro das quadras."""

from qgis.core import (
    QgsFeatureSink,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QCoreApplication

from ...algorithms.parcels import PARCEL_STRATEGIES, generate_parcels_in_blocks
from ...core.validation import ValidationError


class GenerateParcelsAlgorithm(QgsProcessingAlgorithm):
    """Gera lotes cadastrais dentro de quadras fechadas (híbrido IA + geométrico)."""

    BLOCKS = "BLOCKS"
    AI_POLYGONS = "AI_POLYGONS"
    ROADS = "ROADS"
    STRATEGY = "STRATEGY"
    TARGET_FRONTAGE = "TARGET_FRONTAGE"
    TARGET_DEPTH = "TARGET_DEPTH"
    MIN_PARCEL_AREA = "MIN_PARCEL_AREA"
    OUTPUT_PARCELS = "OUTPUT_PARCELS"

    STRATEGY_LABELS = [
        "Híbrido (Voronoi das sementes IA + subdivisão geométrica nas demais quadras)",
        "Subdivisão geométrica padrão (frente x profundidade pela orientação da quadra)",
        "Apenas recorte direto dos polígonos da IA dentro das quadras",
    ]

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return GenerateParcelsAlgorithm()

    def name(self) -> str:
        return "generate_parcels_in_blocks"

    def displayName(self) -> str:
        return self.tr("04 — Gerar Lotes dentro das Quadras")

    def group(self) -> str:
        return self.tr("03 - Logradouros, Quadras e Lotes")

    def groupId(self) -> str:
        return "urban_topology"

    def shortHelpString(self) -> str:
        return self.tr(
            "Gera os lotes dentro de cada quadra fechada sem deixar buracos nem sobreposições.\n"
            "• Modo Híbrido (recomendado): usa os polígonos segmentados pelo SAMGeo como sementes "
            "para particionar a quadra via Voronoi (cobrindo inclusive lotes baldios e quintais), "
            "e aplica subdivisão geométrica automática nas quadras sem cobertura da IA.\n"
            "• Se informar a camada de Logradouros, cada lote já recebe o nome da rua mais próxima "
            "e a estimativa de testada (testada_est_m)."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.BLOCKS,
                self.tr("Quadras fechadas (camada de entrada)"),
                [QgsProcessing.TypeVectorPolygon],
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.AI_POLYGONS,
                self.tr("Polígonos segmentados pela IA (opcional — Algoritmo 02)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.ROADS,
                self.tr("Logradouros com nome (opcional — preenche nome da rua)"),
                [QgsProcessing.TypeVectorAnyGeometry],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.STRATEGY,
                self.tr("Estratégia de geração dos lotes"),
                options=self.STRATEGY_LABELS,
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TARGET_FRONTAGE,
                self.tr("Testada / frente padrão do lote (metros)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=10.0,
                minValue=3.0,
                maxValue=100.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TARGET_DEPTH,
                self.tr("Profundidade padrão do lote (metros)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=25.0,
                minValue=5.0,
                maxValue=200.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_PARCEL_AREA,
                self.tr("Área mínima do lote (m²)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=40.0,
                minValue=5.0,
                maxValue=10000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT_PARCELS,
                self.tr("Lotes gerados (saída)"),
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        blocks_layer = self.parameterAsVectorLayer(parameters, self.BLOCKS, context)
        if blocks_layer is None:
            raise QgsProcessingException(
                self.invalidSourceError(parameters, self.BLOCKS)
            )

        ai_layer = self.parameterAsVectorLayer(parameters, self.AI_POLYGONS, context)
        roads_layer = self.parameterAsVectorLayer(parameters, self.ROADS, context)
        strategy_idx = self.parameterAsEnum(parameters, self.STRATEGY, context)
        target_frontage = self.parameterAsDouble(parameters, self.TARGET_FRONTAGE, context)
        target_depth = self.parameterAsDouble(parameters, self.TARGET_DEPTH, context)
        min_parcel_area = self.parameterAsDouble(parameters, self.MIN_PARCEL_AREA, context)

        strategy = PARCEL_STRATEGIES[strategy_idx]
        feedback.pushInfo(
            f"Gerando lotes | Estratégia: {strategy} | "
            f"Frente: {target_frontage:.1f} m | Profundidade: {target_depth:.1f} m"
        )

        try:
            parcels_layer = generate_parcels_in_blocks(
                blocks_layer=blocks_layer,
                ai_layer=ai_layer,
                roads_layer=roads_layer,
                strategy=strategy,
                target_frontage_m=target_frontage,
                target_depth_m=target_depth,
                min_parcel_area_m2=min_parcel_area,
                context=context,
                feedback=feedback,
            )
        except ValidationError as exc:
            raise QgsProcessingException(str(exc)) from exc

        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT_PARCELS,
            context,
            parcels_layer.fields(),
            QgsWkbTypes.Polygon,
            parcels_layer.crs(),
        )
        if sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.OUTPUT_PARCELS)
            )

        for feat in parcels_layer.getFeatures():
            sink.addFeature(feat, QgsFeatureSink.FastInsert)

        feedback.pushInfo(
            f"Concluído: {parcels_layer.featureCount()} lote(s) gerados em "
            f"{parcels_layer.crs().authid()}."
        )
        return {
            self.OUTPUT_PARCELS: dest_id,
            "PARCEL_COUNT": parcels_layer.featureCount(),
        }
