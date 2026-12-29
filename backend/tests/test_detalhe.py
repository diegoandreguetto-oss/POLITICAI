"""Votos por seção, locais/bairros, fotos e detalhamento: ingestão (arquivos SINTÉTICOS no layout do
TSE), RLS e API contra PostgreSQL real."""
from __future__ import annotations

import base64
import io
import zipfile

import psycopg
import pytest
from PIL import Image

from conftest import ANO, ELEICAO_GERAL, MUN_PR_A, MUN_SP_A, auth
from ingestion import fontes
from ingestion.secoes import carregar_grande

URL = "https://cdn.tse.jus.br/estatistica/sead/odsele/ficticio.zip"
CAB_SECAO = ["ANO_ELEICAO", "NM_TIPO_ELEICAO", "NR_TURNO", "CD_ELEICAO", "DS_ELEICAO", "DT_ELEICAO", "SG_UF",
             "CD_MUNICIPIO", "NM_MUNICIPIO", "NR_ZONA", "NR_SECAO", "CD_CARGO", "NR_VOTAVEL", "QT_VOTOS",
             "SQ_CANDIDATO"]
CAB_LOCAL = ["AA_ELEICAO", "NR_TURNO", "SG_UF", "CD_MUNICIPIO", "NR_ZONA", "NR_SECAO", "NR_LOCAL_VOTACAO",
             "NM_LOCAL_VOTACAO", "DS_ENDERECO", "NM_BAIRRO", "NR_CEP", "NR_LATITUDE", "NR_LONGITUDE",
             "QT_ELEITOR_SECAO"]


def _csv(cab, linhas) -> bytes:
    return "\r\n".join(";".join(f'"{v}"' for v in ln) for ln in [cab, *linhas]).encode("latin-1") + b"\r\n"


def _zip(tmp_path, nome, membros):
    caminho = tmp_path / nome
    with zipfile.ZipFile(caminho, "w") as zf:
        for k, v in membros.items():
            zf.writestr(k, v)
    return caminho


def _voto(uf, mun, zona, secao, cargo, nr, votos, sq):
    return [ANO, "Ordinária", 1, ELEICAO_GERAL, "Fictícia", "02/10/2022", uf, mun, "CIDADE", zona, secao, cargo, nr,
            votos, sq]


def _local(uf, mun, secao, local, nome, bairro, aptos=300, lat="-25,43", ano=ANO):
    return [ano, 1, uf, mun, 1, secao, local, nome, "RUA A, 1", bairro, "80000000", lat, "-49,27", aptos]


VOTOS_PR = [
    _voto("PR", MUN_PR_A, 1, 10, 3, 10, 200, 1001), _voto("PR", MUN_PR_A, 1, 11, 3, 10, 250, 1001),
    _voto("PR", MUN_PR_A, 1, 12, 3, 10, 150, 1001), _voto("PR", MUN_PR_A, 1, 10, 3, 20, 300, 1002),
    _voto("PR", MUN_PR_A, 1, 12, 3, 95, 7, -1), _voto("PR", MUN_PR_A, 1, 12, 3, 96, 9, -1),
    _voto("PR", MUN_PR_A, 1, 13, 3, 20, 5, 1002),              # seção sem votos do 1001 e sem local
    _voto("PR", MUN_PR_A, 1, 10, 6, 10, 15, -3), _voto("PR", MUN_PR_A, 1, 10, 6, 1010, 70, 4001),
]
LOCAIS = [
    _local("PR", MUN_PR_A, 10, 1015, "ESCOLA UM", "ÁGUA  VERDE"), _local("PR", MUN_PR_A, 11, 1023, "ESCOLA DOIS", "AGUA VERDE"),
    _local("PR", MUN_PR_A, 12, 1031, "ESCOLA TRÊS", "NÃO INFORMADO", lat="-1"),
    _local("SP", MUN_SP_A, 1, 1015, "ESCOLA SP", "CENTRO"),
]


def _jpg(cor) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (322, 450), cor).save(b, "JPEG")
    return b.getvalue()


