"""Carga transacional, idempotente e reconciliada dos arquivos do TSE no PostgreSQL.

Para cada CSV de UF dentro do ZIP:
  1. registra a carga em ingestao_cargas (fica registrada mesmo se falhar);
  2. copia as linhas válidas para uma tabela temporária (COPY, sem carregar tudo na memória);
     linhas inválidas vão para ingestao_quarentena com o motivo;
  3. numa única transação: atualiza eleições, municípios e candidatos, APAGA os dados
     anteriores daquele conjunto/ano/UF e insere os novos (agregando linhas repetidas, ex.:
     voto em trânsito);
  4. reconcilia: soma da medida no arquivo (linhas válidas) == soma gravada no banco.
     Se divergir, a transação é desfeita e a carga fica como 'falhou'.
Reprocessar o mesmo arquivo produz o mesmo resultado (idempotente).

Usa DATABASE_URL administrativa (dono das tabelas). Executar somente em ambiente confiável.
"""
from __future__ import annotations

import json
import re
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import psycopg
from psycopg import sql

from . import conjuntos_extra  # noqa: F401  (registra os conjuntos adicionais)
from .leitor import (ADAPTADORES, CARGO_PRESIDENTE, UF_PRESIDENTE, Adaptador, LinhaInvalida, eleicao_de, ler_linhas,
                     membros_csv, municipio_de)

log = logging.getLogger("politicai.ingestao")
MAX_QUARENTENA_POR_ARQUIVO = 1000


@dataclass
class ResultadoCarga:
    carga_id: int
    uf: Optional[str]
    arquivo: str
    linhas_lidas: int = 0
    linhas_carregadas: int = 0
    linhas_quarentena: int = 0
    total_arquivo: int = 0
    total_banco: int = 0
    status: str = "iniciada"
    erro: Optional[str] = None
    motivos: dict = field(default_factory=dict)


def carregar_zip(conn: psycopg.Connection, conjunto: str, zip_path: Path, url: str, sha256: Optional[str],
                 tamanho: Optional[int], ufs: Optional[set[str]] = None) -> list[ResultadoCarga]:
    adaptador = ADAPTADORES[conjunto]
    resultados = []
    with zipfile.ZipFile(zip_path) as zf:
        membros = membros_csv(zf, ufs)
        if adaptador.prefixos:
            # ZIP com vários tipos de arquivo: usa o primeiro padrão (em ordem de preferência) que existir.
            # A escolha é feita por UF, para que um arquivo extra de uma UF não esconda as demais.
            por_uf: dict = {}
            for padrao in adaptador.prefixos:
                for m in membros:
                    if m.uf not in por_uf and re.match(padrao, Path(m.nome).name, re.IGNORECASE):
                        por_uf[m.uf] = m
            membros = sorted(por_uf.values(), key=lambda m: m.nome)
        if not membros:
            raise RuntimeError(f"Nenhum CSV por UF encontrado em {zip_path.name} (filtro: {ufs or 'todas'}).")
        # Se o ZIP tem o arquivo "_BR" (presidente), os arquivos por UF não trazem presidente:
        # cada arquivo substitui só a sua parte (UF sem presidente / presidente nas UFs).
        tem_br = any(m.uf == UF_PRESIDENTE for m in membros)
        for m in membros:
            res = _carregar_membro(conn, adaptador, zf, m.nome, m.uf, url, sha256, tamanho, ufs, tem_br)
            log.info("%s %s: %s (%s lidas, %s carregadas, %s em quarentena)", conjunto, m.uf, res.status,
                     res.linhas_lidas, res.linhas_carregadas, res.linhas_quarentena)
            resultados.append(res)
    return resultados


