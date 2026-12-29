"""Conjuntos adicionais do TSE (candidaturas, bens, eleitorado, comparecimento, pesquisas) com
arquivos SINTÉTICOS no layout oficial. O layout real foi conferido com os arquivos de 2012 a 2026."""
from __future__ import annotations

import zipfile
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from ingestion import fontes
from ingestion.carga import carregar_zip

URL = "https://cdn.tse.jus.br/x.zip"


def _zip(tmp: Path, nome_zip: str, membros: dict[str, list[dict]]) -> Path:
    caminho = tmp / nome_zip
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome, linhas in membros.items():
            cab = list(linhas[0]) if linhas else ["DT_GERACAO", "ANO_ELEICAO"]
            txt = ";".join(f'"{c}"' for c in cab) + "\n"
            txt += "".join(";".join(f'"{l[c]}"' for c in cab) + "\n" for l in linhas)
            zf.writestr(nome, txt.encode("latin-1"))
    return caminho


@pytest.fixture
def adm(db_url):
    conn = psycopg.connect(db_url, autocommit=True)
    yield conn
    conn.close()


def _cand(uf, sq, cargo, nome, ue="99999"):
    return {"DT_GERACAO": "01/01/2027", "ANO_ELEICAO": "2026", "CD_ELEICAO": "9001", "DS_ELEICAO": "Geral 2026",
            "TP_ABRANGENCIA": "ESTADUAL", "SG_UF": uf, "SG_UE": ue, "NM_UE": "UE TESTE", "CD_CARGO": str(cargo),
            "DS_CARGO": "CARGO", "SQ_CANDIDATO": str(sq), "NR_CANDIDATO": "10", "NM_CANDIDATO": nome,
            "NM_URNA_CANDIDATO": nome, "NR_CPF_CANDIDATO": "12345678901", "DS_EMAIL": "a@b.c",
            "NR_TITULO_ELEITORAL_CANDIDATO": "000011112222", "NR_PARTIDO": "10", "SG_PARTIDO": "PTA",
            "DS_GENERO": "FEMININO", "DT_NASCIMENTO": "02/03/1970", "VR_DESPESA_MAX_CAMPANHA": "1.234,56",
            "DS_SIT_TOT_TURNO": "ELEITO"}


def test_candidaturas_sem_dados_sensiveis_e_presidente_nacional(adm, as_user, tmp_path):
    caminho = _zip(tmp_path, "consulta_cand_2026.zip", {
        "consulta_cand_2026_AC.csv": [_cand("AC", 7001, 3, "GOVERNADORA ACRE"), _cand("AC", 7002, 4, "VICE ACRE")],
        "consulta_cand_2026_BR.csv": [_cand("BR", 7003, 1, "PRESIDENTA", ue="BR")],
        "consulta_cand_2026_BRASIL.csv": [_cand("AC", 7001, 3, "GOVERNADORA ACRE")],
    })
    res = {r.uf: r for r in carregar_zip(adm, "consulta_cand", caminho, URL, None, None)}
    assert {k: (r.status, r.total_banco) for k, r in res.items()} == {"AC": ("concluida", 2), "BR": ("concluida", 1)}
    linha = adm.execute("select vr_despesa_max_campanha, dt_nascimento::text, sg_uf from public.candidaturas "
                        "where ano = 2026 and sq_candidato = 7001").fetchone()
    assert linha == (Decimal("1234.56"), "1970-03-02", "AC")
    cols = {r[0] for r in adm.execute("select column_name from information_schema.columns "
                                      "where table_name = 'candidaturas'")}
    assert not cols & {"nr_cpf_candidato", "ds_email", "nm_email", "nr_titulo_eleitoral_candidato"}
    # Vice fica só no cadastro; titular e presidente entram também na busca de candidatos.
    busca = {r[0] for r in adm.execute("select sq_candidato from public.candidatos where ano = 2026")}
    assert {7001, 7003} <= busca and 7002 not in busca
    conn = as_user("pr")
    vistos = {r["sq_candidato"] for r in conn.execute("select sq_candidato from public.candidaturas where ano = 2026")}
    assert vistos == {7003}  # usuário do PR vê o presidente (BR), não o governador do AC


