"""Validação do token do Supabase Auth.

A API não tem sistema de senhas próprio. O navegador faz login no Supabase Auth e envia
o access token (Bearer). A API confirma o token no próprio Supabase
(GET {SUPABASE_URL}/auth/v1/user), que funciona tanto com chaves JWT legadas quanto com
as novas chaves assimétricas, e respeita sessões encerradas. O resultado fica em cache
por poucos segundos para não consultar o Supabase a cada requisição.
"""
from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import httpx

from .config import Settings


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: Optional[str]


class AuthError(Exception):
    pass


TokenVerifier = Callable[[str], AuthUser]


class SupabaseTokenVerifier:
    def __init__(self, settings: Settings, ttl_seconds: int = 30, max_entries: int = 5000):
        if not settings.supabase_url or not settings.supabase_anon_key:
            raise RuntimeError("SUPABASE_URL e SUPABASE_ANON_KEY são obrigatórias.")
        self._url = f"{settings.supabase_url}/auth/v1/user"
        self._key = settings.supabase_anon_key
        self._ttl = ttl_seconds
        self._max = max_entries
        self._cache: dict[str, tuple[float, AuthUser]] = {}
        self._lock = threading.Lock()
        self._client = httpx.Client(timeout=10.0)

    def __call__(self, token: str) -> AuthUser:
        if not token or len(token) > 4096:
            raise AuthError("Token ausente ou inválido.")
        key = hashlib.sha256(token.encode()).hexdigest()
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > now:
                return hit[1]
        try:
            resp = self._client.get(
                self._url, headers={"Authorization": f"Bearer {token}", "apikey": self._key}
            )
        except httpx.HTTPError as exc:  # rede/Supabase indisponível
            raise AuthError("Não foi possível validar a sessão agora.") from exc
        if resp.status_code != 200:
            raise AuthError("Sessão inválida ou expirada.")
        data = resp.json()
        user_id = data.get("id")
        if not user_id:
            raise AuthError("Sessão inválida.")
        user = AuthUser(id=str(user_id), email=data.get("email"))
        with self._lock:
            if len(self._cache) >= self._max:
                self._cache.clear()
            self._cache[key] = (now + self._ttl, user)
        return user
