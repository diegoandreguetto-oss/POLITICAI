"""Segurança no PostgreSQL: o que um usuário consegue fazer acessando o banco DIRETAMENTE
(como faria via PostgREST com a chave pública), sem passar pela API."""
from __future__ import annotations

import threading
import time

import psycopg
import pytest

from conftest import ANO, USERS


def _uf_dos_votos(conn) -> set[str]:
    return {r["sg_uf"].strip() for r in conn.execute("select distinct sg_uf from public.votos_candidato_munzona")}


def test_usuario_pr_so_ve_votos_do_pr(as_user):
    conn = as_user("pr")
    assert _uf_dos_votos(conn) == {"PR"}
    assert conn.execute("select count(*) as n from public.votos_candidato_munzona where sg_uf = 'SP'").fetchone()["n"] == 0
    # Agregação indireta também não enxerga SP.
    total = conn.execute("select sum(qt_votos_nominais) as t from public.votos_candidato_munzona").fetchone()["t"]
    assert total == 600 + 150 + 300 + 250 + 500 + 400 + 520 + 430 + 70 + 30


@pytest.mark.parametrize("tabela", ["votos_partido_munzona", "detalhe_votacao_munzona", "municipios_tse"])
def test_outras_tabelas_restritas_a_uf(as_user, tabela):
    conn = as_user("sp")
    col = "uf" if tabela == "municipios_tse" else "sg_uf"
    ufs = {r["u"].strip() for r in conn.execute(f"select distinct {col} as u from public.{tabela}")}
    assert ufs == {"SP"}


def test_candidatos_da_uf_e_nacionais(as_user):
    conn = as_user("pr")
    ufs = {r["sg_uf"].strip() for r in conn.execute("select distinct sg_uf from public.candidatos")}
    assert ufs == {"PR", "BR"}


def test_particao_nao_acessivel_diretamente(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(f"select * from public.votos_candidato_munzona_{ANO}")


def test_usuario_sem_uf_nao_ve_nada(as_user):
    conn = as_user("sem_uf")
    assert conn.execute("select count(*) as n from public.votos_candidato_munzona").fetchone()["n"] == 0
    assert conn.execute("select count(*) as n from public.candidatos").fetchone()["n"] == 0
    assert conn.execute("select count(*) as n from public.eleicoes").fetchone()["n"] == 0


def test_usuario_bloqueado_nao_ve_nada(as_user):
    conn = as_user("bloqueado")
    assert conn.execute("select count(*) as n from public.votos_candidato_munzona").fetchone()["n"] == 0


def test_anon_nao_le_dados_nem_escolhe_uf(as_user):
    conn = as_user(None, role="anon")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select * from public.votos_candidato_munzona")
    conn.rollback()
    conn.execute("set role anon")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select public.select_my_uf('PR')")


def test_usuario_nao_altera_propria_uf_por_update(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("update public.profiles set uf = 'SP' where user_id = auth.uid()")


def test_usuario_nao_insere_nem_apaga_perfil(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("delete from public.profiles where user_id = auth.uid()")


def test_select_my_uf_so_funciona_uma_vez(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permanente"):
        conn.execute("select public.select_my_uf('SP')")


def test_select_my_uf_rejeita_uf_invalida(as_user):
    conn = as_user("novo")
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        conn.execute("select public.select_my_uf('XX')")


def test_usuario_nao_se_promove_a_admin(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("insert into public.admins (user_id) values (auth.uid())")


def test_usuario_nao_escreve_dados_eleitorais(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("update public.votos_candidato_munzona set qt_votos_nominais = 0")


def test_service_role_nao_altera_uf_sem_auditoria(as_user):
    conn = as_user(None, role="service_role")
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permanente"):
        conn.execute("update public.profiles set uf = 'SP', uf_confirmed_at = now() where user_id = %s",
                     (USERS["pr"],))


def test_nem_superusuario_altera_uf_sem_auditoria(superuser):
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permanente"):
        superuser.execute("update public.profiles set uf = 'SP', uf_confirmed_at = now() where user_id = %s",
                          (USERS["pr"],))


def test_usuario_comum_nao_usa_funcao_administrativa(as_user):
    conn = as_user("pr")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select public.admin_change_uf(%s, 'SP', 'justificativa longa o suficiente')", (USERS["sp"],))


def test_usuario_comum_nao_le_auditoria_nem_lista_usuarios(as_user):
    conn = as_user("pr")
    assert conn.execute("select count(*) as n from public.uf_change_audit").fetchone()["n"] == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select * from public.admin_list_users()")


def test_admin_troca_uf_com_auditoria_e_auditoria_imutavel(as_user):
    conn = as_user("admin")
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        conn.execute("select public.admin_change_uf(%s, 'SC', 'curta')", (USERS["sp"],))
    conn = as_user("admin")  # nova transação (a anterior abortou)
    audit = conn.execute(
        "select * from public.admin_change_uf(%s, 'SC', 'Mudança de domicílio comprovada por documento')",
        (USERS["sp"],)).fetchone()
    assert audit["uf_before"] == "SP" and audit["uf_after"] == "SC"
    assert audit["admin_id"] == USERS["admin"]
    perfil = conn.execute("select uf from public.profiles where user_id = %s", (USERS["sp"],)).fetchone()
    assert perfil["uf"] == "SC"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("update public.uf_change_audit set justificativa = 'apagando rastros!!!!!'")
    # rollback: mantém o banco de teste com SP para os demais testes


def test_auditoria_imutavel_ate_para_superusuario(superuser):
    superuser.execute(
        """insert into public.uf_change_audit (admin_id, user_id, uf_before, uf_after, justificativa)
           values (%s, %s, 'PR', 'SC', 'registro de teste com justificativa')""",
        (USERS["admin"], USERS["pr"]))
    for sql in ("update public.uf_change_audit set justificativa = 'xxxxxxxxxxxxxxxxxxxxx'",
                "delete from public.uf_change_audit",
                "truncate public.uf_change_audit"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            superuser.execute(sql)
        superuser.rollback()


def test_admin_nao_altera_propria_uf(as_user):
    conn = as_user("admin")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select public.admin_change_uf(%s, 'SP', 'justificativa longa o suficiente')",
                     (USERS["admin"],))


def test_escolha_de_uf_concorrente_so_uma_vence(db_url):
    """Duas requisições simultâneas de escolha de UF: apenas a primeira grava."""
    uid = USERS["novo"]
    claims = f'{{"sub": "{uid}", "role": "authenticated"}}'
    c1 = psycopg.connect(db_url)
    c2 = psycopg.connect(db_url)
    resultado = {}
    try:
        for c in (c1, c2):
            c.execute("set role authenticated")
            c.execute("select set_config('request.jwt.claims', %s, false)", (claims,))
        c1.execute("select public.select_my_uf('RS')")  # transação aberta, sem commit

        def segunda():
            try:
                c2.execute("select public.select_my_uf('BA')")
                c2.commit()
                resultado["c2"] = "ok"
            except psycopg.Error as exc:
                c2.rollback()
                resultado["c2"] = type(exc).__name__

        t = threading.Thread(target=segunda)
        t.start()
        time.sleep(0.5)
        c1.commit()
        t.join(10)
        assert resultado["c2"] == "InsufficientPrivilege"
        uf = c1.execute("select uf from public.profiles where user_id = %s", (uid,)).fetchone()[0]
        assert uf == "RS"
    finally:
        c1.close()
        c2.close()
