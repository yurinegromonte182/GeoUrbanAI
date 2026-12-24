"""Algoritmo Processing para sincronizar camadas cadastrais com o Supabase (PostGIS)."""

from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
)
from qgis.PyQt.QtCore import QCoreApplication

from ...core.validation import ValidationError
from ...database.auth import SupabaseAuthError, sign_in_with_password
from ...database.serializer import TARGET_SUPABASE_TABLES
from ...database.supabase_client import SupabaseClientError
from ...database.sync import sync_layer_to_supabase


class SyncSupabaseAlgorithm(QgsProcessingAlgorithm):
    """Envia lotes, quadras, logradouros, curvas ou drenagem ao Supabase sem duplicar."""

    INPUT = "INPUT"
    TABLE_NAME = "TABLE_NAME"
    MUNICIPIO_ID = "MUNICIPIO_ID"
    CODE_FIELD = "CODE_FIELD"
    SUPABASE_URL = "SUPABASE_URL"
    ANON_KEY = "ANON_KEY"
    USER_EMAIL = "USER_EMAIL"
    USER_PASSWORD = "USER_PASSWORD"

    TABLE_LABELS = [
        "lotes (Lotes cadastrais)",
        "quadras (Quadras fechadas)",
        "logradouros (Ruas e avenidas)",
        "curvas_nivel (Curvas de nível)",
        "drenagem (Rede de drenagem)",
    ]

    @staticmethod
    def tr(string: str) -> str:
        return QCoreApplication.translate("GeoUrbanAI", string)

    def createInstance(self):
        return SyncSupabaseAlgorithm()

    def name(self) -> str:
        return "sync_supabase"

    def displayName(self) -> str:
        return self.tr("05 — Sincronizar Camada com Supabase (PostGIS)")

    def group(self) -> str:
        return self.tr("04 - Banco de Dados e SIGWeb")

    def groupId(self) -> str:
        return "database_sync"

    def shortHelpString(self) -> str:
        return self.tr(
            "Envia uma camada vetorial do QGIS diretamente para o Supabase (PostGIS) "
            "fazendo upsert por (municipio_id, codigo) — evitando duplicação.\n"
            "• Segurança: utiliza apenas a chave pública (anon) + login de usuário.\n"
            "• As geometrias são convertidas automaticamente para EPSG:4326."
        )

    def initAlgorithm(self, config=None) -> None:
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                self.tr("Camada vetorial para sincronizar"),
                [QgsProcessing.TypeVectorAnyGeometry],
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.TABLE_NAME,
                self.tr("Tabela de destino no Supabase"),
                options=self.TABLE_LABELS,
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MUNICIPIO_ID,
                self.tr("ID do município no Supabase (ex.: 1)"),
                type=QgsProcessingParameterNumber.Integer,
                defaultValue=1,
                minValue=1,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.CODE_FIELD,
                self.tr("Campo identificador único (opcional; auto-detecta 'codigo')"),
                parentLayerParameterName=self.INPUT,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.SUPABASE_URL,
                self.tr("URL do projeto Supabase (https://xxxx.supabase.co)"),
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.ANON_KEY,
                self.tr("Chave pública (anon key)"),
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.USER_EMAIL,
                self.tr("E-mail do usuário Supabase Auth"),
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.USER_PASSWORD,
                self.tr("Senha do usuário Supabase Auth"),
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        layer = self.parameterAsVectorLayer(parameters, self.INPUT, context)
        if layer is None:
            raise QgsProcessingException(
                self.invalidSourceError(parameters, self.INPUT)
            )

        table_idx = self.parameterAsEnum(parameters, self.TABLE_NAME, context)
        table_name = TARGET_SUPABASE_TABLES[table_idx]
        municipio_id = self.parameterAsInt(parameters, self.MUNICIPIO_ID, context)
        code_fields = self.parameterAsStrings(parameters, self.CODE_FIELD, context)
        code_field = code_fields[0] if code_fields else None

        supabase_url = self.parameterAsString(parameters, self.SUPABASE_URL, context)
        anon_key = self.parameterAsString(parameters, self.ANON_KEY, context)
        user_email = self.parameterAsString(parameters, self.USER_EMAIL, context)
        user_password = self.parameterAsString(parameters, self.USER_PASSWORD, context)

        feedback.pushInfo(f"Autenticando no Supabase como '{user_email}'...")
        try:
            session = sign_in_with_password(
                supabase_url=supabase_url,
                anon_key=anon_key,
                email=user_email,
                password=user_password,
            )
            result = sync_layer_to_supabase(
                layer=layer,
                table_name=table_name,
                municipio_id=municipio_id,
                session=session,
                code_field=code_field,
                progress_callback=lambda pct, msg: (
                    feedback.setProgress(pct),
                    feedback.pushInfo(msg),
                ),
            )
        except (ValidationError, SupabaseAuthError, SupabaseClientError) as exc:
            raise QgsProcessingException(str(exc)) from exc

        feedback.pushInfo(
            f"Sincronização concluída: {result['synced_count']} registros em '{table_name}'."
        )
        return {
            "TABLE": table_name,
            "SYNCED_COUNT": result["synced_count"],
        }