@pytest.fixture(scope="module")
def carregado(db_url, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("secoes")
    res = {}
    with psycopg.connect(db_url, autocommit=True) as conn:
        ruim = _voto("PR", MUN_PR_A, 1, 10, 3, 10, "abc", 1001)
        torta = [ANO, "poucas colunas"]
        for rodada in range(2):  # a segunda rodada prova que reprocessar não duplica
            z = _zip(tmp, f"votacao_secao_{ANO}_PR.zip",
                     {f"votacao_secao_{ANO}_PR.csv": _csv(CAB_SECAO, VOTOS_PR + [ruim, torta])})
            res["pr"] = carregar_grande(conn, "votacao_secao", z, URL, "x", 1, ANO, {"PR"})[0]
            z = _zip(tmp, f"votacao_secao_{ANO}_SP.zip", {f"votacao_secao_{ANO}_SP.csv": _csv(
                CAB_SECAO, [_voto("SP", MUN_SP_A, 1, 1, 3, 10, 300, 2001)])})
            res["sp"] = carregar_grande(conn, "votacao_secao", z, URL, "x", 1, ANO, {"SP"})[0]
            z = _zip(tmp, f"votacao_secao_{ANO}_BR.zip", {f"votacao_secao_{ANO}_BR.csv": _csv(
                CAB_SECAO, [_voto("PR", MUN_PR_A, 1, 10, 1, 10, 100, 3001), _voto("SP", MUN_SP_A, 1, 1, 1, 10, 90, 3001)])})
            res["br"] = carregar_grande(conn, "votacao_secao", z, URL, "x", 1, ANO)[0]
            z = _zip(tmp, f"eleitorado_local_votacao_{ANO}.zip",
                     {f"eleitorado_local_votacao_{ANO}.csv": _csv(CAB_LOCAL, LOCAIS)})
            res["locais"] = carregar_grande(conn, "eleitorado_local_votacao", z, URL, "x", 1, ANO)[0]
            for uf, sqs in (("PR", (1001, 1002)), ("SP", (2001,)), ("BR", (3001,))):
                fotos = {f"F{uf}{sq:011d}_div.jpg": _jpg("red") for sq in sqs}
                if uf == "PR":
                    fotos |= {"FPR00000009999_div.jpg": b"nao e imagem", "leiame.pdf": b"x"}
                z = _zip(tmp, f"foto_cand{ANO}_{uf}_div.zip", fotos)
                res[f"foto_{uf}"] = carregar_grande(conn, "foto_cand", z, URL, "x", 1, ANO)[0]
    return res


def test_carga_secoes(carregado, superuser):
    for r in carregado.values():
        assert r.status == "concluida", r.erro
        assert r.total_arquivo == r.total_banco
    pr = carregado["pr"]
    assert (pr.linhas_carregadas, pr.linhas_quarentena, pr.total_banco) == (9, 2, 1006)
    linha = superuser.execute("select secoes, votos, qt_votos from public.votos_secao_cand "
                              "where sq_candidato = 1001").fetchall()
    assert linha == [{"secoes": [10, 11, 12], "votos": [200, 250, 150], "qt_votos": 600}]
    t = superuser.execute("select * from public.totais_secao where sg_uf = 'PR' and cd_cargo = 6").fetchone()
    assert (t["nominais"], t["legenda"]) == ([70], [15])
    # O arquivo BR não apaga os votos estaduais, nem o contrário.
    assert superuser.execute("select count(*) n from public.votos_secao_cand where cd_cargo = 1").fetchone()["n"] == 2


def test_arquivo_invalido_nao_apaga_dados(carregado, db_url, tmp_path):
    with psycopg.connect(db_url, autocommit=True) as conn:
        z = _zip(tmp_path, "x.zip", {f"votacao_secao_{ANO}_PR.csv": _csv(
            CAB_SECAO, [_voto("SP", MUN_SP_A, 1, 1, 3, 10, 5, 2001)])})
        r = carregar_grande(conn, "votacao_secao", z, URL, "x", 1, ANO, {"PR"})[0]
        assert r.status == "falhou"
        assert conn.execute("select sum(qt_votos) from public.votos_secao_cand where sg_uf = 'PR' and cd_cargo = 3"
                            ).fetchone()[0] == 921


def test_foto_ilegivel_vai_para_quarentena(carregado, superuser):
    r = carregado["foto_PR"]
    assert (r.linhas_lidas, r.linhas_carregadas, r.linhas_quarentena) == (3, 2, 1)
    foto = superuser.execute("select foto from public.fotos_candidato where sq_candidato = 1001").fetchone()["foto"]
    with Image.open(io.BytesIO(foto)) as im:
        assert im.format == "WEBP" and im.width <= 161 and im.height <= 225


@pytest.mark.parametrize("tabela", ["votos_secao_cand", "totais_secao", "locais_votacao", "fotos_candidato"])
def test_rls_novas_tabelas(carregado, as_user, tabela):
    ufs = {r["uf"] for r in as_user("pr").execute(f"select distinct sg_uf::text uf from public.{tabela}")}
    assert ufs == ({"PR", "BR"} if tabela == "fotos_candidato" else {"PR"})
    for quem in ("sem_uf", "bloqueado"):
        assert as_user(quem).execute(f"select count(*) n from public.{tabela}").fetchone()["n"] == 0
    for comando in (f"delete from public.{tabela}", f"select * from public.{tabela}_2022"):
        if tabela == "fotos_candidato" and "_2022" in comando:
            continue
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            as_user("pr").execute(comando)


def _detalhe(client, quem="pr", sq=1001, mun=MUN_PR_A, **p):
    return client.get(f"/candidatos/{ANO}/{sq}/detalhe", params={"cd_municipio": mun, **p}, headers=auth(quem))


def test_api_bairro_local_secao(carregado, client):
    d = _detalhe(client).json()
    bairros = {i["bairro_chave"]: i for i in d["itens"]}
    # "ÁGUA  VERDE" e "AGUA VERDE" são o mesmo bairro; seção sem local fica em "não informado".
    assert (bairros["agua verde"]["votos"], bairros["agua verde"]["locais"], bairros["agua verde"]["secoes"]) == (450, 2, 2)
    assert bairros["agua verde"]["pct_votos_nominais"] == 60.0 or bairros["agua verde"]["pct_votos_nominais"] == "60.00"
    assert (bairros[""]["votos"], bairros[""]["secoes"], bairros[""]["bairro"]) == (150, 2, None)
    assert d["conferencia"]["votos_nas_secoes"] == 600 == d["conferencia"]["votos_oficiais_municipio"]

    locais = _detalhe(client, nivel="local", bairro="agua verde").json()["itens"]
    assert [i["nm_local"] for i in locais] == ["ESCOLA DOIS", "ESCOLA UM"]
    assert locais[0]["latitude"] == -25.43
    secoes = _detalhe(client, nivel="secao", zona=1, nr_local=1023).json()["itens"]
    assert [(s["nr_secao"], s["votos"], s["aptos"]) for s in secoes] == [(11, 250, 300)]
    assert _detalhe(client, nivel="secao", zona=1).status_code == 400


def test_api_detalhe_respeita_uf(carregado, client):
    assert _detalhe(client, sq=2001, mun=MUN_SP_A).status_code == 404
    assert _detalhe(client, uf="SP").status_code == 403
    assert _detalhe(client, sq=3001, mun=MUN_SP_A).json()["itens"] == []     # presidente, votos em SP
    assert _detalhe(client, sq=3001, mun=MUN_SP_A, quem="sp").json()["itens"][0]["votos"] == 90
    assert _detalhe(client, quem="sem_uf").status_code == 403
    r = client.get("/relatorios/detalhe", params={"ano": ANO, "sq_candidato": 2001, "cd_municipio": MUN_SP_A},
                   headers=auth("pr"))
    assert r.status_code == 404
    assert client.get(f"/candidatos/{ANO}/2001/ficha", headers=auth("pr")).status_code == 404


def test_api_fotos_e_relatorio(carregado, client):
    f = client.get("/fotos", params={"ano": ANO, "sqs": "1001,2001,3001"}, headers=auth("pr")).json()
    assert set(f) == {"1001", "3001"}   # a foto do candidato de SP não aparece para o usuário do PR
    assert base64.b64decode(f["1001"].split(",")[1])[8:12] == b"WEBP"
    assert client.get("/fotos", params={"ano": ANO, "sqs": "1;drop"}, headers=auth("pr")).status_code == 400
    for formato in ("csv", "xlsx", "pdf"):
        r = client.get("/relatorios/detalhe", headers=auth("pr"), params={
            "ano": ANO, "sq_candidato": 1001, "cd_municipio": MUN_PR_A, "nivel": "secao", "formato": formato})
        assert r.status_code == 200
        if formato == "csv":
            assert "ESCOLA DOIS" in r.content.decode("utf-8-sig")


def test_ficha(carregado, client, db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        for sq, cargo, ds, nome in ((1001, 3, "GOVERNADOR", "GOVERNADOR PR UM"), (1099, 4, "VICE-GOVERNADOR", "VICE UM")):
            conn.execute("""insert into public.candidaturas (ano, sq_candidato, cd_eleicao, sg_uf, sg_ue, cd_cargo,
                              ds_cargo, nr_candidato, nm_candidato, nm_urna_candidato, ds_ocupacao)
                            values (%s,%s,%s,'PR','PR',%s,%s,10,%s,%s,'MÉDICO') on conflict do nothing""",
                         (ANO, sq, ELEICAO_GERAL, cargo, ds, nome, nome))
        conn.execute("insert into public.bens_candidato (ano, sq_candidato, nr_ordem, sg_uf, vr_bem) "
                     "values (%s, 1001, 1, 'PR', 1500.50) on conflict do nothing", (ANO,))
    d = client.get(f"/candidatos/{ANO}/1001/ficha", headers=auth("pr")).json()
    assert d["cadastro"]["ds_ocupacao"] == "MÉDICO"
    assert [v["nm_urna_candidato"] for v in d["chapa"]] == ["VICE UM"]
    assert float(d["bens_total"]) == 1500.5


def test_painel_com_codigo_de_eleicao_diferente_por_turno(client, db_url):
    """O TSE usa um código por turno: o painel e a busca precisam mostrar os dois."""
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("insert into public.eleicoes (ano, cd_eleicao, ds_eleicao) values (2014, 1, 'T1'), (2014, 2, 'T2')")
        conn.execute("""insert into public.candidatos (ano, sq_candidato, cd_eleicao, sg_uf, sg_ue, cd_cargo, nr_candidato,
                          nm_candidato, nm_urna_candidato, nm_busca) values (2014, 77, 2, 'PR', 'PR', 3, 10, 'X', 'X', 'x')""")
        for turno, votos in ((1, 40), (2, 60)):
            conn.execute("""insert into public.votos_candidato_munzona (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse,
                              nr_zona, cd_cargo, sq_candidato, qt_votos_nominais) values (2014,%s,%s,'PR',%s,1,3,77,%s)""",
                         (turno, turno, MUN_PR_A, votos))
    d = client.get("/candidatos/2014/77", headers=auth("pr")).json()
    assert [t["votos"] for t in d["turnos"]] == [40, 60]
    for el in (1, 2):
        r = client.get("/candidatos", params={"ano": 2014, "cd_eleicao": el}, headers=auth("pr")).json()
        assert [c["sq_candidato"] for c in r["itens"]] == [77]
    with psycopg.connect(db_url, autocommit=True) as conn:  # não interfere nos demais testes
        for t in ("votos_candidato_munzona", "candidatos", "eleicoes"):
            conn.execute(f"delete from public.{t} where ano = 2014")


def test_votos_anulados_aparecem_com_aviso(carregado, client, db_url):
    """Candidatura indeferida: o TSE a omite dos totais por município, mas publica os votos nas seções."""
    with psycopg.connect(db_url, autocommit=True) as conn:
        with conn.transaction():
            conn.execute("""insert into public.candidatos (ano, sq_candidato, cd_eleicao, sg_uf, sg_ue, cd_cargo,
                              nr_candidato, nm_candidato, nm_urna_candidato, nm_busca)
                            values (%s, 1077, %s, 'PR', 'PR', 5, 777, 'ANULADO', 'ANULADO', 'anulado')""", (ANO, ELEICAO_GERAL))
            conn.execute("""insert into public.votos_secao_cand (ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona,
                              cd_cargo, nr_votavel, sq_candidato, qt_votos, secoes, votos)
                            values (%s, %s, 1, 'PR', %s, 1, 5, 777, 1077, 33, '{10,11}', '{13,20}')""",
                         (ANO, ELEICAO_GERAL, MUN_PR_A))
        d = client.get(f"/candidatos/{ANO}/1077", headers=auth("pr")).json()
        conn.execute("delete from public.votos_secao_cand where sq_candidato = 1077")
        conn.execute("delete from public.candidatos where sq_candidato = 1077")
    assert d["votos_nao_computados"] is True
    assert [(t["nr_turno"], t["votos"]) for t in d["turnos"]] == [(1, 33)]
    assert d["municipios"][0]["municipio"] == "CIDADE PR A"


def test_enderecos_oficiais():
    assert fontes.url_padrao("foto_cand", 2024, "pr") == \
        "https://cdn.tse.jus.br/estatistica/sead/eleicoes/eleicoes2024/fotos/foto_cand2024_PR_div.zip"
    assert fontes.url_padrao("eleitorado_local_votacao", 2012).endswith(
        "/eleitorado_locais_votacao/eleitorado_local_votacao_2012.zip")
    assert len(fontes.ufs_publicadas(2022)) == 28 and "BR" in fontes.ufs_publicadas(2022, {"PR"})
    assert len(fontes.ufs_publicadas(2024)) == 26 and fontes.ufs_publicadas(2024, {"DF"}) == []


def test_lista_todos_os_municipios_da_uf(client, db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("insert into public.municipios_tse (cd_municipio_tse, uf, nome) "
                     "select 900000 + i, 'PR', 'TESTE ' || i from generate_series(1, 399) i")
        try:
            assert len(client.get("/municipios", headers=auth("pr")).json()) >= 399
        finally:
            conn.execute("delete from public.municipios_tse where cd_municipio_tse > 900000")
