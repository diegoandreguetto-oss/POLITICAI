"""Fixtures de teste.

Os testes de segurança rodam contra um PostgreSQL REAL (não mocks): cria-se um banco
descartável, aplica-se o shim do Supabase (supabase/tests/supabase_shim.sql) e TODAS as
migrações de supabase/migrations em ordem. Os dados eleitorais inseridos aqui são
FICTÍCIOS e servem apenas para verificar autorização e cálculos.

Variável: TEST_DATABASE_URL (padrão: postgresql://politicai:politicai@localhost:5432/postgres).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = sorted((ROOT / "supabase" / "migrations").glob("*.sql"))
SHIM = ROOT / "supabase" / "tests" / "supabase_shim.sql"
ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://politicai:politicai@localhost:5432/postgres")
TEST_DB = "politicai_pytest"

USERS = {
    "pr": uuid.UUID("00000000-0000-0000-0000-0000000000a1"),
    "sp": uuid.UUID("00000000-0000-0000-0000-0000000000a2"),
    "sem_uf": uuid.UUID("00000000-0000-0000-0000-0000000000a3"),
    "admin": uuid.UUID("00000000-0000-0000-0000-0000000000a4"),
    "bloqueado": uuid.UUID("00000000-0000-0000-0000-0000000000a5"),
    "novo": uuid.UUID("00000000-0000-0000-0000-0000000000a6"),
    "novo_api": uuid.UUID("00000000-0000-0000-0000-0000000000a7"),
}

# Candidatos fictícios: (sq, cd_eleicao, sg_uf, sg_ue, cargo, numero, nome, partido_nr, partido_sg)
ANO = 2022
ELEICAO_GERAL = 9001
ELEICAO_MUNICIPAL = 9002
CANDIDATOS = [
    (1001, ELEICAO_GERAL, "PR", "PR", 3, 10, "GOVERNADOR PR UM", 10, "PTA"),
    (1002, ELEICAO_GERAL, "PR", "PR", 3, 20, "GOVERNADOR PR DOIS", 20, "PTB"),
    (2001, ELEICAO_GERAL, "SP", "SP", 3, 10, "GOVERNADOR SP UM", 10, "PTA"),
    (2002, ELEICAO_GERAL, "SP", "SP", 3, 20, "GOVERNADOR SP DOIS", 20, "PTB"),
    (3001, ELEICAO_GERAL, "BR", "BR", 1, 10, "PRESIDENTE UM", 10, "PTA"),
    (3002, ELEICAO_GERAL, "BR", "BR", 1, 20, "PRESIDENTE DOIS", 20, "PTB"),
    (4001, ELEICAO_GERAL, "PR", "PR", 6, 1010, "DEPUTADO PR JOSÉ", 10, "PTA"),
    (4002, ELEICAO_GERAL, "PR", "PR", 6, 2020, "DEPUTADA PR MARIA", 20, "PTB"),
]
MUN_PR_A, MUN_PR_B, MUN_SP_A = 75353, 77771, 71072
# votos: (sq, uf, municipio, zona, turno, votos)
VOTOS = [
    (1001, "PR", MUN_PR_A, 1, 1, 600), (1001, "PR", MUN_PR_B, 2, 1, 150),
    (1002, "PR", MUN_PR_A, 1, 1, 300), (1002, "PR", MUN_PR_B, 2, 1, 250),
    (2001, "SP", MUN_SP_A, 1, 1, 9000), (2002, "SP", MUN_SP_A, 1, 1, 7000),
    (3001, "PR", MUN_PR_A, 1, 1, 500), (3002, "PR", MUN_PR_A, 1, 1, 400),
    (3001, "SP", MUN_SP_A, 1, 1, 8000), (3002, "SP", MUN_SP_A, 1, 1, 9500),
    (3001, "PR", MUN_PR_A, 1, 2, 520), (3002, "PR", MUN_PR_A, 1, 2, 430),
    (4001, "PR", MUN_PR_A, 1, 1, 70), (4002, "PR", MUN_PR_A, 1, 1, 30),
]


def banco_indisponivel(exc: Exception) -> None:
    """No CI o banco é obrigatório: falha em vez de pular os testes de segurança."""
    if os.environ.get("CI"):
        pytest.fail(f"PostgreSQL de teste indisponível no CI: {exc}")
    pytest.skip(f"PostgreSQL de teste indisponível: {exc}")


def _apply(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def db_url() -> str:
    try:
        admin = psycopg.connect(ADMIN_URL, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as exc:
        banco_indisponivel(exc)
    admin.execute(f"drop database if exists {TEST_DB} with (force)")
    admin.execute(f"create database {TEST_DB}")
    admin.close()
    url = psycopg.conninfo.make_conninfo(ADMIN_URL, dbname=TEST_DB)
    with psycopg.connect(url, autocommit=True) as conn:
        _apply(conn, SHIM)
        for m in MIGRATIONS:
            _apply(conn, m)
        _seed(conn)
    return url


def _seed(conn: psycopg.Connection) -> None:
    for nome, uid in USERS.items():
        conn.execute("insert into auth.users (id, email) values (%s, %s)", (uid, f"{nome}@teste.local"))
    # UF definida como o próprio usuário faria (RPC), via claims.
    for nome, uf in [("pr", "PR"), ("sp", "SP"), ("admin", "DF"), ("bloqueado", "PR")]:
        with conn.transaction():
            conn.execute("set local role authenticated")
            conn.execute("select set_config('request.jwt.claims', %s, true)",
                         (f'{{"sub": "{USERS[nome]}", "role": "authenticated"}}',))
            conn.execute("select public.select_my_uf(%s)", (uf,))
    conn.execute("insert into public.admins (user_id, note) values (%s, 'teste')", (USERS["admin"],))
    conn.execute("update public.profiles set blocked = true, blocked_reason = 'teste' where user_id = %s",
                 (USERS["bloqueado"],))

    conn.execute("insert into public.eleicoes (ano, cd_eleicao, ds_eleicao) values (%s, %s, 'Eleição Geral Fictícia'),"
                 " (2024, %s, 'Eleição Municipal Fictícia')", (ANO, ELEICAO_GERAL, ELEICAO_MUNICIPAL))
    conn.execute("insert into public.municipios_tse (cd_municipio_tse, uf, nome) values "
                 "(%s, 'PR', 'CIDADE PR A'), (%s, 'PR', 'CIDADE PR B'), (%s, 'SP', 'CIDADE SP A')",
                 (MUN_PR_A, MUN_PR_B, MUN_SP_A))
    from app.queries import normalizar_busca
    for sq, el, uf, ue, cargo, nr, nome, pnr, psg in CANDIDATOS:
        conn.execute(
            """insert into public.candidatos (ano, sq_candidato, cd_eleicao, sg_uf, sg_ue, cd_cargo, nr_candidato,
                   nm_candidato, nm_urna_candidato, nr_partido, sg_partido, nm_busca)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (ANO, sq, el, uf, ue, cargo, nr, nome, nome, pnr, psg, normalizar_busca(nome)))
    cargo_de = {c[0]: c[4] for c in CANDIDATOS}
    for sq, uf, mun, zona, turno, votos in VOTOS:
        conn.execute(
            """insert into public.votos_candidato_munzona (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse,
                   nr_zona, cd_cargo, sq_candidato, qt_votos_nominais, ds_sit_tot_turno)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,'FICTICIO')""",
            (ANO, ELEICAO_GERAL, turno, uf, mun, zona, cargo_de[sq], sq, votos))
    conn.execute(
        """insert into public.votos_partido_munzona (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona,
               cd_cargo, nr_partido, sg_partido, qt_votos_legenda) values
           (%s, %s, 1, 'PR', %s, 1, 6, 10, 'PTA', 15), (%s, %s, 1, 'SP', %s, 1, 6, 10, 'PTA', 999)""",
        (ANO, ELEICAO_GERAL, MUN_PR_A, ANO, ELEICAO_GERAL, MUN_SP_A))
    conn.execute(
        """insert into public.detalhe_votacao_munzona (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona,
               cd_cargo, qt_aptos, qt_comparecimento, qt_abstencoes, qt_votos_nominais, qt_votos_legenda,
               qt_votos_brancos, qt_votos_nulos) values
           (%s, %s, 1, 'PR', %s, 1, 3, 1200, 1000, 200, 900, 0, 40, 60),
           (%s, %s, 1, 'SP', %s, 1, 3, 20000, 17000, 3000, 16000, 0, 400, 600)""",
        (ANO, ELEICAO_GERAL, MUN_PR_A, ANO, ELEICAO_GERAL, MUN_SP_A))
    conn.execute(
        """insert into public.ingestao_cargas (fonte, conjunto, ano, url, status, concluida_em)
           values ('TSE', 'votacao_candidato_munzona', %s, 'https://exemplo.invalid/ficticio.zip', 'concluida', now())""",
        (ANO,))