def _carregar_membro(conn, ad: Adaptador, zf: zipfile.ZipFile, membro: str, uf: Optional[str],
                     url: str, sha256: Optional[str], tamanho: Optional[int],
                     ufs: Optional[set[str]] = None, tem_br: bool = False) -> ResultadoCarga:
    with conn.transaction():
        carga_id = conn.execute(
            """insert into public.ingestao_cargas (fonte, conjunto, uf, url, sha256, bytes, arquivo)
               values ('TSE', %s, %s, %s, %s, %s, %s) returning id""",
            (ad.conjunto, uf, url, sha256, tamanho, membro)).fetchone()[0]
    res = ResultadoCarga(carga_id, uf, membro)
    try:
        with conn.transaction():
            _executar(conn, ad, zf, membro, uf, res, ufs, tem_br)
        res.status = "concluida"
    except Exception as exc:  # registra a falha e segue para a próxima UF
        res.status, res.erro = "falhou", f"{type(exc).__name__}: {exc}"[:2000]
        log.error("Falha na carga %s (%s): %s", carga_id, membro, res.erro)
    with conn.transaction():
        conn.execute(
            """update public.ingestao_cargas set status = %s, erro = %s, linhas_lidas = %s,
                      linhas_carregadas = %s, linhas_quarentena = %s, total_votos_arquivo = %s,
                      total_votos_banco = %s, reconciliado = %s,
                      concluida_em = case when %s = 'concluida' then now() end
                where id = %s""",
            (res.status, res.erro, res.linhas_lidas, res.linhas_carregadas, res.linhas_quarentena,
             res.total_arquivo, res.total_banco, res.status == "concluida", res.status, carga_id))
    return res


def _escopo(modo: str, uf: Optional[str], tem_br: bool, ufs_lista: list[str]) -> tuple[sql.Composable, tuple]:
    """Parte da tabela que um arquivo substitui (depois de 'ano = %s')."""
    if modo == "presidente":
        return sql.SQL("cd_cargo = %s and sg_uf = any(%s)"), (CARGO_PRESIDENTE, ufs_lista)
    if modo == "nacional":
        return sql.SQL("sg_uf = any(%s)"), (ufs_lista,)
    if modo == "uf" and tem_br:
        return sql.SQL("sg_uf = %s and cd_cargo <> %s"), (uf, CARGO_PRESIDENTE)
    return sql.SQL("sg_uf = %s"), (uf,)


def _modo(ad: Adaptador, uf: Optional[str]) -> str:
    """'uf' (arquivo de uma UF), 'presidente' (arquivo _BR de votos), 'br' (registros com
    SG_UF = 'BR') ou 'nacional' (arquivo único com todas as UFs)."""
    if uf is None:
        return "nacional"
    if uf == UF_PRESIDENTE:
        return "presidente" if ad.modo_br == "presidente" else "br"
    return "uf"


