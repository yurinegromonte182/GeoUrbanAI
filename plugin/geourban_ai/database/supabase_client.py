"""Cliente HTTP/REST para comunicação segura com o Supabase (somente chave pública + JWT)."""

import json
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .auth import SupabaseSession


class SupabaseClientError(RuntimeError):
    """Erro em chamadas REST à API do Supabase."""


class SupabaseRestClient:
    """Cliente REST enxuto sem dependências externas para uso dentro do QGIS."""

    def __init__(self, session: SupabaseSession, timeout_s: int = 30) -> None:
        self.session = session
        self.timeout_s = timeout_s

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "apikey": self.session.anon_key,
            "Authorization": f"Bearer {self.session.access_token}",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def _request_json(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, str]] = None,
        body: Any = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        url = f"{self.session.url}/rest/v1/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urlencode(params)}"

        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = Request(
            url,
            data=data,
            headers=self._headers(extra_headers),
            method=method,
        )
        try:
            with urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else []
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise SupabaseClientError(
                f"Erro HTTP {exc.code} em '{path}': {err_body}"
            ) from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise SupabaseClientError(
                f"Erro de comunicação com Supabase em '{path}': {exc}"
            ) from exc

    def upsert_records(
        self,
        table: str,
        records: List[Dict[str, Any]],
        on_conflict: str = "municipio_id,codigo",
    ) -> List[Dict[str, Any]]:
        """Executa upsert sem duplicar registros pelo identificador único."""
        if not records:
            return []
        return self._request_json(
            method="POST",
            path=table,
            params={"on_conflict": on_conflict},
            body=records,
            extra_headers={
                "Prefer": "resolution=merge-duplicates,return=representation"
            },
        )

    def fetch_records(
        self,
        table: str,
        select: str = "*",
        filters: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """Consulta registros na tabela via PostgREST."""
        params = {"select": select}
        if filters:
            params.update(filters)
        return self._request_json(method="GET", path=table, params=params)

    def insert_record(self, table: str, record: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Insere um registro único (ex.: log em processamentos)."""
        return self._request_json(
            method="POST",
            path=table,
            body=record,
            extra_headers={"Prefer": "return=representation"},
        )
