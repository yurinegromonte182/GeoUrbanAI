"""Algoritmo Processing para segmentação com IA (SAMGeo) via ai_engine isolado."""

from pathlib import Path

from qgis.core import (
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFile,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterVectorDestination,
)
from qgis.PyQt.QtCore import QCoreApplication

from ...ai.inference import InferenceError, run_segmentation_batch
from ...core.config import EXTRACTION_MODES


class SegmentTilesAIAlgorithm(QgsProcessingAlgorithm):
    """Executa segmentação SAMGeo em tiles GeoTIFF escolhendo o alvo cartográfico."""

    INPUT_SOURCE = "INPUT_SOURCE"
    EXTRACTION_MODE = "EXTRACTION_MODE"
    MODEL_TYPE = "MODEL_TYPE"
    MIN_AREA_M2 = "MIN_AREA_M2"
    SIMPLIFY_TOL = "SIMPLIFY_TOL"
    MAX_TILES = "MAX_TILES"
    MASKS_DIR = "MASKS_DIR"
    OUTPUT_VECTOR = "OUTPUT_VECTOR"

    MODE_LABELS = [
        "Quadra e Lote (polígonos de terreno e edificações)",
        "Logradouro (faixas alongadas — experimental; use o Algoritmo 03 para eixos)",
        "Segmentação Geral (todos os objetos)",
    ]
    MODEL_CHOICES = ["vit_b", "vit_l", "vit_h"]
    MODEL_LABELS = [
        "vit_b (Rápido — recomendado para 6 GB VRAM)",
        "vit_l (Médio)",
        "vit_h (Pesado)",
    ]

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return SegmentTilesAIAlgorithm()

    def name(self) -> str:
        return "segment_tiles_ai"

    def displayName(self) -> str:
        return self.tr("02 — Segmentar Tiles com IA (SAMGeo)")

    def group(self) -> str:
        return self.tr("02 - Extração com IA")

    def groupId(self) -> str:
        return "ai_extraction"

    def shortHelpString(self) -> str:
        return self.tr(
            "Executa segmentação georreferenciada no ambiente isolado ai_engine (CUDA/GPU).\n"
            "• Entrada: selecione 1 tile (.tif) ou o arquivo tiles_manifest.json gerado na etapa 01.\n"
            "• Área mínima em m²: convertida automaticamente para pixels conforme o GSD do tile "
            "(ex.: 25 m² elimina carros e ruídos menores).\n"
            "• Máximo de tiles: padrão 3 para testes rápidos antes de processar a cidade inteira."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterFile(
                self.INPUT_SOURCE,
                self.tr("Tile GeoTIFF (.tif) ou Manifesto (tiles_manifest.json)"),
                behavior=QgsProcessingParameterFile.File,
                fileFilter="GeoTIFF ou Manifesto (*.tif *.tiff *.json)",
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.EXTRACTION_MODE,
                self.tr("Alvo da extração"),
                options=self.MODE_LABELS,
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.MODEL_TYPE,
                self.tr("Modelo SAMGeo"),
                options=self.MODEL_LABELS,
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_AREA_M2,
                self.tr("Área mínima do objeto (m²)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=25.0,
                minValue=1.0,
                maxValue=10000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SIMPLIFY_TOL,
                self.tr("Tolerância de simplificação geométrica (metros)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.20,
                minValue=0.0,
                maxValue=5.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_TILES,
                self.tr("Máximo de tiles a processar (0 = todos; padrão 3 para teste)"),
                type=QgsProcessingParameterNumber.Integer,
                defaultValue=3,
                minValue=0,
                maxValue=100000,
            )
        )
        self.addParameter(
            QgsProcessingParameterFolderDestination(
                self.MASKS_DIR,
                self.tr("Pasta de saída das máscaras raster"),
            )
        )
        self.addParameter(
            QgsProcessingParameterVectorDestination(
                self.OUTPUT_VECTOR,
                self.tr("Camada vetorial segmentada (GeoPackage)"),
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        input_str = self.parameterAsFile(parameters, self.INPUT_SOURCE, context)
        mode_idx = self.parameterAsEnum(parameters, self.EXTRACTION_MODE, context)
        model_idx = self.parameterAsEnum(parameters, self.MODEL_TYPE, context)
        min_area_m2 = self.parameterAsDouble(parameters, self.MIN_AREA_M2, context)
        simplify_tol = self.parameterAsDouble(parameters, self.SIMPLIFY_TOL, context)
        max_tiles = self.parameterAsInt(parameters, self.MAX_TILES, context)
        masks_dir_str = self.parameterAsString(parameters, self.MASKS_DIR, context)
        output_vector_str = self.parameterAsOutputLayer(
            parameters, self.OUTPUT_VECTOR, context
        )

        input_path = Path(input_str)
        if not input_path.is_file():
            raise QgsProcessingException(
                f"Arquivo de entrada não encontrado: '{input_str}'."
            )

        mode = EXTRACTION_MODES[mode_idx]
        model_type = self.MODEL_CHOICES[model_idx]
        masks_dir = Path(masks_dir_str)
        vector_path = Path(output_vector_str)

        feedback.pushInfo(
            f"Iniciando IA | Entrada: '{input_path.name}' | Alvo: {mode} | "
            f"Modelo: {model_type} | Área mín.: {min_area_m2:.1f} m² | Max tiles: {max_tiles}"
        )

        def on_progress(percent: int, message: str) -> None:
            feedback.setProgress(percent)
            if message:
                feedback.pushInfo(message)

        try:
            result = run_segmentation_batch(
                input_path=input_path,
                masks_output_dir=masks_dir,
                vector_output_path=vector_path,
                mode=mode,
                model_type=model_type,
                min_area_m2=min_area_m2,
                simplify_tolerance=simplify_tol,
                max_tiles=max_tiles,
                progress_callback=on_progress,
                is_canceled_callback=feedback.isCanceled,
            )
        except InferenceError as exc:
            raise QgsProcessingException(str(exc)) from exc

        feedback.pushInfo(
            f"IA concluída em {result['elapsed_s']}s ({result['device']}) | "
            f"Tiles: {result['tiles_processed']} | Feições: {result['feature_count']}"
        )

        return {
            self.MASKS_DIR: str(masks_dir),
            self.OUTPUT_VECTOR: str(vector_path),
            "TILES_PROCESSED": result["tiles_processed"],
            "FEATURE_COUNT": result["feature_count"],
        }
