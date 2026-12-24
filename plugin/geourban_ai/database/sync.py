"""Sincronização cadastral incremental por identificador único (sem duplicação)."""

from typing import Any, Callable, Dict, Optional

from qgis.core import QgsVectorLayer

from .auth import SupabaseSession
from .serializer import layer_to_supabase_records
from .supabase_client import SupabaseRestClient

ProgressCallback = Optional[Callable[[int, str], None]]


def sync_layer_to_supabase(
    layer: QgsVectorLayer,
    table_name: str,
    municipio_id: int,
    session: SupabaseSession,
    code_field: Optional[str] = None,
    batch_size: int = 200,
    progress_callback: ProgressCallback = None,
) -> Dict[str, Any]:
    """Serializa e sincroniza feições no Supabase via upsert em lotes."""
    records = layer_to_supabase_records(
        layer=layer,
        table_name=table_name,
        municipio_id=municipio_id,
        code_field=code_field,
    )

    client = SupabaseRestClient(session)
    total = len(records)
    synced = 0

    for start in range(0, total, batch_size):
        chunk = records[start : start + batch_size]
        client.upsert_records(table_name, chunk, on_conflict="municipio_id,codigo")
        synced += len(chunk)
        if progress_callback:
            percent = int((synced / total) * 100)
            progress_callback(percent, f"Sincronizados {synced}/{total} registros em '{table_name}'...")

    client.insert_record(
        "processamentos",
        {
            "municipio_id": int(municipio_id),
            "camada": table_name,
            "registros_enviados": synced,
            "origem": "qgis_plugin",
            "usuario_email": session.user_email,
            "detalhes": {"layer_name": layer.name()},
        },
    )

    return {
        "table": table_name,
        "municipio_id": int(municipio_id),
        "synced_count": synced,
    }
