"""Algoritmo de teste inicial (Etapa 3 - Dia 1).

Recebe uma camada vetorial, lê seus atributos e feições,
gera uma camada de saída (GeoPackage/memória) e carrega no projeto QGIS.
"""

from qgis.core import (
    QgsFeature,
    QgsFeatureSink,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
)
from qgis.PyQt.QtCore import QCoreApplication


class TestCopyVectorAlgorithm(QgsProcessingAlgorithm):
    """Copia feições e atributos de uma camada vetorial para validar o motor."""

    INPUT = "INPUT"
    OUTPUT = "OUTPUT"

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return TestCopyVectorAlgorithm()

    def name(self) -> str:
        return "test_copy_vector"

    def displayName(self) -> str:
        return self.tr("Teste 01 — Copiar Camada Vetorial (GeoPackage)")

    def group(self) -> str:
        return self.tr("00 - Testes e Diagnóstico")

    def groupId(self) -> str:
        return "diagnostics"

    def shortHelpString(self) -> str:
        return self.tr(
            "Algoritmo inicial de validação do plugin GeoUrban AI.\n"
            "Lê uma camada vetorial de entrada, copia seus atributos e feições "
            "mantendo o CRS original e gera uma nova camada de saída (GeoPackage)."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                self.tr("Camada vetorial de entrada"),
                [QgsProcessing.TypeVectorAnyGeometry],
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                self.tr("Camada de saída (GeoPackage)"),
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException(
                self.invalidSourceError(parameters, self.INPUT)
            )

        fields = source.fields()
        feedback.pushInfo(
            f"CRS de origem: {source.sourceCrs().authid()} | "
            f"Atributos encontrados: {[field.name() for field in fields]}"
        )

        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            fields,
            source.wkbType(),
            source.sourceCrs(),
        )
        if sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.OUTPUT)
            )

        total = 100.0 / source.featureCount() if source.featureCount() else 0.0
        copied = 0

        for index, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break

            out_feature = QgsFeature(fields)
            out_feature.setGeometry(feature.geometry())
            out_feature.setAttributes(feature.attributes())
            sink.addFeature(out_feature, QgsFeatureSink.FastInsert)
            copied += 1

            if total:
                feedback.setProgress(int((index + 1) * total))

        feedback.pushInfo(f"Total de feições copiadas: {copied}")
        return {self.OUTPUT: dest_id}
