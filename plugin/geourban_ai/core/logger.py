"""Utilitário de logging padronizado para o painel de mensagens do QGIS."""

from qgis.core import Qgis, QgsMessageLog

from .config import PLUGIN_NAME


def log_info(message: str) -> None:
    """Registra mensagem informativa no log do QGIS."""
    QgsMessageLog.logMessage(message, PLUGIN_NAME, level=Qgis.Info)


def log_warning(message: str) -> None:
    """Registra aviso no log do QGIS."""
    QgsMessageLog.logMessage(message, PLUGIN_NAME, level=Qgis.Warning)


def log_error(message: str) -> None:
    """Registra erro no log do QGIS."""
    QgsMessageLog.logMessage(message, PLUGIN_NAME, level=Qgis.Critical)
