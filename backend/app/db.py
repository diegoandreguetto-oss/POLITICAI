"""Conexão ao PostgreSQL com o contexto de autorização do usuário.

Cada requisição abre uma transação, troca para o papel `authenticated` (o mesmo usado pelo
Supabase/PostgREST) e grava as claims do usuário já validado em `request.jwt.claims`.
Assim `auth.uid()` funciona e TODAS as políticas RLS valem para as consultas da API,
inclusive agregações, rankings e relatórios. A UF nunca é recebida do cliente.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .auth import AuthUser


class Database:
    def __init__(self, dsn: str, statement_timeout_ms: int = 20000, min_size: int = 1, max_size: int = 5):
        if not dsn:
            raise RuntimeError("DATABASE_URL é obrigatória.")
        self._timeout = int(statement_timeout_ms)
        # prepare_threshold=None: compatível com o pooler do Supabase (Supavisor).
        self.pool = ConnectionPool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row, "prepare_threshold": None, "autocommit": False},
            open=False,
        )

    def open(self) -> None:
        self.pool.open(wait=False)

    def close(self) -> None:
        self.pool.close()

    @contextmanager
    def as_user(self, user: AuthUser) -> Iterator[psycopg.Connection]:
        claims = json.dumps({"sub": user.id, "role": "authenticated", "email": user.email})
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("set local role authenticated")
                conn.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
                conn.execute(f"set local statement_timeout = {self._timeout}")
                yield conn
