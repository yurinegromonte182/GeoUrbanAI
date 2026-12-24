"""Autenticação de usuário e gerenciamento de sessão Supabase (sem service_role)."""

from dataclasses import dataclass
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class SupabaseAuthError(RuntimeError):
    """Erro durante autenticação no Supabase Auth."""


@dataclass
class SupabaseSession:
    """Sessão autenticada do usuário no Supabase."""

    url: str
    anon_key: str
    access_token: str
    user_email: str = ""


def normalize_supabase_url(raw_url: str) -> str:
    """Extrai a URL raiz do projeto Supabase (ex.: https://xyz.supabase.co)."""
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        raise SupabaseAuthError("Informe a URL do projeto Supabase (https://xxxx.supabase.co).")

    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"

    parsed = urlparse(cleaned)
    host = (parsed.netloc or "").strip()
    if not host:
        raise SupabaseAuthError(f"URL do Supabase inválida: '{raw_url}'.")

    if "supabase.com" in host and "/project/" in parsed.path:
        parts = [p for p in parsed.path.split("/") if p]
        try:
            ref = parts[parts.index("project") + 1]
            return f"https://{ref}.supabase.co"
        except (ValueError, IndexError):
            raise SupabaseAuthError(
                "Você colou a URL do painel (supabase.com/dashboard). "
                "Use a Project URL da API em Settings → Data API (ex.: https://seu-id.supabase.co)."
            )

    return f"{parsed.scheme}://{host}"


def sign_in_with_password(
    supabase_url: str,
    anon_key: str,
    email: str,
    password: str,
    timeout_s: int = 20,
) -> SupabaseSession:
    """Autentica um usuário no Supabase Auth (email/senha) e retorna JWT."""
    base_url = normalize_supabase_url(supabase_url)
    if not anon_key.strip():
        raise SupabaseAuthError("A chave pública (anon) do Supabase é obrigatória.")
    if not email.strip() or not password:
        raise SupabaseAuthError("Informe e-mail e senha de usuário Supabase.")

    endpoint = f"{base_url}/auth/v1/token?grant_type=password"
    payload = json.dumps({"email": email.strip(), "password": password}).encode("utf-8")
    req = Request(
        endpoint,
        data=payload,
        headers={
            "apikey": anon_key.strip(),
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SupabaseAuthError(f"Falha no login Supabase ({exc.code}): {body}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SupabaseAuthError(f"Erro de conexão com Supabase Auth: {exc}") from exc

    token = data.get("access_token")
    if not token:
        raise SupabaseAuthError("Resposta de autenticação sem access_token.")

    return SupabaseSession(
        url=base_url,
        anon_key=anon_key.strip(),
        access_token=token,
        user_email=email.strip(),
    )
