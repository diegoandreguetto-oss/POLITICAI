"""Testes da API (FastAPI) contra o PostgreSQL real com RLS."""
from __future__ import annotations

import io

from openpyxl import load_workbook

from conftest import ANO, ELEICAO_GERAL, MUN_PR_A, MUN_SP_A, USERS, auth


def test_sem_token_401(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer invalido"}).status_code == 401


def test_me(client):
    r = client.get("/me", headers=auth("pr"))
    assert r.status_code == 200
    assert r.json()["uf"] == "PR" and r.json()["admin"] is False


def test_fluxo_escolha_de_uf(client):
    h = auth("novo_api")
    assert client.get("/candidatos", params={"ano": ANO}, headers=h).status_code == 403
    assert client.post("/me/uf", json={"uf": "MG", "confirmacao": False}, headers=h).status_code == 400
    r = client.post("/me/uf", json={"uf": "mg", "confirmacao": True}, headers=h)
    assert r.status_code == 200 and r.json()["uf"] == "MG"
    r = client.post("/me/uf", json={"uf": "SP", "confirmacao": True}, headers=h)
    assert r.status_code == 403
    assert client.get("/me", headers=h).json()["uf"] == "MG"


def test_parametro_uf_de_outro_estado_negado(client):
    for rota in ("/candidatos", "/municipios"):
        r = client.get(rota, params={"ano": ANO, "uf": "SP"}, headers=auth("pr"))
        assert r.status_code == 403, rota


def test_busca_candidatos_somente_pr_e_nacionais(client):
    r = client.get("/candidatos", params={"ano": ANO}, headers=auth("pr"))
    assert r.status_code == 200
    nomes = {c["nm_urna_candidato"] for c in r.json()["itens"]}
    assert "GOVERNADOR SP UM" not in nomes and "GOVERNADOR PR UM" in nomes and "PRESIDENTE UM" in nomes


def test_busca_por_nome_sem_acento(client):
    r = client.get("/candidatos", params={"ano": ANO, "nome": "jose"}, headers=auth("pr"))
    assert [c["nm_urna_candidato"] for c in r.json()["itens"]] == ["DEPUTADO PR JOSÉ"]


def test_paginacao(client):
    r = client.get("/candidatos", params={"ano": ANO, "page_size": 2, "page": 2}, headers=auth("pr"))
    corpo = r.json()
    assert corpo["total"] == 6 and len(corpo["itens"]) == 2


def test_ranking_governador_pr(client):
    r = client.get("/ranking", params={"ano": ANO, "cd_eleicao": ELEICAO_GERAL, "cd_cargo": 3}, headers=auth("pr"))
    assert r.status_code == 200
    itens = r.json()["itens"]
    assert [(i["nm_urna_candidato"], i["votos"]) for i in itens] == [
        ("GOVERNADOR PR UM", 750), ("GOVERNADOR PR DOIS", 550)]
    assert float(itens[0]["pct_votos_nominais"]) == round(100 * 750 / 1300, 2)


def test_ranking_municipal_exige_municipio(client):
    r = client.get("/ranking", params={"ano": ANO, "cd_eleicao": ELEICAO_GERAL, "cd_cargo": 11}, headers=auth("pr"))
    assert r.status_code == 400


def test_candidato_de_outra_uf_nao_encontrado(client):
    assert client.get(f"/candidatos/{ANO}/2001", headers=auth("pr")).status_code == 404


def test_presidente_mostra_so_votos_da_uf(client):
    r = client.get(f"/candidatos/{ANO}/3001", headers=auth("pr"))
    assert r.status_code == 200
    turnos = {t["nr_turno"]: t for t in r.json()["turnos"]}
    assert turnos[1]["votos"] == 500 and turnos[2]["votos"] == 520
    assert all(m["cd_municipio_tse"] != MUN_SP_A for m in r.json()["municipios"])


def test_partidos_inclui_legenda_so_da_uf(client):
    r = client.get("/partidos", params={"ano": ANO, "cd_eleicao": ELEICAO_GERAL, "cd_cargo": 6}, headers=auth("pr"))
    pta = next(i for i in r.json()["itens"] if i["sg_partido"] == "PTA")
    assert pta["votos_nominais"] == 70 and pta["votos_legenda"] == 15 and pta["votos_total"] == 85


def test_totais(client):
    r = client.get("/totais", params={"ano": ANO, "cd_eleicao": ELEICAO_GERAL, "cd_cargo": 3}, headers=auth("pr"))
    t = r.json()
    assert t["disponivel"] and t["comparecimento"] == 1000 and t["votos_validos"] == 900


def test_relatorios_respeitam_uf(client):
    params = {"ano": ANO, "cd_eleicao": ELEICAO_GERAL, "cd_cargo": 3}
    csv = client.get("/relatorios/ranking", params=params | {"formato": "csv"}, headers=auth("pr"))
    assert csv.status_code == 200
    texto = csv.content.decode("utf-8-sig")
    assert "GOVERNADOR PR UM" in texto and "SP UM" not in texto
    assert "Fonte" in texto and "Dados atualizados em" in texto

    xlsx = client.get("/relatorios/ranking", params=params | {"formato": "xlsx"}, headers=auth("pr"))
    wb = load_workbook(io.BytesIO(xlsx.content))
    valores = [c.value for row in wb.active.iter_rows() for c in row if c.value]
    assert "GOVERNADOR PR UM" in valores and "GOVERNADOR SP UM" not in valores

    pdf = client.get("/relatorios/ranking", params=params | {"formato": "pdf"}, headers=auth("pr"))
    assert pdf.content.startswith(b"%PDF")

    outro = client.get("/relatorios/ranking", params=params | {"uf": "SP"}, headers=auth("pr"))
    assert outro.status_code == 403


def test_relatorio_candidato_de_outra_uf(client):
    r = client.get("/relatorios/candidato", params={"ano": ANO, "sq_candidato": 2001}, headers=auth("pr"))
    assert r.status_code == 404


def test_usuario_bloqueado(client):
    assert client.get("/candidatos", params={"ano": ANO}, headers=auth("bloqueado")).status_code == 403


def test_rotas_admin_negadas_a_usuario_comum(client):
    h = auth("pr")
    assert client.get("/admin/usuarios", headers=h).status_code == 403
    assert client.get("/admin/auditoria", headers=h).status_code == 403
    r = client.post(f"/admin/usuarios/{USERS['sp']}/uf", json={"uf": "PR", "justificativa": "x" * 20}, headers=h)
    assert r.status_code == 403


def test_admin_precisa_escolher_uf_e_ve_qualquer_uma(client):
    h = auth("admin")
    assert client.get("/candidatos", params={"ano": ANO}, headers=h).status_code == 400
    r = client.get("/ranking", params={"ano": ANO, "cd_eleicao": ELEICAO_GERAL, "cd_cargo": 3, "uf": "SP"}, headers=h)
    assert [i["votos"] for i in r.json()["itens"]] == [9000, 7000]


def test_admin_lista_usuarios_e_cargas(client):
    h = auth("admin")
    usuarios = client.get("/admin/usuarios", headers=h).json()
    assert any(u["email"] == "pr@teste.local" for u in usuarios)
    assert client.get("/admin/cargas", headers=h).status_code == 200


def test_admin_troca_uf_e_auditoria(client):
    h = auth("admin")
    alvo = USERS["novo_api"]
    curta = client.post(f"/admin/usuarios/{alvo}/uf", json={"uf": "PR", "justificativa": "curta"}, headers=h)
    assert curta.status_code == 422
    r = client.post(f"/admin/usuarios/{alvo}/uf",
                    json={"uf": "PR", "justificativa": "Correção solicitada pelo usuário com comprovante"}, headers=h)
    assert r.status_code == 200, r.text
    audit = client.get("/admin/auditoria", headers=h).json()
    assert audit[0]["user_email"] == "novo_api@teste.local" and audit[0]["uf_depois"] == "PR"


def test_municipios_da_uf(client):
    r = client.get("/municipios", headers=auth("pr"))
    assert {m["cd_municipio_tse"] for m in r.json()} == {MUN_PR_A, 77771}


def test_cors_restrito(client):
    r = client.options("/me", headers={"Origin": "https://malicioso.example", "Access-Control-Request-Method": "GET"})
    assert r.headers.get("access-control-allow-origin") is None