def _executar(conn, ad: Adaptador, zf, membro, uf, res: ResultadoCarga,
              ufs: Optional[set[str]] = None, tem_br: bool = False) -> None:
    modo = _modo(ad, uf)
    separa_presidente = tem_br and ad.modo_br == "presidente"
    ufs_vistas: set[str] = set()
    cols = ad.colunas
    conn.execute(sql.SQL("create temp table stage (like public.{} including defaults) on commit drop")
                 .format(sql.Identifier(ad.tabela)))
    eleicoes: dict[tuple, dict] = {}
    municipios: dict[int, dict] = {}
    candidatos: dict[tuple, dict] = {}
    anos: set[int] = set()
    quarentena = []

    copy_sql = sql.SQL("copy stage ({}) from stdin").format(sql.SQL(", ").join(map(sql.Identifier, cols)))
    with conn.cursor().copy(copy_sql) as cp:
        for linha, row in ler_linhas(zf, membro):
            res.linhas_lidas += 1
            try:
                if "__erro__" in row:
                    raise LinhaInvalida(row["__erro__"])
                if modo in ("presidente", "nacional"):
                    sg = (row.get("SG_UF") or "").strip().upper()
                    if ufs and sg not in ufs:
                        res.linhas_lidas -= 1  # fora do filtro de UFs: não conta nem vai para quarentena
                        continue
                    rec = ad.converter(row, None)
                    if modo == "presidente" and rec["cd_cargo"] != CARGO_PRESIDENTE:
                        raise LinhaInvalida(f"arquivo BR com cargo {rec['cd_cargo']} (esperado presidente)")
                    ufs_vistas.add(rec["sg_uf"])
                else:
                    rec = ad.converter(row, uf)
                    if separa_presidente and rec.get("cd_cargo") == CARGO_PRESIDENTE:
                        raise LinhaInvalida("presidente fora do arquivo BR")
            except LinhaInvalida as exc:
                res.linhas_quarentena += 1
                motivo = str(exc)
                res.motivos[motivo.split(":")[0]] = res.motivos.get(motivo.split(":")[0], 0) + 1
                if len(quarentena) < MAX_QUARENTENA_POR_ARQUIVO:
                    conteudo = row.get("__bruto__") if "__bruto__" in row else row
                    quarentena.append((res.carga_id, linha, motivo[:500], json.dumps(conteudo, ensure_ascii=False)))
                continue
            cand = rec.pop("__candidato__", None)
            if cand:
                candidatos[(cand["ano"], cand["sq_candidato"])] = cand
            if ad.registra_eleicao:
                k = (rec["ano"], rec["cd_eleicao"])
                if k not in eleicoes:
                    eleicoes[k] = eleicao_de(row)
            mun = municipio_de(row)
            if mun and mun["cd_municipio_tse"] not in municipios:
                municipios[mun["cd_municipio_tse"]] = mun
            anos.add(rec["ano"])
            if ad.medida_reconciliacao:
                res.total_arquivo += rec[ad.medida_reconciliacao] or 0
            cp.write_row([rec.get(c) for c in cols])
            res.linhas_carregadas += 1

    if quarentena:
        with conn.cursor() as cur:
            cur.executemany("""insert into public.ingestao_quarentena (carga_id, linha, motivo, conteudo)
                               values (%s, %s, %s, %s::jsonb)""", quarentena)
    if not anos:
        if res.linhas_lidas == 0:
            return  # arquivo vazio (ex.: "_BR" de eleição municipal) ou fora do filtro de UFs
        raise RuntimeError("Nenhuma linha válida no arquivo.")
    if len(anos) > 1:
        raise RuntimeError(f"Arquivo mistura anos: {sorted(anos)}")
    ano = anos.pop()
    conn.execute("update public.ingestao_cargas set ano = %s where id = %s", (ano, res.carga_id))

    _upsert_dimensoes(conn, eleicoes, municipios, candidatos, res.carga_id)

    chave = sql.SQL(", ").join(map(sql.Identifier, ad.chave))
    if not ad.medida_reconciliacao:
        # Sem medida numérica: reconcilia pelo número de registros distintos.
        res.total_arquivo = conn.execute(
            sql.SQL("select count(*) from (select distinct {} from stage) s").format(chave)).fetchone()[0]

    # Substitui os dados anteriores deste conjunto/ano/UF (ou das UFs presentes no arquivo).
    ufs_lista = sorted(ufs if ufs else ufs_vistas) if modo in ("presidente", "nacional") else []
    filtro, params = _escopo(modo, uf, separa_presidente, ufs_lista)
    conn.execute(sql.SQL("delete from public.{} where ano = %s and ").format(sql.Identifier(ad.tabela)) + filtro,
                 (ano, *params))
    agrega = [sql.SQL("sum({c})").format(c=sql.Identifier(c)) for c in ad.medidas]
    agrega += [sql.SQL("max({c})").format(c=sql.Identifier(c)) for c in ad.extras]
    conn.execute(
        sql.SQL("insert into public.{t} ({cols}, carga_id) select {chave}, {agrega}, %s from stage group by {chave}")
        .format(t=sql.Identifier(ad.tabela), cols=sql.SQL(", ").join(map(sql.Identifier, cols)),
                chave=chave, agrega=sql.SQL(", ").join(agrega)),
        (res.carga_id,))

    medida = (sql.SQL("coalesce(sum({}), 0)").format(sql.Identifier(ad.medida_reconciliacao))
              if ad.medida_reconciliacao else sql.SQL("count(*)"))
    res.total_banco = conn.execute(
        sql.SQL("select {m} from public.{t} where ano = %s and ").format(m=medida, t=sql.Identifier(ad.tabela))
        + filtro, (ano, *params)).fetchone()[0]
    if res.total_banco != res.total_arquivo:
        raise RuntimeError(f"Reconciliação falhou: arquivo={res.total_arquivo} banco={res.total_banco}")

    conn.execute("""update public.ingestao_cargas set status = 'substituida'
                     where conjunto = %s and ano = %s and uf is not distinct from %s and status = 'concluida'
                       and id <> %s""",
                 (ad.conjunto, ano, uf, res.carga_id))


