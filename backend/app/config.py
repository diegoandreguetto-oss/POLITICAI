"""Configuração lida de variáveis de ambiente (nunca de arquivos versionados)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _list(value: str | None) -> list[str]:
    return [v.strip().rstrip("/") for v in (value or "").split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    supabase_url: str = field(default_factory=lambda: os.environ.get("SUPABASE_URL", "").rstrip("/"))
    # Chave pública (anon / publishable). Necessária para validar tokens no Supabase Auth.
    supabase_anon_key: str = field(default_factory=lambda: os.environ.get("SUPABASE_ANON_KEY", ""))
    frontend_origins: list[str] = field(
        default_factory=lambda: _list(os.environ.get("FRONTEND_ORIGINS", "http://localhost:3000"))
    )
    rate_limit_per_minute: int = field(
        default_factory=lambda: int(os.environ.get("RATE_LIMIT_PER_MINUTE", "120"))
    )
    statement_timeout_ms: int = field(
        default_factory=lambda: int(os.environ.get("STATEMENT_TIMEOUT_MS", "20000"))
    )


def get_settings() -> Settings:
    return Settings()
