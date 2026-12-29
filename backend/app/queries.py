"""Consultas eleitorais. Todas rodam como `authenticated` (ver db.py), portanto sob RLS.

O filtro explícito por UF é aplicado ALÉM do RLS: ajuda os índices e evita misturar
estados em agregações. Para o usuário comum a UF vem sempre do perfil no banco.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import psycopg

CARGOS_MUNICIPAIS = {11, 13}
CARGOS_PROPORCIONAIS = {6, 7, 8, 13}
MAX_PAGE_SIZE = 200


class QueryError(ValueError):
    """Filtro inválido ou combinação eleitoralmente incompatível."""


@dataclass(frozen=True)
class Perfil:
    user_id: str
    uf: Optional[str]
    blocked: bool
    is_admin: bool


def perfil(conn: psycopg.Connection) -> Optional[Perfil]:
    row = conn.execute(
        """select p.user_id::text as user_id, p.uf::text as uf, p.blocked,
                  private.is_admin() as is_admin
             from public.profiles p where p.user_id = auth.uid()"""
    ).fetchone()
    if not row:
        return None
    return Perfil(row["user_id"], row["uf"], row["blocked"], row["is_admin"])


def selecionar_uf(conn: psycopg.Connection, uf: str) -> dict:
    return conn.execute("select uf::text as uf, uf_confirmed_at from public.select_my_uf(%s)", (uf,)).fetchone()


def paginar(page: int, page_size: int) -> tuple[int, int]:
    page = max(int(page), 1)
    page_size = min(max(int(page_size), 1), MAX_PAGE_SIZE)
    return page_size, (page - 1) * page_size


# ---------------------------------------------------------------------------
# Metadados e território
# ---------------------------------------------------------------------------

def listar_ufs(conn) -> list[dict]:
    return conn.execute("select sigla::text as sigla, nome, regiao from public.ufs order by nome").fetchall()


def listar_eleicoes(conn) -> list[dict]:
    return conn.execute(
        """select ano, cd_eleicao, ds_eleicao, nm_tipo_eleicao, dt_eleicao
             from public.eleicoes order by ano desc, cd_eleicao"""
    ).fetchall()


def listar_cargos(conn) -> list[dict]:
    return conn.execute("select cd_cargo, ds_cargo, sistema from public.cargos order by cd_cargo").fetchall()


def listar_municipios(conn, uf: str, busca: Optional[str], limit: int = 1000) -> list[dict]:
    return conn.execute(
        """select cd_municipio_tse, nome, uf::text as uf, codigo_ibge
             from public.municipios_tse
            where uf = %(uf)s and (%(q)s::text is null or nome ilike '%%' || %(q)s || '%%')
            order by nome limit %(lim)s""",
        {"uf": uf, "q": busca or None, "lim": min(max(limit, 1), 1000)},
    ).fetchall()


# ---------------------------------------------------------------------------
# Candidatos
# ---------------------------------------------------------------------------

def normalizar_busca(texto: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.lower().split())


def buscar_candidatos(
    conn,
    uf: str,
    ano: int,
    cd_eleicao: Optional[int] = None,
    cd_cargo: Optional[int] = None,
    nome: Optional[str] = None,
    numero: Optional[int] = None,
    partido: Optional[str] = None,
    cd_municipio: Optional[int] = None,
    turno: int = 1,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    limit, offset = paginar(page, page_size)
    params: dict[str, Any] = {
        "uf": uf, "ano": ano, "eleicao": cd_eleicao, "cargo": cd_cargo,
        "nome": f"%{normalizar_busca(nome)}%" if nome else None,
        "numero": numero, "partido": partido.upper().strip() if partido else None,
        "mun": cd_municipio, "turno": turno, "lim": limit, "off": offset,
    }
    rows = conn.execute(
        """
        with base as (
          select c.*
            from public.candidatos c
           where c.ano = %(ano)s
             and (c.sg_uf = %(uf)s or c.sg_uf = 'BR')
             and (%(eleicao)s::int is null or c.cd_eleicao = %(eleicao)s
                  -- quem foi ao 2º turno tem votos em dois códigos de eleição (um por turno)
                  or exists (select 1 from public.votos_candidato_munzona e
                              where e.ano = c.ano and e.sq_candidato = c.sq_candidato
                                and e.cd_eleicao = %(eleicao)s and e.sg_uf = %(uf)s))
             and (%(cargo)s::int is null or c.cd_cargo = %(cargo)s)
             and (%(nome)s::text is null or c.nm_busca like %(nome)s)
             and (%(numero)s::int is null or c.nr_candidato = %(numero)s)
             and (%(partido)s::text is null or c.sg_partido = %(partido)s)
             and (%(mun)s::int is null or c.sg_uf = 'BR' or c.cd_cargo not in (11, 13)
                  or (c.sg_ue ~ '^[0-9]+$' and c.sg_ue::int = %(mun)s))
        )
        select b.ano, b.sq_candidato, b.cd_eleicao, b.sg_uf::text as sg_uf, b.sg_ue, b.nm_ue,
               b.cd_cargo, cg.ds_cargo, b.nr_candidato, b.nm_candidato, b.nm_urna_candidato,
               b.sg_partido, b.nr_partido, b.ds_situacao_candidatura,
               v.votos, v.situacao,
               count(*) over () as total_registros
          from base b
          join public.cargos cg on cg.cd_cargo = b.cd_cargo
          left join lateral (
            select sum(x.qt_votos_nominais)::bigint as votos, max(x.ds_sit_tot_turno) as situacao
              from public.votos_candidato_munzona x
             where x.ano = b.ano and x.sq_candidato = b.sq_candidato
               and x.nr_turno = %(turno)s and x.sg_uf = %(uf)s
               and (%(mun)s::int is null or x.cd_municipio_tse = %(mun)s)
          ) v on true
         order by v.votos desc nulls last, b.nm_urna_candidato
         limit %(lim)s offset %(off)s
        """,
        params,
    ).fetchall()
    total = rows[0]["total_registros"] if rows else 0
    for r in rows:
        r.pop("total_registros", None)
    return {"total": total, "page": page, "page_size": limit, "itens": rows, "escopo_uf": uf, "turno": turno}


def painel_candidato(conn, uf: str, ano: int, sq_candidato: int) -> Optional[dict]:
    cand = conn.execute(
        """select c.ano, c.sq_candidato, c.cd_eleicao, e.ds_eleicao, c.sg_uf::text as sg_uf, c.sg_ue,
                  c.nm_ue, c.cd_cargo, cg.ds_cargo, cg.sistema, c.nr_candidato, c.nm_candidato,
                  c.nm_urna_candidato, c.nm_social_candidato, c.sg_partido, c.nr_partido, c.nm_partido,
                  c.ds_situacao_candidatura
             from public.candidatos c
             join public.cargos cg on cg.cd_cargo = c.cd_cargo
             join public.eleicoes e on e.ano = c.ano and e.cd_eleicao = c.cd_eleicao
            where c.ano = %s and c.sq_candidato = %s""",
        (ano, sq_candidato),
    ).fetchone()
    if not cand:
        return None

    # O TSE usa um código de eleição por turno: considera todos em que o candidato teve votos.
    eleicoes = conn.execute(
        """select distinct cd_eleicao from public.votos_candidato_munzona
            where ano = %s and sq_candidato = %s and sg_uf = %s""", (ano, sq_candidato, uf)).fetchall()
    params = {"ano": ano, "sq": sq_candidato, "uf": uf, "cargo": cand["cd_cargo"],
              "eleicoes": [e["cd_eleicao"] for e in eleicoes]}

    turnos = conn.execute(
        """
        with meu as (
          select nr_turno, sum(qt_votos_nominais)::bigint as votos, max(ds_sit_tot_turno) as situacao
            from public.votos_candidato_munzona
           where ano = %(ano)s and sq_candidato = %(sq)s and sg_uf = %(uf)s
           group by nr_turno
        ), todos as (
          select nr_turno, sum(qt_votos_nominais)::bigint as votos_nominais_cargo
            from public.votos_candidato_munzona
           where ano = %(ano)s and cd_eleicao = any(%(eleicoes)s) and cd_cargo = %(cargo)s and sg_uf = %(uf)s
             and cd_municipio_tse in (select cd_municipio_tse from public.votos_candidato_munzona
                                       where ano = %(ano)s and sq_candidato = %(sq)s and sg_uf = %(uf)s)
           group by nr_turno
        )
        select m.nr_turno, m.votos, m.situacao, t.votos_nominais_cargo,
               round(100.0 * m.votos / nullif(t.votos_nominais_cargo, 0), 2) as pct_votos_nominais
          from meu m join todos t using (nr_turno) order by m.nr_turno
        """,
        params,
    ).fetchall()

    municipios = conn.execute(
        """
        with meu as (
          select nr_turno, cd_municipio_tse, sum(qt_votos_nominais)::bigint as votos
            from public.votos_candidato_munzona
           where ano = %(ano)s and sq_candidato = %(sq)s and sg_uf = %(uf)s
           group by nr_turno, cd_municipio_tse
        ), cargo as (
          select nr_turno, cd_municipio_tse, sum(qt_votos_nominais)::bigint as total
            from public.votos_candidato_munzona
           where ano = %(ano)s and cd_eleicao = any(%(eleicoes)s) and cd_cargo = %(cargo)s and sg_uf = %(uf)s
           group by nr_turno, cd_municipio_tse
        )
        select m.nr_turno, m.cd_municipio_tse, mt.nome as municipio, m.votos, c.total as votos_nominais_cargo,
               round(100.0 * m.votos / nullif(c.total, 0), 2) as pct_votos_nominais
          from meu m
          join cargo c using (nr_turno, cd_municipio_tse)
          left join public.municipios_tse mt on mt.cd_municipio_tse = m.cd_municipio_tse
         order by m.nr_turno, m.votos desc
        """,
        params,
    ).fetchall()

    zonas = conn.execute(
        """select nr_turno, cd_municipio_tse, nr_zona, sum(qt_votos_nominais)::bigint as votos
             from public.votos_candidato_munzona
            where ano = %(ano)s and sq_candidato = %(sq)s and sg_uf = %(uf)s
            group by nr_turno, cd_municipio_tse, nr_zona
            order by nr_turno, votos desc""",
        params,
    ).fetchall()

    # Candidatura indeferida ou cassada: o TSE a omite dos totais por município e zona, mas publica os
    # votos digitados nas urnas, seção por seção. São mostrados à parte, sinalizados como não computados.
    nao_computados = False
    if not turnos:
        por_mun = conn.execute(
            """select v.nr_turno, v.cd_municipio_tse, mt.nome as municipio, sum(v.qt_votos)::bigint as votos,
                      null::bigint as votos_nominais_cargo, null::numeric as pct_votos_nominais
                 from public.votos_secao_cand v
                 left join public.municipios_tse mt on mt.cd_municipio_tse = v.cd_municipio_tse
                where v.ano = %(ano)s and v.sg_uf = %(uf)s and v.cd_cargo = %(cargo)s and v.nr_votavel = %(nr)s
                  and v.sq_candidato = %(sq)s
                group by 1, 2, 3 order by 1, 4 desc""", params | {"nr": cand["nr_candidato"]}).fetchall()
        if por_mun:
            nao_computados = True
            municipios = por_mun
            soma: dict[int, int] = {}
            for m in por_mun:
                soma[m["nr_turno"]] = soma.get(m["nr_turno"], 0) + m["votos"]
            turnos = [{"nr_turno": t, "votos": v, "situacao": "votos não computados", "votos_nominais_cargo": None,
                       "pct_votos_nominais": None} for t, v in sorted(soma.items())]

    return {
        "candidato": cand,
        "escopo_uf": uf,
        "votos_nao_computados": nao_computados,
        "observacao": (
            "Totais e percentuais consideram somente votos apurados na UF do usuário. "
            "Percentual = votos do candidato / votos nominais de todos os candidatos do mesmo cargo "
            "nos mesmos municípios e turno."
        ),
        "turnos": turnos,
        "municipios": municipios,
        "zonas": zonas,
    }


# ---------------------------------------------------------------------------
# Rankings, partidos e totais
# ---------------------------------------------------------------------------

def _exigir_municipio(cd_cargo: int, cd_municipio: Optional[int]) -> None:
    if cd_cargo in CARGOS_MUNICIPAIS and cd_municipio is None:
        raise QueryError("Para prefeito e vereador, escolha o município (a disputa é municipal).")


def ranking(conn, uf: str, ano: int, cd_eleicao: int, turno: int, cd_cargo: int,
            cd_municipio: Optional[int] = None, partido: Optional[str] = None,
            page: int = 1, page_size: int = 50) -> dict:
    _exigir_municipio(cd_cargo, cd_municipio)
    limit, offset = paginar(page, page_size)
    params = {"uf": uf, "ano": ano, "eleicao": cd_eleicao, "turno": turno, "cargo": cd_cargo,
              "mun": cd_municipio, "partido": partido.upper().strip() if partido else None,
              "lim": limit, "off": offset}
    rows = conn.execute(
        """
        with v as (
          select sq_candidato, sum(qt_votos_nominais)::bigint as votos, max(ds_sit_tot_turno) as situacao
            from public.votos_candidato_munzona
           where ano = %(ano)s and cd_eleicao = %(eleicao)s and nr_turno = %(turno)s
             and cd_cargo = %(cargo)s and sg_uf = %(uf)s
             and (%(mun)s::int is null or cd_municipio_tse = %(mun)s)
           group by sq_candidato
        ), tot as (select sum(votos) as total from v)
        select row_number() over (order by v.votos desc, c.nm_urna_candidato) as posicao,
               c.sq_candidato, c.nr_candidato, c.nm_urna_candidato, c.nm_candidato, c.sg_partido,
               v.votos, v.situacao,
               round(100.0 * v.votos / nullif(tot.total, 0), 2) as pct_votos_nominais,
               tot.total as votos_nominais_escopo,
               count(*) over () as total_registros
          from v
          join public.candidatos c on c.ano = %(ano)s and c.sq_candidato = v.sq_candidato
          cross join tot
         where (%(partido)s::text is null or c.sg_partido = %(partido)s)
         order by v.votos desc, c.nm_urna_candidato
         limit %(lim)s offset %(off)s
        """,
        params,
    ).fetchall()
    total = rows[0]["total_registros"] if rows else 0
    for r in rows:
        r.pop("total_registros", None)
    return {"total": total, "page": page, "page_size": limit, "itens": rows,
            "escopo": {"uf": uf, "cd_municipio": cd_municipio, "turno": turno, "cd_cargo": cd_cargo}}


def partidos(conn, uf: str, ano: int, cd_eleicao: int, turno: int, cd_cargo: int,
             cd_municipio: Optional[int] = None) -> dict:
    _exigir_municipio(cd_cargo, cd_municipio)
    params = {"uf": uf, "ano": ano, "eleicao": cd_eleicao, "turno": turno, "cargo": cd_cargo, "mun": cd_municipio}
    rows = conn.execute(
        """
        with nominais as (
          select c.sg_partido, c.nr_partido, count(distinct c.sq_candidato) as candidatos,
                 sum(v.qt_votos_nominais)::bigint as votos_nominais
            from public.votos_candidato_munzona v
            join public.candidatos c on c.ano = v.ano and c.sq_candidato = v.sq_candidato
           where v.ano = %(ano)s and v.cd_eleicao = %(eleicao)s and v.nr_turno = %(turno)s
             and v.cd_cargo = %(cargo)s and v.sg_uf = %(uf)s
             and (%(mun)s::int is null or v.cd_municipio_tse = %(mun)s)
           group by c.sg_partido, c.nr_partido
        ), legenda as (
          select nr_partido, max(sg_partido) as sg_partido, sum(qt_votos_legenda)::bigint as votos_legenda
            from public.votos_partido_munzona
           where ano = %(ano)s and cd_eleicao = %(eleicao)s and nr_turno = %(turno)s
             and cd_cargo = %(cargo)s and sg_uf = %(uf)s
             and (%(mun)s::int is null or cd_municipio_tse = %(mun)s)
           group by nr_partido
        )
        select coalesce(n.sg_partido, l.sg_partido) as sg_partido,
               coalesce(n.nr_partido, l.nr_partido) as nr_partido,
               coalesce(n.candidatos, 0) as candidatos,
               coalesce(n.votos_nominais, 0) as votos_nominais,
               coalesce(l.votos_legenda, 0) as votos_legenda,
               coalesce(n.votos_nominais, 0) + coalesce(l.votos_legenda, 0) as votos_total
          from nominais n full join legenda l on l.nr_partido = n.nr_partido
         order by votos_total desc
        """,
        params,
    ).fetchall()
    return {
        "itens": rows,
        "escopo": params | {"cd_municipio": cd_municipio},
        "observacao": "Votos de legenda só existem no sistema proporcional." if cd_cargo in CARGOS_PROPORCIONAIS
        else "Cargo majoritário: não há votos de legenda.",
    }


def totais(conn, uf: str, ano: int, cd_eleicao: int, turno: int, cd_cargo: int,
           cd_municipio: Optional[int] = None) -> dict:
    _exigir_municipio(cd_cargo, cd_municipio)
    row = conn.execute(
        """select count(*) as zonas,
                  sum(qt_aptos)::bigint as aptos, sum(qt_comparecimento)::bigint as comparecimento,
                  sum(qt_abstencoes)::bigint as abstencoes, sum(qt_votos_nominais)::bigint as votos_nominais,
                  sum(qt_votos_legenda)::bigint as votos_legenda, sum(qt_votos_brancos)::bigint as votos_brancos,
                  sum(qt_votos_nulos)::bigint as votos_nulos
             from public.detalhe_votacao_munzona
            where ano = %(ano)s and cd_eleicao = %(eleicao)s and nr_turno = %(turno)s
              and cd_cargo = %(cargo)s and sg_uf = %(uf)s
              and (%(mun)s::int is null or cd_municipio_tse = %(mun)s)""",
        {"uf": uf, "ano": ano, "eleicao": cd_eleicao, "turno": turno, "cargo": cd_cargo, "mun": cd_municipio},
    ).fetchone()
    if not row or not row["zonas"]:
        return {"disponivel": False}
    validos = (row["votos_nominais"] or 0) + (row["votos_legenda"] or 0)
    return {"disponivel": True, **row, "votos_validos": validos,
            "escopo": {"uf": uf, "cd_municipio": cd_municipio, "turno": turno, "cd_cargo": cd_cargo},
            "observacao": "Votos válidos = nominais + legenda. Brancos e nulos não são válidos."}


def data_atualizacao(conn, conjunto: str, ano: Optional[int]) -> Optional[dict]:
    return conn.execute("select * from public.data_atualizacao(%s, %s)", (conjunto, ano)).fetchone()


# ---------------------------------------------------------------------------
# Administração (as funções no banco verificam se o usuário é admin)
# ---------------------------------------------------------------------------

def admin_listar_usuarios(conn, busca: Optional[str], page: int, page_size: int) -> list[dict]:
    limit, offset = paginar(page, page_size)
    return conn.execute("select * from public.admin_list_users(%s, %s, %s)", (busca, limit, offset)).fetchall()


def admin_trocar_uf(conn, user_id: str, uf: str, justificativa: str) -> dict:
    return conn.execute("select * from public.admin_change_uf(%s, %s, %s)", (user_id, uf, justificativa)).fetchone()


def admin_bloquear(conn, user_id: str, bloquear: bool, justificativa: str) -> dict:
    return conn.execute(
        "select user_id, uf::text as uf, blocked from public.admin_set_blocked(%s, %s, %s)",
        (user_id, bloquear, justificativa),
    ).fetchone()


def admin_auditoria(conn, limit: int = 200) -> list[dict]:
    return conn.execute("select * from public.admin_uf_audit(%s)", (min(max(limit, 1), 1000),)).fetchall()


def admin_cargas(conn, limit: int = 200) -> list[dict]:
    return conn.execute(
        """select id, fonte, conjunto, ano, uf::text as uf, url, sha256, bytes, arquivo, status,
                  linhas_lidas, linhas_carregadas, linhas_quarentena, total_votos_arquivo,
                  total_votos_banco, reconciliado, erro, iniciada_em, concluida_em
             from public.ingestao_cargas order by id desc limit %s""",
        (min(max(limit, 1), 1000),),
    ).fetchall()
