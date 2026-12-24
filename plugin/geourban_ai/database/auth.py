"""Autenticação de usuário e gerenciamento de sessão Supabase (sem service_role)."""

from dataclasses import dataclass
import json
from urllib.error import HTTPError, URLError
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


def sign_in_with_password(
    supabase_url: str,
    anon_key: str,
    email: str,
    password: str,
    timeout_s: int = 20,
) -> SupabaseSession:
    """Autentica um usuário no Supabase Auth (email/senha) e retorna JWT."""
    base_url = supabase_url.strip().rstrip("/")
    if not base_url or not anon_key.strip():
        raise SupabaseAuthError("URL e chave pública (anon) do Supabase são obrigatórias.")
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