def _upsert_dimensoes(conn, eleicoes: dict, municipios: dict, candidatos: dict, carga_id: int) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """insert into public.eleicoes (ano, cd_eleicao, ds_eleicao, cd_tipo_eleicao, nm_tipo_eleicao,
                                            tp_abrangencia, dt_eleicao)
               values (%(ano)s, %(cd_eleicao)s, %(ds_eleicao)s, %(cd_tipo_eleicao)s, %(nm_tipo_eleicao)s,
                       %(tp_abrangencia)s, %(dt_eleicao)s)
               on conflict (ano, cd_eleicao) do update set
                 ds_eleicao = excluded.ds_eleicao,
                 cd_tipo_eleicao = coalesce(excluded.cd_tipo_eleicao, public.eleicoes.cd_tipo_eleicao),
                 nm_tipo_eleicao = coalesce(excluded.nm_tipo_eleicao, public.eleicoes.nm_tipo_eleicao),
                 tp_abrangencia = coalesce(excluded.tp_abrangencia, public.eleicoes.tp_abrangencia),
                 dt_eleicao = coalesce(excluded.dt_eleicao, public.eleicoes.dt_eleicao)""",
            list(eleicoes.values()))
        cur.executemany(
            """insert into public.municipios_tse (cd_municipio_tse, uf, nome) values (%(cd_municipio_tse)s, %(uf)s, %(nome)s)
               on conflict (cd_municipio_tse) do update set nome = excluded.nome, uf = excluded.uf, atualizado_em = now()""",
            list(municipios.values()))
        if candidatos:
            lista = [c | {"carga_id": carga_id} for c in candidatos.values()]
            cur.executemany(
                """insert into public.candidatos (ano, sq_candidato, cd_eleicao, sg_uf, sg_ue, nm_ue, cd_cargo,
                       nr_candidato, nm_candidato, nm_urna_candidato, nm_social_candidato, nr_partido, sg_partido,
                       nm_partido, ds_situacao_candidatura, nm_busca, carga_id)
                   values (%(ano)s, %(sq_candidato)s, %(cd_eleicao)s, %(sg_uf)s, %(sg_ue)s, %(nm_ue)s, %(cd_cargo)s,
                       %(nr_candidato)s, %(nm_candidato)s, %(nm_urna_candidato)s, %(nm_social_candidato)s,
                       %(nr_partido)s, %(sg_partido)s, %(nm_partido)s, %(ds_situacao_candidatura)s, %(nm_busca)s,
                       %(carga_id)s)
                   on conflict (ano, sq_candidato) do update set
                     cd_eleicao = excluded.cd_eleicao, sg_uf = excluded.sg_uf, sg_ue = excluded.sg_ue,
                     nm_ue = excluded.nm_ue, cd_cargo = excluded.cd_cargo, nr_candidato = excluded.nr_candidato,
                     nm_candidato = excluded.nm_candidato, nm_urna_candidato = excluded.nm_urna_candidato,
                     nm_social_candidato = excluded.nm_social_candidato, nr_partido = excluded.nr_partido,
                     sg_partido = excluded.sg_partido, nm_partido = excluded.nm_partido,
                     ds_situacao_candidatura = excluded.ds_situacao_candidatura, nm_busca = excluded.nm_busca,
                     carga_id = excluded.carga_id""",
                lista)
