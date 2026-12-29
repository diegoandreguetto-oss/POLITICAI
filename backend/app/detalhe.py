"""Detalhamento territorial (município > bairro > local > seção), ficha e fotos de candidatos.

Como em queries.py, tudo roda como `authenticated`, sob RLS, com o filtro explícito da UF.
"""
from __future__ import annotations

import base64
from typing import Optional

from .queries import QueryError

NIVEIS = ("bairro", "local", "secao")
MAX_FOTOS = 200

OBSERVACAO = (
    "O bairro é o do endereço do local de votação no cadastro oficial do TSE, e não o de residência dos "
    "eleitores. Percentual = votos do candidato / votos nominais do cargo digitados nas mesmas seções, inclusive "
    "os que a Justiça Eleitoral anulou depois (por exemplo, de candidatura indeferida)."
)

# Uma linha por seção em que houve votação para o cargo do candidato no município, inclusive
# aquelas em que ele não teve voto.
_BASE = """
with meu as (
  select v.cd_eleicao, v.nr_zona, u.secao, sum(u.votos)::int as votos
    from public.votos_secao_cand v, unnest(v.secoes, v.votos) as u(secao, votos)
   where v.ano = %(ano)s and v.nr_turno = %(turno)s and v.sg_uf = %(uf)s and v.cd_municipio_tse = %(mun)s
     and v.cd_cargo = %(cargo)s and v.nr_votavel = %(nr)s and v.sq_candidato in (0, %(sq)s)
     and v.cd_eleicao = any(%(eleicoes)s)
   group by 1, 2, 3
), secoes as (
  select t.cd_eleicao, t.nr_zona, u.secao, u.nominais
    from public.totais_secao t, unnest(t.secoes, t.nominais) as u(secao, nominais)
   where t.ano = %(ano)s and t.nr_turno = %(turno)s and t.sg_uf = %(uf)s and t.cd_municipio_tse = %(mun)s
     and t.cd_cargo = %(cargo)s and t.cd_eleicao in (select cd_eleicao from meu)
), locais as (
  select l.nr_zona, l.nr_local, l.ordem, l.nm_local, l.ds_endereco, l.nm_bairro, l.bairro_chave, l.nr_cep,
         l.latitude, l.longitude, u.secao, u.aptos
    from public.locais_votacao l, unnest(l.secoes, l.aptos) as u(secao, aptos)
   where l.ano = %(ano)s and l.nr_turno = %(turno)s and l.sg_uf = %(uf)s and l.cd_municipio_tse = %(mun)s
), base as (
  select s.nr_zona, s.secao, s.nominais, coalesce(m.votos, 0) as votos,
         l.nr_local, l.ordem, l.nm_local, l.ds_endereco, l.nm_bairro, coalesce(l.bairro_chave, '') as bairro_chave,
         l.nr_cep, l.latitude, l.longitude, l.aptos
    from secoes s
    left join meu m using (cd_eleicao, nr_zona, secao)
    left join locais l using (nr_zona, secao)
)
"""
_MEDIDAS = """sum(votos)::bigint as votos, sum(nominais)::bigint as votos_nominais_cargo,
       round(100.0 * sum(votos) / nullif(sum(nominais), 0), 2) as pct_votos_nominais, count(*) as secoes"""
_SELECT = {
    "bairro": f"""select bairro_chave, mode() within group (order by nm_bairro) as bairro,
                         count(distinct (nr_zona, nr_local, ordem)) as locais, {_MEDIDAS}
                    from base group by bairro_chave""",
    "local": f"""select nr_zona, nr_local, ordem, nm_local, ds_endereco, nr_cep, latitude, longitude,
                        bairro_chave, nm_bairro as bairro, {_MEDIDAS}
                   from base group by nr_zona, nr_local, ordem, nm_local, ds_endereco, nr_cep, latitude, longitude,
                                      bairro_chave, nm_bairro""",
    "secao": """select nr_zona, secao as nr_secao, nr_local, ordem, nm_local, bairro_chave, nm_bairro as bairro,
                       aptos, votos, nominais as votos_nominais_cargo,
                       round(100.0 * votos / nullif(nominais, 0), 2) as pct_votos_nominais
                  from base""",
}


