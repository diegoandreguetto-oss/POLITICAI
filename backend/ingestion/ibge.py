"""Importação dos municípios oficiais do IBGE e vínculo com o código de município do TSE.

Fonte: API de localidades do IBGE (https://servicodados.ibge.gov.br/api/v1/localidades/municipios).
A UF é derivada dos dois primeiros dígitos do código IBGE (padrão oficial) e conferida
com a sigla informada pela API quando presente.

O TSE usa código próprio de município. O vínculo TSE -> IBGE é feito por nome normalizado
+ UF e somente quando a correspondência é única; casos sem correspondência ficam sem
vínculo (codigo_ibge nulo) para revisão manual, nunca adivinhados.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Iterable, Optional

import httpx
import psycopg

from .fontes import USER_AGENT, validar_url
from .leitor import normalizar_nome

log = logging.getLogger("politicai.ibge")
URL_MUNICIPIOS = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"


def _sigla_api(m: dict) -> Optional[str]:
    try:
        return m["microrregiao"]["mesorregiao"]["UF"]["sigla"]
    except (KeyError, TypeError):
        pass
    try:
        return m["regiao-imediata"]["regiao-intermediaria"]["UF"]["sigla"]
    except (KeyError, TypeError):
        return None


def baixar_municipios(client: Optional[httpx.Client] = None) -> list[dict]:
    validar_url(URL_MUNICIPIOS)
    own = client is None
    client = client or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
    try:
        r = client.get(URL_MUNICIPIOS)
        r.raise_for_status()
        return r.json()
    finally:
        if own:
            client.close()


def validar_municipios(dados: Iterable[dict], codigos_uf: dict[int, str]) -> list[dict]:
    saida, vistos = [], set()
    for m in dados:
        cod = int(m["id"])
        if not 1100000 <= cod <= 5399999:
            raise ValueError(f"Código IBGE fora do padrão de 7 dígitos: {cod}")
        uf = codigos_uf.get(cod // 100000)
        if uf is None:
            raise ValueError(f"Código IBGE {cod} com prefixo de UF desconhecido")
        sigla = _sigla_api(m)
        if sigla and sigla != uf:
            raise ValueError(f"Município {cod}: UF da API ({sigla}) diverge do código ({uf})")
        if cod in vistos:
            raise ValueError(f"Código IBGE duplicado: {cod}")
        vistos.add(cod)
        saida.append({"codigo_ibge": cod, "nome": m["nome"].strip(), "uf": uf})
    return saida


def importar(conn: psycopg.Connection, dados: list[dict], dry_run: bool = False) -> dict:
    codigos_uf = {r[0]: r[1] for r in conn.execute("select codigo_ibge, sigla from public.ufs")}
    municipios = validar_municipios(dados, codigos_uf)
    por_uf = Counter(m["uf"] for m in municipios)
    if set(por_uf) != set(codigos_uf.values()):
        faltam = set(codigos_uf.values()) - set(por_uf)
        raise ValueError(f"UFs sem municípios na resposta do IBGE: {sorted(faltam)}")
    resumo = {"total": len(municipios), "por_uf": dict(sorted(por_uf.items()))}
    if dry_run:
        return resumo | {"gravado": False}
    with conn.transaction():
        carga_id = conn.execute(
            """insert into public.ingestao_cargas (fonte, conjunto, url, status, linhas_lidas)
               values ('IBGE', 'municipios', %s, 'iniciada', %s) returning id""",
            (URL_MUNICIPIOS, len(municipios))).fetchone()[0]
        with conn.cursor() as cur:
            cur.executemany(
                """insert into public.municipios_ibge (codigo_ibge, nome, uf) values (%(codigo_ibge)s, %(nome)s, %(uf)s)
                   on conflict (codigo_ibge) do update set nome = excluded.nome, uf = excluded.uf, atualizado_em = now()""",
                municipios)
        gravados = conn.execute("select count(*) from public.municipios_ibge").fetchone()[0]
        conn.execute("""update public.ingestao_cargas set status = 'concluida', linhas_carregadas = %s,
                               reconciliado = %s, concluida_em = now() where id = %s""",
                     (len(municipios), gravados >= len(municipios), carga_id))
    return resumo | {"gravado": True, "no_banco": gravados}


def chave_aproximada(nome: str) -> str:
    """Nome sem acento, sem apóstrofo/hífen e sem letras dobradas ("D'Oeste" = "D OESTE",
    "Mello" = "Melo")."""
    t = normalizar_nome(re.sub(r"[\'\u2019`´\-]", " ", nome or ""))
    t = re.sub(r"([a-z])\1+", r"\1", t)
    return " ".join(t.split())


def vincular_tse_ibge(conn: psycopg.Connection) -> dict:
    """Vincula municipios_tse ao IBGE por nome + UF, só quando o resultado é único.

    Primeiro pelo nome normalizado exato; se não achar, pela chave aproximada."""
    ibge: dict[tuple[str, str], list[int]] = {}
    aprox: dict[tuple[str, str], list[int]] = {}
    for cod, nome, uf in conn.execute("select codigo_ibge, nome, uf from public.municipios_ibge"):
        ibge.setdefault((uf, normalizar_nome(nome)), []).append(cod)
        aprox.setdefault((uf, chave_aproximada(nome)), []).append(cod)
    vinculados, sem = 0, []
    with conn.transaction():
        for cd, nome, uf in conn.execute(
                "select cd_municipio_tse, nome, uf from public.municipios_tse where vinculo_metodo is distinct from 'manual'"
        ).fetchall():
            cand = ibge.get((uf, normalizar_nome(nome)), [])
            if len(cand) == 1:
                conn.execute("""update public.municipios_tse set codigo_ibge = %s, vinculo_metodo = 'nome_uf_exato'
                                 where cd_municipio_tse = %s""", (cand[0], cd))
                vinculados += 1
                continue
            cand = aprox.get((uf, chave_aproximada(nome)), [])
            if len(cand) == 1:
                conn.execute("""update public.municipios_tse set codigo_ibge = %s, vinculo_metodo = 'nome_uf_aproximado'
                                 where cd_municipio_tse = %s""", (cand[0], cd))
                vinculados += 1
            elif uf != "ZZ":
                sem.append({"cd_municipio_tse": cd, "nome": nome, "uf": uf})
    return {"vinculados": vinculados, "sem_vinculo": sem}
