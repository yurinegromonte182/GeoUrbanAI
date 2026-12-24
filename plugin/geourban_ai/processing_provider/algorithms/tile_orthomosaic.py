"""Algoritmo Processing para recorte de ortomosaicos em blocos (tiles)."""

from pathlib import Path

from qgis.core import (
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterLayer,
    QgsRectangle,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QCoreApplication, QVariant

from ...ai.raster_tiles import slice_raster_to_tiles
from ...core.validation import ValidationError, validate_raster_layer


class TileOrthomosaicAlgorithm(QgsProcessingAlgorithm):
    """Fatia um ortomosaico GeoTIFF em blocos com sobreposição e GSD configurável."""

    INPUT = "INPUT"
    OUTPUT_DIR = "OUTPUT_DIR"
    TILE_SIZE = "TILE_SIZE"
    OVERLAP = "OVERLAP"
    TARGET_GSD = "TARGET_GSD"
    SKIP_EMPTY = "SKIP_EMPTY"
    REQUIRE_PROJECTED_CRS = "REQUIRE_PROJECTED_CRS"
    OUTPUT_GRID = "OUTPUT_GRID"

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return TileOrthomosaicAlgorithm()

    def name(self) -> str:
        return "tile_orthomosaic"

    def displayName(self) -> str:
        return self.tr("01 — Recortar Ortomosaico em Tiles (GeoTIFF)")

    def group(self) -> str:
        return self.tr("01 - Preparação de Ortomosaico")

    def groupId(self) -> str:
        return "raster_prep"

    def shortHelpString(self) -> str:
        return self.tr(
            "Recorta um ortomosaico local (GeoTIFF) em blocos (tiles) com sobreposição "
            "para processamento de IA respeitando memória/VRAM.\n"
            "Opcionalmente reamostra para um GSD alvo em metros/pixel (ex.: 0.10 m/px "
            "faz cada bloco de 1024 px cobrir ~102 x 102 m; use 0 para manter original)."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterRasterLayer(
                self.INPUT,
                self.tr("Ortomosaico de entrada"),
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TILE_SIZE,
                self.tr("Tamanho do bloco de saída (pixels)"),
                type=QgsProcessingParameterNumber.Integer,
                defaultValue=1024,
                minValue=64,
                maxValue=4096,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.OVERLAP,
                self.tr("Sobreposição entre blocos (pixels)"),
                type=QgsProcessingParameterNumber.Integer,
                defaultValue=128,
                minValue=0,
                maxValue=1024,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TARGET_GSD,
                self.tr("GSD alvo em m/px (0 = manter resolução original)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.10,
                minValue=0.0,
                maxValue=2.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.SKIP_EMPTY,
                self.tr("Ignorar blocos vazios / bordas sem dados"),
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.REQUIRE_PROJECTED_CRS,
                self.tr("Exigir CRS projetado (metros / UTM)"),
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFolderDestination(
                self.OUTPUT_DIR,
                self.tr("Pasta de saída dos tiles"),
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT_GRID,
                self.tr("Grade de tiles gerados"),
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        raster_layer = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        tile_size = self.parameterAsInt(parameters, self.TILE_SIZE, context)
        overlap = self.parameterAsInt(parameters, self.OVERLAP, context)
        target_gsd = self.parameterAsDouble(parameters, self.TARGET_GSD, context)
        skip_empty = self.parameterAsBool(parameters, self.SKIP_EMPTY, context)
        require_projected = self.parameterAsBool(
            parameters, self.REQUIRE_PROJECTED_CRS, context
        )
        output_dir_str = self.parameterAsString(parameters, self.OUTPUT_DIR, context)

        try:
            raster_path = validate_raster_layer(
                raster_layer,
                require_projected=require_projected,
            )
        except ValidationError as exc:
            raise QgsProcessingException(str(exc)) from exc

        fields = QgsFields()
        fields.append(QgsField("tile_id", QVariant.String))
        fields.append(QgsField("row", QVariant.Int))
        fields.append(QgsField("col", QVariant.Int))
        fields.append(QgsField("width_px", QVariant.Int))
        fields.append(QgsField("height_px", QVariant.Int))
        fields.append(QgsField("gsd_m", QVariant.Double))
        fields.append(QgsField("file_path", QVariant.String))

        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT_GRID,
            context,
            fields,
            QgsWkbTypes.Polygon,
            raster_layer.crs(),
        )
        if sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.OUTPUT_GRID)
            )

        output_dir = Path(output_dir_str)
        gsd_label = f"{target_gsd:.3f} m/px" if target_gsd > 0 else "original"
        feedback.pushInfo(
            f"Fatiando '{raster_path.name}' | CRS: {raster_layer.crs().authid()} | "
            f"Tile: {tile_size}px | Overlap: {overlap}px | GSD alvo: {gsd_label}"
        )

        def on_progress(percent: int, _msg: str) -> None:
            feedback.setProgress(percent)

        try:
            tiles, manifest_path = slice_raster_to_tiles(
                raster_path=raster_path,
                output_dir=output_dir,
                tile_size=tile_size,
                overlap=overlap,
                target_gsd=target_gsd,
                skip_empty=skip_empty,
                crs_authid=raster_layer.crs().authid(),
                progress_callback=on_progress,
                is_canceled_callback=feedback.isCanceled,
            )
        except (ValidationError, RuntimeError, ValueError) as exc:
            raise QgsProcessingException(str(exc)) from exc

        for tile in tiles:
            feature = QgsFeature(fields)
            rect = QgsRectangle(tile.min_x, tile.min_y, tile.max_x, tile.max_y)
            feature.setGeometry(QgsGeometry.fromRect(rect))
            feature.setAttributes(
                [
                    tile.tile_id,
                    tile.row,
                    tile.col,
                    tile.width,
                    tile.height,
                    tile.gsd_m,
                    tile.file_path,
                ]
            )
            sink.addFeature(feature, QgsFeatureSink.FastInsert)

        feedback.pushInfo(
            f"Concluído: {len(tiles)} tiles salvos em '{output_dir}' | "
            f"Manifesto: '{manifest_path}'"
        )

        return {
            self.OUTPUT_DIR: str(output_dir),
            self.OUTPUT_GRID: dest_id,
            "MANIFEST_PATH": str(manifest_path),
            "TILE_COUNT": len(tiles),
        }