def _perfil(uf, mun, zona, gen, idade, esc, qt, ano="2012", nome_ano="ANO_ELEICAO", estado_civil="1"):
    return {"DT_GERACAO": "01/01/2021", nome_ano: ano, "SG_UF": uf, "CD_MUNICIPIO": str(mun),
            "NM_MUNICIPIO": f"MUN {mun}", "NR_ZONA": str(zona), "CD_GENERO": str(gen), "DS_GENERO": "G",
            "CD_ESTADO_CIVIL": estado_civil, "CD_FAIXA_ETARIA": str(idade), "DS_FAIXA_ETARIA": "25 a 29 anos   ",
            "CD_GRAU_ESCOLARIDADE": str(esc), "DS_GRAU_ESCOLARIDADE": "E", "QT_ELEITORES_PERFIL": str(qt),
            "QT_ELEITORES_BIOMETRIA": "0", "QT_ELEITORES_DEFICIENCIA": "0"}


def test_eleitorado_arquivo_unico_nacional_soma_recortes(adm, as_user, tmp_path):
    """2012: o TSE publica um único CSV com todas as UFs; recortes fora da chave são somados."""
    caminho = _zip(tmp_path, "perfil_eleitorado_2012.zip", {"perfil_eleitorado_2012.csv": [
        _perfil("AC", 81001, 1, 2, 2529, 4, 10, estado_civil="1"),
        _perfil("AC", 81001, 1, 2, 2529, 4, 5, estado_civil="3"),   # mesmo recorte: soma
        _perfil("PR", 81002, 2, 4, 2529, -3, 7),                     # escolaridade #NE -> -1
    ]})
    res = carregar_zip(adm, "perfil_eleitorado", caminho, URL, None, None)
    assert [(r.uf, r.status, r.total_banco) for r in res] == [(None, "concluida", 22)]
    assert adm.execute("select qt_eleitores from public.perfil_eleitorado where ano = 2012 and sg_uf = 'AC' "
                       "and cd_municipio_tse = 81001").fetchone()[0] == 15
    # Recarregar só o PR não apaga o AC.
    res = carregar_zip(adm, "perfil_eleitorado", caminho, URL, None, None, {"PR"})
    assert res[0].total_banco == 7
    assert adm.execute("select sum(qt_eleitores) from public.perfil_eleitorado where ano = 2012 "
                       "and cd_municipio_tse in (81001, 81002)").fetchone()[0] == 22
    conn = as_user("pr")
    ufs = {r["sg_uf"] for r in conn.execute("select sg_uf from public.perfil_eleitorado where ano = 2012")}
    assert ufs <= {"PR"}


def test_bens_e_pesquisa_br_vazio(adm, tmp_path):
    bens = [{"DT_GERACAO": "x", "ANO_ELEICAO": "2026", "CD_ELEICAO": "9001", "SG_UF": "AC", "SG_UE": "AC",
             "SQ_CANDIDATO": "7001", "NR_ORDEM_BEM_CANDIDATO": str(i), "CD_TIPO_BEM_CANDIDATO": "13",
             "DS_TIPO_BEM_CANDIDATO": "Terreno", "DS_BEM_CANDIDATO": "LOTE", "VR_BEM_CANDIDATO": v}
            for i, v in enumerate(["80000,00", "1.500,25"], start=1)]
    r = carregar_zip(adm, "bem_candidato", _zip(tmp_path, "bem_candidato_2026.zip",
                                                {"bem_candidato_2026_AC.csv": bens}), URL, None, None)[0]
    assert r.status == "concluida" and r.total_banco == Decimal("81500.25")

    pesq = [{"DT_GERACAO": "x", "AA_ELEICAO": "2026", "CD_ELEICAO": "11", "SG_UF": "AC", "SG_UE": "AC",
             "NM_UE": "ACRE", "NR_PROTOCOLO_REGISTRO": "AC000012026", "DT_REGISTRO": "2026-08-01 10:00:00",
             "NM_EMPRESA": "INSTITUTO", "DS_CARGO": "Governador", "QT_ENTREVISTADO": "800", "VR_PESQUISA": "15000,00"}]
    res = carregar_zip(adm, "pesquisa_eleitoral", _zip(tmp_path, "pesquisa_eleitoral_2026.zip", {
        "pesquisa_eleitoral_2026_AC.csv": pesq, "pesquisa_eleitoral_2026_BR.csv": []}), URL, None, None)
    assert {r.uf: r.status for r in res} == {"AC": "concluida", "BR": "concluida"}
    assert adm.execute("select dt_registro::text, vr_pesquisa from public.pesquisas_eleitorais "
                       "where nr_protocolo_registro = 'AC000012026'").fetchone() == ("2026-08-01", Decimal("15000.00"))