def candidato(conn, uf: str, ano: int, sq: int) -> Optional[dict]:
    return conn.execute(
        """select ano, sq_candidato, cd_eleicao, cd_cargo, nr_candidato, nm_urna_candidato, sg_partido, sg_ue
             from public.candidatos where ano = %s and sq_candidato = %s and sg_uf in (%s, 'BR')""",
        (ano, sq, uf)).fetchone()


def detalhe(conn, uf: str, ano: int, sq: int, turno: int, cd_municipio: int, nivel: str,
            bairro: Optional[str] = None, zona: Optional[int] = None, nr_local: Optional[int] = None,
            ordem: int = 1) -> Optional[dict]:
    """Votos de um candidato num município, abertos por bairro, local de votação ou seção."""
    if nivel not in NIVEIS:
        raise QueryError(f"Nível inválido: use {', '.join(NIVEIS)}.")
    if (zona is None) != (nr_local is None):
        raise QueryError("Para filtrar por local de votação informe a zona e o número do local.")
    c = candidato(conn, uf, ano, sq)
    if c is None:
        return None
    params = {"uf": uf, "ano": ano, "sq": sq, "turno": turno, "mun": cd_municipio, "cargo": c["cd_cargo"],
              "nr": c["nr_candidato"], "bairro": bairro, "zona": zona, "local": nr_local, "ordem": ordem}
    # Eleições em que o candidato concorreu no município. Evita misturar a eleição ordinária com uma
    # suplementar do mesmo ano, em que o mesmo número pode ser de outra pessoa.
    params["eleicoes"] = [r["cd_eleicao"] for r in conn.execute(
        """select distinct cd_eleicao from public.votos_candidato_munzona
            where ano = %(ano)s and sq_candidato = %(sq)s and sg_uf = %(uf)s and cd_municipio_tse = %(mun)s""",
        params)] or [c["cd_eleicao"]]
    itens = conn.execute(
        _BASE + "select * from (" + _SELECT[nivel] + """) x"""
        + (" where %(bairro)s::text is null or bairro_chave = %(bairro)s" if nr_local is None or nivel == "bairro" else
           " where nr_zona = %(zona)s and nr_local = %(local)s and ordem = %(ordem)s"
           " and (%(bairro)s::text is null or bairro_chave = %(bairro)s)")
        + (" order by votos desc, nr_zona, nr_secao" if nivel == "secao" else
           " order by votos desc, bairro nulls last" + (", nm_local, nr_zona" if nivel == "local" else "")),
        params).fetchall()

    soma = conn.execute(
        """select coalesce(sum(qt_votos), 0)::bigint as votos from public.votos_secao_cand
            where ano = %(ano)s and nr_turno = %(turno)s and sg_uf = %(uf)s and cd_municipio_tse = %(mun)s
              and cd_cargo = %(cargo)s and nr_votavel = %(nr)s and sq_candidato in (0, %(sq)s)
              and cd_eleicao = any(%(eleicoes)s)""", params).fetchone()
    oficial = conn.execute(
        """select sum(qt_votos_nominais)::bigint as votos from public.votos_candidato_munzona
            where ano = %(ano)s and nr_turno = %(turno)s and sg_uf = %(uf)s and cd_municipio_tse = %(mun)s
              and sq_candidato = %(sq)s""", params).fetchone()
    return {
        "nivel": nivel, "escopo_uf": uf, "turno": turno, "cd_municipio": cd_municipio, "itens": itens,
        "disponivel": bool(itens),
        "conferencia": {"votos_nas_secoes": soma["votos"], "votos_oficiais_municipio": oficial["votos"]},
        "observacao": OBSERVACAO,
    }


