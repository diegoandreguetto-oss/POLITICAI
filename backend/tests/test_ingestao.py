"""Ingestão TSE/IBGE com arquivos SINTÉTICOS no layout publicado pelo TSE
(CSV ';', Latin-1, cabeçalho). Não substitui o teste com o arquivo oficial, que deve ser
rodado com acesso à internet (ver docs/GUIA_PUBLICACAO_WINDOWS.md)."""
from __future__ import annotations

import zipfile
from pathlib import Path

import psycopg
import pytest

from ingestion import fontes, ibge
from ingestion.carga import carregar_zip
from ingestion.leitor import LeituraError, membros_csv

CAB = ["DT_GERACAO", "HH_GERACAO", "ANO_ELEICAO", "CD_TIPO_ELEICAO", "NM_TIPO_ELEICAO", "NR_TURNO", "CD_ELEICAO",
       "DS_ELEICAO", "DT_ELEICAO", "TP_ABRANGENCIA", "SG_UF", "SG_UE", "NM_UE", "CD_MUNICIPIO", "NM_MUNICIPIO",
       "NR_ZONA", "CD_CARGO", "DS_CARGO", "SQ_CANDIDATO", "NR_CANDIDATO", "NM_CANDIDATO", "NM_URNA_CANDIDATO",
       "NM_SOCIAL_CANDIDATO", "DS_SITUACAO_CANDIDATURA", "NR_PARTIDO", "SG_PARTIDO", "NM_PARTIDO",
       "ST_VOTO_EM_TRANSITO", "QT_VOTOS_NOMINAIS", "DS_SIT_TOT_TURNO"]


def _linha(uf, mun, nome_mun, zona, cargo, sq, nr, nome, votos, transito="N", ano="2018"):
    v = ["01/01/2019", "10:00:00", ano, "2", "ELEIÇÃO ORDINÁRIA", "1", "8888", "Eleição Geral Sintética",
         "07/10/2018", "E", uf, uf, "ESTADO", str(mun), nome_mun, str(zona), str(cargo), "Governador", str(sq),
         str(nr), nome, nome, "#NULO#", "APTO", "10", "PTA", "PARTIDO A", transito, str(votos), "ELEITO"]
    return ";".join(f'"{x}"' for x in v)


def _zip(tmp: Path, membros: dict[str, list[str]]) -> Path:
    caminho = tmp / "votacao_candidato_munzona_2018.zip"
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome, linhas in membros.items():
            conteudo = ";".join(f'"{c}"' for c in CAB) + "\n" + "\n".join(linhas) + "\n"
            zf.writestr(nome, conteudo.encode("latin-1"))
    return caminho


@pytest.fixture
def adm(db_url):
    conn = psycopg.connect(db_url, autocommit=True)
    yield conn
    conn.close()


def _arquivo_padrao(tmp_path):
    ac = [
        _linha("AC", 1392, "RIO BRANCO", 1, 3, 50001, 10, "CANDIDATO ACRE ÚM", 100),
        _linha("AC", 1392, "RIO BRANCO", 1, 3, 50001, 10, "CANDIDATO ACRE ÚM", 5, transito="S"),
        _linha("AC", 1392, "RIO BRANCO", 1, 3, 50002, 20, "CANDIDATO ACRE DOIS", 80),
        _linha("AC", 1392, "RIO BRANCO", 1, 3, 50003, 30, "SEM VOTOS", "abc"),  # inválida -> quarentena
    ]
    rr = [_linha("RR", 3018, "BOA VISTA", 1, 3, 60001, 10, "CANDIDATO RORAIMA", 70)]
    return _zip(tmp_path, {
        "votacao_candidato_munzona_2018_AC.csv": ac,
        "votacao_candidato_munzona_2018_RR.csv": rr,
        # Agregado nacional: deve ser ignorado (senão os votos dobrariam).
        "votacao_candidato_munzona_2018_BRASIL.csv": ac + rr,
        "leiame.pdf": [],
    })