def test_grupos_e_catalogo():
    assert set(fontes.GRUPOS["todos"]) >= {"consulta_cand", "perfil_eleitorado", "pesquisa_eleitoral",
                                           "votacao_candidato_munzona"}
    assert {"votacao_secao", "eleitorado_local_votacao", "foto_cand"} <= set(fontes.GRUPOS["todos"])
    assert fontes.url_padrao("perfil_comparecimento_abstencao", 2024).endswith(
        "/perfil_comparecimento_abstencao/perfil_comparecimento_abstencao_2024.zip")


def test_todas_as_tabelas_publicas_tem_rls(adm):
    sem = adm.execute("""select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
                          where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relrowsecurity""").fetchall()
    assert sem == []


def test_contas_layout_antigo_e_novo_sem_cpf(adm, tmp_path):
    antigo = [{"Data e hora": "15/05/201313:41:02", "Sequencial Candidato": "8001", "UF": "AC", "Numero UE": "01392",
               "Sigla  Partido": "PTA", "Cargo": "Vereador", "Nome candidato": "FULANA",
               "CPF do candidato": "23325330282", "CPF/CNPJ do doador": cpf_cnpj, "Nome do doador": "DOADOR",
               "Data da receita": "01/09/2012", "Valor receita": valor, "Tipo receita": "Recursos de pessoas físicas",
               "Fonte recurso": "Outros"}
              for cpf_cnpj, valor in [("12345678901", "100,50"), ("05378153000190", "1000")]]
    novo = [{"DT_GERACAO": "x", "AA_ELEICAO": "2024", "ST_TURNO": t, "TP_PRESTACAO_CONTAS": "FINAL", "SG_UF": "AC",
             "SG_UE": "01392", "SQ_CANDIDATO": "8002", "NR_CPF_CANDIDATO": "-4", "SQ_RECEITA": "555",
             "NR_CPF_CNPJ_DOADOR": "12345678901", "NM_DOADOR": "PESSOA", "VR_RECEITA": "134,82",
             "DT_RECEITA": "16/08/2024"} for t in ("1", "2")]  # mesma receita em duas prestações
    r1 = carregar_zip(adm, "receitas_candidatos", _zip(tmp_path, "prestacao_final_2012.zip", {
        "receitas_candidatos_2012_AC.txt": antigo, "receitas_partidos_2012_AC.txt": antigo,
        "receitas_candidatos_2012_brasil.txt": antigo}), URL, None, None)
    r2 = carregar_zip(adm, "receitas_candidatos", _zip(tmp_path, "prestacao_de_contas_eleitorais_candidatos_2024.zip", {
        "receitas_candidatos_2024_AC.csv": novo, "receitas_candidatos_doador_originario_2024_AC.csv": novo}),
        URL, None, None)
    assert [(r.uf, r.status, r.total_banco) for r in r1 + r2] == [("AC", "concluida", 2), ("AC", "concluida", 1)]
    linhas = adm.execute("""select ano, vr_receita, nr_cnpj_doador from public.receitas_candidatos
                             where sq_candidato in (8001, 8002) order by ano, vr_receita""").fetchall()
    assert linhas == [(2012, Decimal("100.50"), None), (2012, Decimal("1000.00"), "05378153000190"),
                      (2024, Decimal("134.82"), None)]  # CPF de pessoa física não é gravado
    assert fontes.url_padrao("despesas_candidatos", 2016).endswith("/prestacao_contas/prestacao_contas_final_2016.zip")
