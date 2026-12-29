"""Cargas grandes: votos por seção, locais de votação (com bairro) e fotos dos candidatos.

Votos por seção somam cerca de um bilhão de registros no país. Por isso são lidos com o DuckDB
(memória limitada, usa disco temporário) e gravados de forma compacta: uma linha por
candidato/município/zona/turno, com vetores de seções e votos. Mesmas garantias de carga.py:
transação por arquivo, reprocessamento idempotente, quarentena e reconciliação de totais.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator, Optional

import duckdb
import psycopg

from .carga import MAX_QUARENTENA_POR_ARQUIVO, ResultadoCarga
from .leitor import CARGO_PRESIDENTE, CARGOS_VALIDOS, UF_PRESIDENTE, UFS_VALIDAS, LeituraError, membros_csv

log = logging.getLogger("politicai.ingestao")
CONJUNTOS_GRANDES = ("votacao_secao", "eleitorado_local_votacao", "foto_cand")
PROPORCIONAIS = (6, 7, 8, 13)
LOTE = 2000
FOTO_TAMANHO = (161, 225)      # tamanho oficial publicado pelo TSE
MAX_FOTO_BYTES = 20 * 1024 * 1024
RE_FOTO = re.compile(r"^F?([A-Z]{2})(\d{5,15})_div\.(?:jpe?g|png)$", re.IGNORECASE)
_UFS_SQL = ", ".join(f"'{u}'" for u in sorted(UFS_VALIDAS))


def carregar_grande(conn: psycopg.Connection, conjunto: str, zip_path: Path, url: str, sha256: Optional[str],
                    tamanho: Optional[int], ano: int, ufs: Optional[set[str]] = None) -> list[ResultadoCarga]:
    resultados = []
    with zipfile.ZipFile(zip_path) as zf:
        if conjunto == "foto_cand":
            m = re.search(r"foto_cand\d{4}_([A-Z]{2})_div", zip_path.name, re.IGNORECASE)
            if not m:
                raise RuntimeError(f"Nome de arquivo de fotos não reconhecido: {zip_path.name}")
            alvos = [(zip_path.name, m.group(1).upper())]
        elif conjunto == "eleitorado_local_votacao":
            alvos = _membros_locais(zf, ufs)
        else:
            alvos = [(m.nome, m.uf) for m in membros_csv(zf, ufs)]
        if not alvos:
            raise RuntimeError(f"Nenhum arquivo reconhecido em {zip_path.name}.")
        for membro, uf in alvos:
            resultados.append(_registrar(conn, conjunto, zf, membro, uf, url, sha256, tamanho, ano, ufs))
    return resultados


def _membros_locais(zf: zipfile.ZipFile, ufs: Optional[set[str]]) -> list[tuple[str, Optional[str]]]:
    """Até 2024 há um CSV nacional; em 2026, um por UF mais o agregado _BRASIL (ignorado)."""
    return [(m.nome, m.uf) for m in membros_csv(zf, ufs) if m.uf != UF_PRESIDENTE]


def _registrar(conn, conjunto, zf, membro, uf, url, sha256, tamanho, ano, ufs) -> ResultadoCarga:
    carga_id = conn.execute(
        """insert into public.ingestao_cargas (fonte, conjunto, ano, uf, url, sha256, bytes, arquivo)
           values ('TSE', %s, %s, %s, %s, %s, %s, %s) returning id""",
        (conjunto, ano, uf, url, sha256, tamanho, membro)).fetchone()[0]
    res = ResultadoCarga(carga_id, uf, membro)
    executar = {"votacao_secao": _votos, "eleitorado_local_votacao": _locais, "foto_cand": _fotos}[conjunto]
    try:
        with conn.transaction():
            executar(conn, zf, membro, uf, ano, ufs, res)
            if res.total_arquivo != res.total_banco:
                raise RuntimeError(f"Reconciliação falhou: arquivo={res.total_arquivo} banco={res.total_banco}")
            # Uma carga só de algumas UFs não substitui o registro da carga nacional.
            if uf is not None or not ufs:
                conn.execute("""update public.ingestao_cargas set status = 'substituida'
                                 where conjunto = %s and ano = %s and uf is not distinct from %s
                                   and status = 'concluida' and id <> %s""", (conjunto, ano, uf, carga_id))
        res.status = "concluida"
    except Exception as exc:  # registra a falha e segue para o próximo arquivo
        res.status, res.erro = "falhou", f"{type(exc).__name__}: {exc}"[:2000]
        log.error("Falha na carga %s (%s): %s", carga_id, membro, res.erro)
    conn.execute(
        """update public.ingestao_cargas set status = %s, erro = %s, linhas_lidas = %s, linhas_carregadas = %s,
                  linhas_quarentena = %s, total_votos_arquivo = %s, total_votos_banco = %s, reconciliado = %s,
                  concluida_em = case when %s = 'concluida' then now() end where id = %s""",
        (res.status, res.erro, res.linhas_lidas, res.linhas_carregadas, res.linhas_quarentena,
         res.total_arquivo, res.total_banco, res.status == "concluida", res.status, carga_id))
    return res


# ---------------------------------------------------------------------------
# Apoio DuckDB
# ---------------------------------------------------------------------------

def _memoria() -> str:
    """Limite do DuckDB: INGESTAO_MEMORIA ou 1/4 da memória do computador, entre 512 MB e 2 GB."""
    if os.environ.get("INGESTAO_MEMORIA"):
        return os.environ["INGESTAO_MEMORIA"]
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):  # Windows
        return "1GB"
    return f"{min(max(total // 4, 512 * 1024**2), 2 * 1024**3) // 1024**2}MB"


class _Csv:
    """CSV do ZIP extraído para uma pasta temporária e aberto no DuckDB como a view `bruto`."""

    def __init__(self, zf: zipfile.ZipFile, membro: str):
        self.pasta = Path(tempfile.mkdtemp(prefix="politicai_csv_", dir=os.environ.get("INGESTAO_TMP")))
        try:
            self.arq = self.pasta / "dados.csv"
            with zf.open(membro) as origem, open(self.arq, "wb") as destino:
                shutil.copyfileobj(origem, destino, 4 * 1024 * 1024)
            self.db = duckdb.connect(str(self.pasta / "trabalho.duckdb"))
            self.db.execute("set memory_limit = ?", [_memoria()])
            self.db.execute("set temp_directory = ?", [str(self.pasta / "tmp")])
            self.db.execute("set preserve_insertion_order = false")
        except BaseException:
            shutil.rmtree(self.pasta, ignore_errors=True)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()
        shutil.rmtree(self.pasta, ignore_errors=True)

    def colunas(self) -> list[str]:
        with open(self.arq, encoding="latin-1") as f:
            return [c.strip().strip('"').upper() for c in f.readline().rstrip("\r\n").split(";")]

    def ler(self) -> str:
        """Trecho FROM; linhas com número errado de colunas vão para a tabela reject_errors."""
        caminho = str(self.arq).replace("'", "''")
        return (f"read_csv('{caminho}', delim=';', quote='\"', escape='\"', header=true, all_varchar=true, "
                "encoding='latin-1', auto_detect=false, columns={"
                + ", ".join(f"'{c}': 'VARCHAR'" for c in self.colunas())
                + "}, store_rejects=true)")

    def um(self, sql: str):
        return self.db.execute(sql).fetchone()

    def lotes(self, sql: str) -> Iterator[tuple]:
        cur = self.db.execute(sql)
        while linhas := cur.fetchmany(LOTE):
            yield from linhas


def _quarentena(conn, res: ResultadoCarga, csv: _Csv) -> None:
    """Linhas inválidas (tabela `ruins`: motivo, conteudo) e linhas malformadas (reject_errors)."""
    ruins = csv.um("select count(*) from ruins")[0]
    malformadas = csv.um("select count(distinct (file_id, line)) from reject_errors")[0]
    res.linhas_quarentena = ruins + malformadas
    itens = [(0, m, c) for m, c in csv.db.execute(
        f"select motivo, conteudo from ruins limit {MAX_QUARENTENA_POR_ARQUIVO}").fetchall()]
    itens += [(ln, f"linha malformada: {tipo}", json.dumps({"linha": txt}, ensure_ascii=False))
              for ln, tipo, txt in csv.db.execute(
                  "select line, any_value(error_type::varchar), any_value(csv_line) from reject_errors "
                  f"group by line limit {MAX_QUARENTENA_POR_ARQUIVO}").fetchall()]
    for ln, motivo, conteudo in itens[:MAX_QUARENTENA_POR_ARQUIVO]:
        res.motivos[motivo] = res.motivos.get(motivo, 0) + 1
    if itens:
        with conn.cursor() as cur:
            cur.executemany("insert into public.ingestao_quarentena (carga_id, linha, motivo, conteudo) "
                            "values (%s, %s, %s, %s::jsonb)",
                            [(res.carga_id, ln, m, c) for ln, m, c in itens[:MAX_QUARENTENA_POR_ARQUIVO]])


def _exigir_colunas(csv: _Csv, membro: str, *nomes: str) -> list[str]:
    cols = csv.colunas()
    faltam = [n for n in nomes if n not in cols]
    if faltam:
        raise LeituraError(f"{membro}: colunas ausentes no arquivo do TSE: {', '.join(faltam)}")
    return cols


def _lista_sql(valores) -> str:
    return ", ".join(f"'{v}'" for v in sorted(valores))


def _copiar(conn, tabela: str, colunas: str, linhas) -> int:
    n = 0
    with conn.cursor().copy(f"copy public.{tabela} ({colunas}) from stdin") as cp:
        for linha in linhas:
            cp.write_row(linha)
            n += 1
    return n


# ---------------------------------------------------------------------------
# Votos por seção
# ---------------------------------------------------------------------------

def _votos(conn, zf, membro: str, uf: Optional[str], ano: int, ufs: Optional[set[str]], res: ResultadoCarga) -> None:
    presidente = uf == UF_PRESIDENTE
    with _Csv(zf, membro) as csv:
        cols = _exigir_colunas(csv, membro, "ANO_ELEICAO", "CD_ELEICAO", "DS_ELEICAO", "NR_TURNO", "SG_UF",
                               "CD_MUNICIPIO", "NR_ZONA", "NR_SECAO", "CD_CARGO", "NR_VOTAVEL", "QT_VOTOS")
        sq = "greatest(coalesce(try_cast(SQ_CANDIDATO as bigint), 0), 0)" if "SQ_CANDIDATO" in cols else "0::bigint"
        filtro = f"where upper(trim(SG_UF)) in ({_lista_sql(ufs)})" if presidente and ufs else ""
        csv.db.execute(f"""
            create table linhas as
            select try_cast(ANO_ELEICAO as smallint) ano, try_cast(CD_ELEICAO as integer) el,
                   try_cast(NR_TURNO as smallint) turno, upper(trim(SG_UF)) uf, try_cast(CD_MUNICIPIO as integer) mun,
                   try_cast(NR_ZONA as smallint) zona, try_cast(NR_SECAO as smallint) secao,
                   try_cast(CD_CARGO as smallint) cargo, try_cast(NR_VOTAVEL as integer) nr, {sq} sq,
                   try_cast(QT_VOTOS as integer) votos, DS_ELEICAO ds, NM_TIPO_ELEICAO nmt, DT_ELEICAO dt,
                   NM_MUNICIPIO nm_mun
              from {csv.ler()} {filtro}""")
        ufs_ok = _UFS_SQL if presidente else f"'{uf}'"
        cargos = str(CARGO_PRESIDENTE) if presidente else ", ".join(str(c) for c in sorted(CARGOS_VALIDOS)
                                                                    if c != CARGO_PRESIDENTE)
        valido = (f"coalesce(ano = {int(ano)} and el is not null and turno in (1, 2) and uf in ({ufs_ok}) "
                  f"and mun is not null and zona >= 0 and secao >= 1 and cargo in ({cargos}) "
                  "and nr >= 1 and votos >= 0, false)")
        csv.db.execute(f"""create view ruins as select 'valores inválidos ou fora do escopo do arquivo' motivo,
                                  to_json(l)::varchar conteudo from linhas l where not {valido}""")
        csv.db.execute(f"create view boas as select * from linhas where {valido}")
        _quarentena(conn, res, csv)
        res.linhas_carregadas, soma = csv.um("select count(*), coalesce(sum(votos), 0) from boas")
        res.linhas_lidas = res.linhas_carregadas + res.linhas_quarentena
        res.total_arquivo = int(soma)
        if not res.linhas_carregadas:
            if res.linhas_lidas:
                raise RuntimeError("Nenhuma linha válida no arquivo.")
            return

        _dimensoes(conn, csv, ano)

        escopo, params = "ano = %s and sg_uf = %s and cd_cargo <> %s", (ano, uf, CARGO_PRESIDENTE)
        if presidente:
            alvo = sorted(ufs) if ufs else sorted(UFS_VALIDAS)
            escopo, params = "ano = %s and sg_uf = any(%s) and cd_cargo = %s", (ano, alvo, CARGO_PRESIDENTE)
        for tabela in ("votos_secao_cand", "totais_secao"):
            conn.execute(f"delete from public.{tabela} where {escopo}", params)

        chave = "ano, el, turno, uf, mun, zona, cargo"
        csv.db.execute(f"""create table porsecao as
            select {chave}, nr, sq, secao, sum(votos)::integer votos from boas group by {chave}, nr, sq, secao""")
        _copiar(conn, "votos_secao_cand",
                "ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo, nr_votavel, sq_candidato, "
                "qt_votos, secoes, votos, carga_id",
                csv.lotes(f"""select {chave}, nr, sq, sum(votos)::integer, list(secao order by secao),
                                     list(votos order by secao), {res.carga_id}
                                from porsecao group by {chave}, nr, sq"""))
        prop = ", ".join(map(str, PROPORCIONAIS))
        legenda = f"cargo in ({prop}) and nr < 100"
        _copiar(conn, "totais_secao",
                "ano, cd_eleicao, nr_turno, sg_uf, cd_municipio_tse, nr_zona, cd_cargo, secoes, nominais, legenda, "
                "brancos, nulos, carga_id",
                csv.lotes(f"""
                    with s as (
                      select {chave}, secao,
                             coalesce(sum(votos) filter (nr = 95), 0) b, coalesce(sum(votos) filter (nr = 96), 0) n,
                             coalesce(sum(votos) filter (nr not in (95, 96) and {legenda}), 0) l,
                             coalesce(sum(votos) filter (nr not in (95, 96) and not ({legenda})), 0) v
                        from porsecao group by {chave}, secao)
                    select {chave}, list(secao order by secao), list(v::integer order by secao),
                           list(l::integer order by secao), list(b::integer order by secao),
                           list(n::integer order by secao), {res.carga_id}
                      from s group by {chave}"""))
    # Confere o que foi gravado somando os vetores, não só a coluna de total.
    vetores, coluna = conn.execute(
        f"""select coalesce(sum((select sum(x) from unnest(votos) x)), 0), coalesce(sum(qt_votos), 0)
              from public.votos_secao_cand where {escopo}""", params).fetchone()
    totais = conn.execute(
        f"""select coalesce(sum((select sum(x) from unnest(nominais || legenda || brancos || nulos) x)), 0)
              from public.totais_secao where {escopo}""", params).fetchone()[0]
    if not vetores == coluna == totais:
        raise RuntimeError(f"Totais por seção divergentes: {vetores}, {coluna}, {totais}")
    res.total_banco = int(vetores)


def _dimensoes(conn, csv: _Csv, ano: int) -> None:
    """Eleições e municípios citados no arquivo; não altera o que outras cargas já gravaram."""
    with conn.cursor() as cur:
        cur.executemany(
            """insert into public.eleicoes (ano, cd_eleicao, ds_eleicao, nm_tipo_eleicao, dt_eleicao)
               values (%s, %s, %s, %s, to_date(%s, 'DD/MM/YYYY')) on conflict do nothing""",
            csv.db.execute("""select ano, el, coalesce(any_value(ds), 'Eleição'), any_value(nmt),
                                     any_value(dt) filter (regexp_full_match(dt, '\\d{2}/\\d{2}/\\d{4}'))
                                from boas group by ano, el""").fetchall())
        cur.executemany("""insert into public.municipios_tse (cd_municipio_tse, uf, nome) values (%s, %s, %s)
                           on conflict do nothing""",
                        csv.db.execute("select mun, any_value(uf), any_value(nm_mun) from boas "
                                       "where nm_mun is not null group by mun").fetchall())


# ---------------------------------------------------------------------------
# Locais de votação e bairros
# ---------------------------------------------------------------------------

def _locais(conn, zf, membro: str, uf: Optional[str], ano: int, ufs: Optional[set[str]], res: ResultadoCarga) -> None:
    def texto(c):
        return f"nullif(nullif(nullif(nullif(trim(regexp_replace({c}, '\\s+', ' ', 'g')), ''), '-1'), '#NULO#'), '#NE#')"

    def coord(c, lim):
        n = f"try_cast(replace({c}, ',', '.') as double)"
        return f"case when {n} between -{lim} and {lim} and {n} not in (-1, 0) then {n} end"

    alvo = {uf} if uf else ufs
    with _Csv(zf, membro) as csv:
        _exigir_colunas(csv, membro, "AA_ELEICAO", "NR_TURNO", "SG_UF", "CD_MUNICIPIO", "NR_ZONA", "NR_SECAO",
                        "NR_LOCAL_VOTACAO", "NM_LOCAL_VOTACAO", "DS_ENDERECO", "NM_BAIRRO", "NR_CEP",
                        "NR_LATITUDE", "NR_LONGITUDE", "QT_ELEITOR_SECAO")
        filtro = f"where upper(trim(SG_UF)) in ({_lista_sql(ufs)})" if ufs and not uf else ""
        csv.db.execute(f"""
            create table linhas as
            select try_cast(AA_ELEICAO as smallint) ano, try_cast(NR_TURNO as smallint) turno, upper(trim(SG_UF)) uf,
                   try_cast(CD_MUNICIPIO as integer) mun, try_cast(NR_ZONA as smallint) zona,
                   try_cast(NR_SECAO as smallint) secao, try_cast(NR_LOCAL_VOTACAO as integer) nr_local,
                   {texto('NM_LOCAL_VOTACAO')} nome, {texto('DS_ENDERECO')} endereco, {texto('NM_BAIRRO')} bairro,
                   {texto('NR_CEP')} cep, {coord('NR_LATITUDE', 90)} lat, {coord('NR_LONGITUDE', 180)} lon,
                   try_cast(QT_ELEITOR_SECAO as integer) aptos
              from {csv.ler()} {filtro}""")
        validas = f"'{uf}'" if uf else _UFS_SQL
        valido = (f"coalesce(ano = {int(ano)} and turno in (1, 2) and uf in ({validas}) and mun is not null "
                  "and zona >= 0 and secao >= 1 and nr_local is not null and aptos >= 0, false)")
        csv.db.execute(f"""create view ruins as select 'valores inválidos' motivo, to_json(l)::varchar conteudo
                             from linhas l where not {valido}""")
        _quarentena(conn, res, csv)
        # Marcadores de cadastro não são nomes de bairro.
        csv.db.execute(f"""
            create table boas as
            select * replace (case when regexp_matches(upper(bairro), '^N[AÃ]O (UTILIZAR|INFORMAD)|^SEM BAIRRO')
                                     or upper(bairro) = 'BAIRRO'
                                     or not regexp_matches(strip_accents(bairro), '[A-Za-z0-9]')
                                   then null else bairro end as bairro)
              from linhas where {valido}""")
        res.linhas_carregadas, distintas, soma = csv.um(
            "select count(*), count(distinct (turno, uf, mun, zona, secao)), coalesce(sum(aptos), 0) from boas")
        res.linhas_lidas = res.linhas_carregadas + res.linhas_quarentena
        res.total_arquivo = int(soma)
        if not res.linhas_carregadas:
            raise RuntimeError("Nenhuma linha válida no arquivo.")
        if distintas != res.linhas_carregadas:
            raise RuntimeError("Seção repetida no cadastro de locais: cada seção deve ter um único local.")
        lista = sorted(alvo) if alvo else sorted(UFS_VALIDAS)
        conn.execute("delete from public.locais_votacao where ano = %s and sg_uf = any(%s)", (ano, lista))
        _copiar(conn, "locais_votacao",
                "ano, nr_turno, sg_uf, cd_municipio_tse, nr_zona, nr_local, ordem, nm_local, ds_endereco, nm_bairro, "
                "bairro_chave, nr_cep, latitude, longitude, secoes, aptos, qt_eleitores, carga_id",
                csv.lotes(f"""
                    with g as (
                      select ano, turno, uf, mun, zona, nr_local, nome, endereco, bairro, any_value(cep) cep,
                             any_value(lat) lat, any_value(lon) lon, list(secao order by secao) secoes,
                             list(aptos order by secao) aptos, sum(aptos)::integer total
                        from boas group by all)
                    select ano, turno, uf, mun, zona, nr_local,
                           row_number() over (partition by turno, uf, mun, zona, nr_local
                                              order by len(secoes) desc, nome, endereco, bairro),
                           nome, endereco, bairro, lower(strip_accents(bairro)), cep, lat, lon, secoes, aptos, total,
                           {res.carga_id} from g"""))
    vetores, coluna = conn.execute(
        """select coalesce(sum((select sum(x) from unnest(aptos) x)), 0), coalesce(sum(qt_eleitores), 0)
             from public.locais_votacao where ano = %s and sg_uf = any(%s)""", (ano, lista)).fetchone()
    if vetores != coluna:
        raise RuntimeError(f"Eleitores por local divergentes: {vetores}, {coluna}")
    res.total_banco = int(vetores)


# ---------------------------------------------------------------------------
# Fotos
# ---------------------------------------------------------------------------

def converter_foto(dados: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(dados), formats=("JPEG", "PNG")) as im:
        if im.width * im.height > 40_000_000:
            raise ValueError("imagem grande demais")
        im.draft("RGB", FOTO_TAMANHO)
        im = im.convert("RGB")
        im.thumbnail(FOTO_TAMANHO)
        saida = io.BytesIO()
        im.save(saida, "WEBP", quality=75, method=4)
        return saida.getvalue()


def _fotos(conn, zf, membro: str, uf: str, ano: int, ufs, res: ResultadoCarga) -> None:
    itens: dict[int, zipfile.ZipInfo] = {}
    ruins: list[tuple[str, str]] = []
    for info in zf.infolist():
        nome = Path(info.filename).name
        if info.is_dir() or not nome.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        res.linhas_lidas += 1
        m = RE_FOTO.match(nome)
        if not m or m.group(1).upper() != uf or info.file_size > MAX_FOTO_BYTES:
            ruins.append((nome, "nome ou tamanho de foto inesperado"))
        elif int(m.group(2)) in itens:
            ruins.append((nome, "foto repetida do mesmo candidato"))
        else:
            itens[int(m.group(2))] = info

    conn.execute("delete from public.fotos_candidato where ano = %s and sg_uf = %s", (ano, uf))

    def converter(par):
        sq, dados = par
        try:
            return sq, converter_foto(dados), None
        except Exception as exc:
            return sq, None, f"foto ilegível: {type(exc).__name__}"

    todos = list(itens.items())
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool, \
            conn.cursor().copy("copy public.fotos_candidato (ano, sq_candidato, sg_uf, foto, carga_id) "
                               "from stdin") as cp:
        for i in range(0, len(todos), 200):
            # A leitura do ZIP é sequencial; só a conversão roda em paralelo.
            for sq, foto, erro in pool.map(converter, [(s, zf.read(inf)) for s, inf in todos[i:i + 200]]):
                if erro:
                    ruins.append((itens[sq].filename, erro))
                else:
                    cp.write_row((ano, sq, uf, foto, res.carga_id))
                    res.linhas_carregadas += 1
    res.linhas_quarentena = len(ruins)
    for _, motivo in ruins:
        res.motivos[motivo] = res.motivos.get(motivo, 0) + 1
    if ruins:
        with conn.cursor() as cur:
            cur.executemany("insert into public.ingestao_quarentena (carga_id, linha, motivo, conteudo) "
                            "values (%s, 0, %s, %s::jsonb)",
                            [(res.carga_id, m, json.dumps({"arquivo": n})) for n, m in
                             ruins[:MAX_QUARENTENA_POR_ARQUIVO]])
    if not res.linhas_carregadas:
        raise RuntimeError("Nenhuma foto válida no arquivo.")
    res.total_arquivo = res.linhas_carregadas
    res.total_banco = conn.execute("select count(*) from public.fotos_candidato where ano = %s and sg_uf = %s",
                                   (ano, uf)).fetchone()[0]