def test_carga_reconciliada_quarentena_e_idempotente(adm, tmp_path):
    caminho = _arquivo_padrao(tmp_path)
    url = "https://cdn.tse.jus.br/estatistica/sead/odsele/votacao_candidato_munzona/votacao_candidato_munzona_2018.zip"
    res = carregar_zip(adm, "votacao_candidato_munzona", caminho, url, "abc", 123)
    por_uf = {r.uf: r for r in res}
    assert set(por_uf) == {"AC", "RR"}
    ac = por_uf["AC"]
    assert ac.status == "concluida", ac.erro
    assert (ac.linhas_lidas, ac.linhas_carregadas, ac.linhas_quarentena) == (4, 3, 1)
    assert ac.total_arquivo == ac.total_banco == 185

    votos = adm.execute("""select sq_candidato, qt_votos_nominais from public.votos_candidato_munzona
                            where ano = 2018 and sg_uf = 'AC' order by sq_candidato""").fetchall()
    assert votos == [(50001, 105), (50002, 80)]  # voto em trânsito somado
    nome = adm.execute("select nm_busca from public.candidatos where ano = 2018 and sq_candidato = 50001").fetchone()
    assert nome[0] == "candidato acre um candidato acre um"
    assert adm.execute("select count(*) from public.ingestao_quarentena where carga_id = %s",
                       (ac.carga_id,)).fetchone()[0] == 1

    # Reprocessar: mesmo resultado, carga anterior marcada como substituída.
    res2 = carregar_zip(adm, "votacao_candidato_munzona", caminho, url, "abc", 123, {"AC"})
    assert res2[0].status == "concluida"
    assert adm.execute("""select sum(qt_votos_nominais) from public.votos_candidato_munzona
                           where ano = 2018 and sg_uf = 'AC'""").fetchone()[0] == 185
    assert adm.execute("select status from public.ingestao_cargas where id = %s", (ac.carga_id,)).fetchone()[0] \
        == "substituida"


def test_dados_carregados_respeitam_rls(adm, as_user, tmp_path):
    carregar_zip(adm, "votacao_candidato_munzona", _arquivo_padrao(tmp_path), "https://cdn.tse.jus.br/x.zip", None, None)
    conn = as_user("pr")
    assert conn.execute("select count(*) as n from public.votos_candidato_munzona where ano = 2018").fetchone()["n"] == 0


def test_uf_divergente_do_arquivo_vai_para_quarentena(adm, tmp_path):
    caminho = _zip(tmp_path, {"votacao_candidato_munzona_2018_AP.csv": [
        _linha("AP", 6050, "MACAPA", 1, 3, 70001, 10, "CANDIDATO AMAPA", 10),
        _linha("PA", 4278, "BELEM", 1, 3, 70002, 20, "INTRUSO", 999)]})
    r = carregar_zip(adm, "votacao_candidato_munzona", caminho, "https://cdn.tse.jus.br/x.zip", None, None)[0]
    assert r.status == "concluida" and r.linhas_quarentena == 1 and r.total_banco == 10


def test_zip_com_caminho_malicioso(tmp_path):
    caminho = tmp_path / "ruim.zip"
    with zipfile.ZipFile(caminho, "w") as zf:
        zf.writestr("../../fora_AC.csv", "x")
    with zipfile.ZipFile(caminho) as zf, pytest.raises(LeituraError):
        membros_csv(zf)


def test_sem_cabecalho_falha_com_mensagem(adm, tmp_path):
    caminho = tmp_path / "antigo.zip"
    with zipfile.ZipFile(caminho, "w") as zf:
        zf.writestr("votacao_candidato_munzona_2012_AC.txt", '"01/01/2013";"2012";"x"\n'.encode("latin-1"))
    r = carregar_zip(adm, "votacao_candidato_munzona", caminho, "https://cdn.tse.jus.br/x.zip", None, None)[0]
    assert r.status == "falhou" and "cabeçalho" in r.erro


@pytest.mark.parametrize("url", ["http://cdn.tse.jus.br/a.zip", "https://tse.jus.br.evil.com/a.zip",
                                 "https://exemplo.com/a.zip"])
def test_urls_fora_das_fontes_oficiais(url):
    with pytest.raises(fontes.FonteError):
        fontes.validar_url(url)


def test_url_padrao():
    assert fontes.url_padrao("votacao_candidato_munzona", 2024) == \
        "https://cdn.tse.jus.br/estatistica/sead/odsele/votacao_candidato_munzona/votacao_candidato_munzona_2024.zip"
    assert fontes.url_padrao("votacao_secao", 2022, "pr").endswith("votacao_secao_2022_PR.zip")


