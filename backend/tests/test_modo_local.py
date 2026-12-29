"""Modo "banco no próprio servidor" (Oracle): login no Supabase, dados neste PostgreSQL.

Reproduz o que deploy/servidor/instalar.sh faz: papéis criados pelo superusuário, banco com
DONO SEM SUPERUSUÁRIO, migrações aplicadas por migrar.py --local, API espelhando usuários."""
from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from conftest import ADMIN_URL, FakeVerifier, banco_indisponivel
from migrar import migrar

PAPEIS = Path(__file__).resolve().parents[2] / "deploy" / "servidor" / "papeis.sql"
DB, DONO, SENHA = "politicai_local_teste", "politicai_local_dono", "senha_de_teste_local"
NOVO = uuid.UUID("00000000-0000-0000-0000-0000000000c1")
OUTRO = uuid.UUID("00000000-0000-0000-0000-0000000000c2")


@pytest.fixture(scope="module")
def url_dono():
    try:
        su = psycopg.connect(ADMIN_URL, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as exc:
        banco_indisponivel(exc)
    su.execute(f"drop database if exists {DB} with (force)")
    su.execute(f"drop role if exists {DONO}")
    su.execute(PAPEIS.read_text(encoding="utf-8"))
    su.execute(f"create role {DONO} login nosuperuser nocreaterole password '{SENHA}'")
    su.execute(f"create database {DB} owner {DONO}")
    su.execute(f"grant anon, authenticated, service_role to {DONO}")
    su.close()
    url = psycopg.conninfo.make_conninfo(ADMIN_URL, dbname=DB, user=DONO, password=SENHA)
    with psycopg.connect(url, autocommit=True) as conn:
        aplicadas = migrar(conn, local=True)
        esperadas = 1 + len(list((Path(__file__).resolve().parents[2] / "supabase" / "migrations").glob("*.sql")))
        assert aplicadas[0] == "00000000000000_auth_local.sql" and len(aplicadas) == esperadas
        assert migrar(conn, local=True) == []  # idempotente
        conn.execute("insert into public.eleicoes (ano, cd_eleicao, ds_eleicao) values (2024, 77, 'Ficticia')")
        conn.execute("insert into public.municipios_tse (cd_municipio_tse, uf, nome) values "
                     "(1, 'RS', 'CIDADE RS'), (2, 'BA', 'CIDADE BA')")
    return url


@pytest.fixture
def client_local(url_dono):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db import Database
    from app.main import create_app

    import conftest
    conftest.USERS.setdefault("local_novo", NOVO)
    conftest.USERS.setdefault("local_outro", OUTRO)
    settings = Settings(database_url=url_dono, supabase_url="https://exemplo.invalid", supabase_anon_key="x",
                        frontend_origins=["https://site.exemplo"], rate_limit_per_minute=1000, auth_users_sync=True)
    app = create_app(settings, verifier=FakeVerifier(), database=Database(url_dono, sync_auth_users=True))
    with TestClient(app) as c:
        yield c


def test_dono_nao_e_superusuario(url_dono):
    with psycopg.connect(url_dono) as conn:
        assert conn.execute("select rolsuper from pg_roles where rolname = current_user").fetchone()[0] is False


def test_primeiro_acesso_espelha_usuario_e_cria_perfil(client_local, url_dono):
    h = {"Authorization": "Bearer tok-local_novo"}
    me = client_local.get("/me", headers=h).json()
    assert me["uf"] is None and me["email"] == "local_novo@teste.local"
    assert client_local.post("/me/uf", json={"uf": "RS", "confirmacao": True}, headers=h).status_code == 200
    assert client_local.post("/me/uf", json={"uf": "BA", "confirmacao": True}, headers=h).status_code == 403
    nomes = [m["nome"] for m in client_local.get("/municipios", headers=h).json()]
    assert nomes == ["CIDADE RS"]
    assert client_local.get("/municipios", params={"uf": "BA"}, headers=h).status_code == 403


def test_dono_do_banco_tambem_nao_altera_uf(client_local, url_dono):
    h = {"Authorization": "Bearer tok-local_outro"}
    client_local.get("/me", headers=h)
    assert client_local.post("/me/uf", json={"uf": "BA", "confirmacao": True}, headers=h).status_code == 200
    with psycopg.connect(url_dono, row_factory=dict_row) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permanente"):
            conn.execute("update public.profiles set uf = 'SP', uf_confirmed_at = now() where user_id = %s", (OUTRO,))


def test_espelho_nao_e_acessivel_a_usuarios(url_dono):
    with psycopg.connect(url_dono) as conn:
        conn.execute("set role authenticated")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("insert into auth.users (id, email) values (gen_random_uuid(), 'x@x')")