def ficha(conn, uf: str, ano: int, sq: int) -> Optional[dict]:
    """Informações do candidato: cadastro, chapa, bens e resumo da prestação de contas."""
    c = candidato(conn, uf, ano, sq)
    if c is None:
        return None
    cadastro = conn.execute(
        """select nm_candidato, nm_urna_candidato, nm_social_candidato, ds_cargo, nr_candidato, nm_ue, sg_partido,
                  nm_partido, sg_federacao, nm_coligacao, ds_composicao_coligacao, ds_situacao_candidatura,
                  ds_detalhe_situacao_cand, ds_sit_tot_turno, sg_uf_nascimento, dt_nascimento, nr_idade_data_posse,
                  ds_genero, ds_grau_instrucao, ds_estado_civil, ds_cor_raca, ds_ocupacao, vr_despesa_max_campanha,
                  st_reeleicao, st_declarar_bens, cd_eleicao, sg_ue
             from public.candidaturas where ano = %s and sq_candidato = %s""", (ano, sq)).fetchone()
    chapa = []
    if cadastro and c["cd_cargo"] in (1, 3, 5, 11):
        # Vice (presidente 2, governador 4, prefeito 12) e suplentes de senador (9, 10): mesmo número e disputa.
        chapa = conn.execute(
            """select ds_cargo, nm_urna_candidato, nm_candidato, sg_partido, ds_situacao_candidatura
                 from public.candidaturas
                where ano = %s and sg_ue = %s and cd_eleicao = %s and nr_candidato = %s and cd_cargo = any(%s)
                order by cd_cargo, nm_urna_candidato""",
            (ano, cadastro["sg_ue"], cadastro["cd_eleicao"], c["nr_candidato"],
             {1: [2], 3: [4], 5: [9, 10], 11: [12]}[c["cd_cargo"]])).fetchall()
    bens = conn.execute(
        """select ds_tipo_bem, ds_bem, vr_bem from public.bens_candidato
            where ano = %s and sq_candidato = %s order by vr_bem desc, nr_ordem""", (ano, sq)).fetchall()
    contas = {}
    for nome, tabela, valor, origem in (("receitas", "receitas_candidatos", "vr_receita", "ds_origem_receita"),
                                        ("despesas", "despesas_candidatos", "vr_despesa", "ds_origem_despesa")):
        contas[nome] = conn.execute(
            f"""select coalesce({origem}, 'Não informada') as origem, sum({valor}) as valor, count(*) as lancamentos
                  from public.{tabela} where ano = %s and sg_uf = %s and sq_candidato = %s
                 group by 1 order by 2 desc""",
            (ano, "BR" if c["cd_cargo"] == 1 else uf, sq)).fetchall()
    for r in (cadastro or {}, ):
        for k in ("cd_eleicao", "sg_ue"):
            r.pop(k, None)
    return {
        "cadastro": cadastro, "chapa": chapa, "bens": bens, "bens_total": sum(b["vr_bem"] for b in bens),
        "contas": contas,
        "receitas_total": sum(r["valor"] for r in contas["receitas"]),
        "despesas_total": sum(r["valor"] for r in contas["despesas"]),
        "observacao": "Dados declarados pelo candidato à Justiça Eleitoral e publicados pelo TSE.",
    }


def fotos(conn, uf: str, ano: int, sqs: str) -> dict[str, str]:
    """Fotos em data URI, por número sequencial (string, pois passa do inteiro seguro do JavaScript)."""
    try:
        lista = sorted({int(s) for s in sqs.split(",") if s.strip()})
    except ValueError:
        raise QueryError("Lista de candidatos inválida.") from None
    if len(lista) > MAX_FOTOS or any(not 0 < s < 2**63 for s in lista):
        raise QueryError(f"Informe até {MAX_FOTOS} candidatos.")
    linhas = conn.execute(
        """select sq_candidato, foto from public.fotos_candidato
            where ano = %s and sq_candidato = any(%s) and sg_uf in (%s, 'BR')""", (ano, lista, uf)).fetchall()
    return {str(r["sq_candidato"]): "data:image/webp;base64," + base64.b64encode(r["foto"]).decode() for r in linhas}