def test_ibge_validacao_e_vinculo(adm):
    codigos = {r[0]: r[1] for r in adm.execute("select codigo_ibge, sigla from public.ufs")}
    dados = [{"id": cod * 100000 + 1, "nome": f"Município {sigla}",
              "microrregiao": {"mesorregiao": {"UF": {"sigla": sigla}}}} for cod, sigla in codigos.items()]
    dados.append({"id": 1200401, "nome": "Rio Branco", "microrregiao": {"mesorregiao": {"UF": {"sigla": "AC"}}}})
    resumo = ibge.importar(adm, dados)
    assert resumo["total"] == 28 and resumo["por_uf"]["AC"] == 2
    adm.execute("insert into public.municipios_tse (cd_municipio_tse, uf, nome) values (1392, 'AC', 'RIO BRANCO') "
                "on conflict do nothing")
    ibge.vincular_tse_ibge(adm)
    assert adm.execute("select codigo_ibge from public.municipios_tse where cd_municipio_tse = 1392").fetchone()[0] \
        == 1200401

    ruim = [{"id": 4100001, "nome": "X", "microrregiao": {"mesorregiao": {"UF": {"sigla": "SC"}}}}]
    with pytest.raises(ValueError):
        ibge.validar_municipios(ruim, codigos)


def test_arquivo_br_carrega_presidente_sem_apagar_a_uf(adm, tmp_path):
    """Eleição geral: o ZIP do TSE traz "_BR.csv" com os votos para presidente de todas as UFs
    (e do exterior, ZZ); os arquivos por UF não trazem presidente. Nenhum deve apagar o outro."""
    caminho = _zip(tmp_path, {
        "votacao_candidato_munzona_2018_BR.csv": [
            _linha("AC", 1392, "RIO BRANCO", 1, 1, 90001, 17, "PRESIDENTE UM", 300),
            _linha("RR", 3018, "BOA VISTA", 1, 1, 90001, 17, "PRESIDENTE UM", 200),
            _linha("ZZ", 29539, "LISBOA", 1, 1, 90001, 17, "PRESIDENTE UM", 7),
            _linha("RR", 3018, "BOA VISTA", 1, 3, 90009, 99, "GOVERNADOR NO ARQUIVO BR", 1),  # -> quarentena
        ],
        "votacao_candidato_munzona_2018_AC.csv": [
            _linha("AC", 1392, "RIO BRANCO", 1, 3, 91001, 10, "GOVERNADOR ACRE", 40),
            _linha("AC", 1392, "RIO BRANCO", 1, 1, 90001, 17, "PRESIDENTE FORA DO BR", 5),  # -> quarentena
        ],
    })
    url = "https://cdn.tse.jus.br/x.zip"

    def soma(uf, cargo):
        return adm.execute("""select coalesce(sum(qt_votos_nominais), 0) from public.votos_candidato_munzona
                               where ano = 2018 and sg_uf = %s and cd_cargo = %s""", (uf, cargo)).fetchone()[0]

    res = {r.uf: r for r in carregar_zip(adm, "votacao_candidato_munzona", caminho, url, None, None)}
    assert set(res) == {"AC", "BR"}
    assert all(r.status == "concluida" for r in res.values()), [r.erro for r in res.values()]
    assert res["BR"].total_arquivo == res["BR"].total_banco == 507 and res["BR"].linhas_quarentena == 1
    assert res["AC"].linhas_quarentena == 1
    # O arquivo da UF (carregado depois do BR, em ordem alfabética) não apagou o presidente do AC.
    assert (soma("AC", 1), soma("RR", 1), soma("ZZ", 1), soma("AC", 3)) == (300, 200, 7, 40)
    assert adm.execute("select sg_uf from public.candidatos where ano = 2018 and sq_candidato = 90001").fetchone()[0] \
        == "BR"

    # Recarga só do AC: o presidente das outras UFs fica intacto; o do AC é substituído, sem duplicar.
    res2 = {r.uf: r for r in carregar_zip(adm, "votacao_candidato_munzona", caminho, url, None, None, {"AC"})}
    assert set(res2) == {"AC", "BR"} and res2["BR"].linhas_lidas == 1 and res2["BR"].total_banco == 300
    assert (soma("AC", 1), soma("RR", 1), soma("ZZ", 1), soma("AC", 3)) == (300, 200, 7, 40)


def test_vinculo_ibge_aproximado():
    from ingestion.ibge import chave_aproximada
    assert chave_aproximada("Diamante D'Oeste") == chave_aproximada("DIAMANTE D OESTE")
    assert chave_aproximada("Munhoz de Melo") == chave_aproximada("MUNHOZ DE MELLO")
    assert chave_aproximada("Pérola D'Oeste") == chave_aproximada("PÉROLA D OESTE")
    assert chave_aproximada("Curitiba") != chave_aproximada("Curitibanos")