@pytest.fixture
def as_user(db_url):
    """Abre uma transação como `authenticated` com as claims do usuário (igual ao PostgREST/API)."""
    conns = []

    def _open(nome: str | None, role: str = "authenticated") -> psycopg.Connection:
        conn = psycopg.connect(db_url, row_factory=dict_row)
        conns.append(conn)
        conn.execute(f"set role {role}")
        if nome:
            conn.execute("select set_config('request.jwt.claims', %s, false)",
                         (f'{{"sub": "{USERS[nome]}", "role": "{role}"}}',))
        return conn

    yield _open
    for c in conns:
        c.rollback()
        c.close()


@pytest.fixture
def superuser(db_url):
    conn = psycopg.connect(db_url, row_factory=dict_row)
    yield conn
    conn.rollback()
    conn.close()


class FakeVerifier:
    """Substitui a chamada ao Supabase Auth: token 'tok-<nome>' => usuário <nome>."""

    def __call__(self, token: str):
        from app.auth import AuthError, AuthUser

        if not token.startswith("tok-") or token[4:] not in USERS:
            raise AuthError("Sessão inválida ou expirada.")
        nome = token[4:]
        return AuthUser(id=str(USERS[nome]), email=f"{nome}@teste.local")


@pytest.fixture
def client(db_url):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db import Database
    from app.main import create_app

    settings = Settings(database_url=db_url, supabase_url="https://exemplo.invalid",
                        supabase_anon_key="x", frontend_origins=["http://localhost:3000"],
                        rate_limit_per_minute=1000)
    app = create_app(settings, verifier=FakeVerifier(), database=Database(db_url))
    with TestClient(app) as c:
        yield c


def auth(nome: str) -> dict:
    return {"Authorization": f"Bearer tok-{nome}"}
