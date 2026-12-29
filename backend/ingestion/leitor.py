"""Leitura segura dos ZIP/CSV do TSE e adaptadores por conjunto de dados.

Formato publicado pelo TSE: CSV separado por ';', aspas duplas, codificação Latin-1,
cabeçalho na primeira linha. Valores ausentes aparecem como #NULO#, #NE# ou -1/-3.
Cada ZIP nacional traz um CSV por UF e, em anos recentes, também um CSV "BRASIL" com o
conteúdo de todas as UFs; esse arquivo agregado é IGNORADO para não duplicar votos.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Optional

MAX_MEMBRO_BYTES = 8 * 1024**3        # 8 GiB descompactado por arquivo
MAX_TAXA_COMPRESSAO = 200             # proteção contra "zip bomb"
NULOS = {"", "#NULO#", "#NULO", "#NE#", "#NE"}
UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR",
    "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO", "ZZ",
}
UF_PRESIDENTE = "BR"                  # membro "_BR.csv" dos ZIPs de eleição geral
CARGO_PRESIDENTE = 1
CARGOS_VALIDOS = {1, 3, 5, 6, 7, 8, 11, 13}
RE_MEMBRO_UF = re.compile(r"_([A-Z]{2})\.(csv|txt)$", re.IGNORECASE)

csv.field_size_limit(10 * 1024 * 1024)


class LeituraError(ValueError):
    pass


class LinhaInvalida(ValueError):
    pass


def normalizar_nome(texto: Optional[str]) -> str:
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.lower().split())


# ---------------------------------------------------------------------------
# ZIP
# ---------------------------------------------------------------------------

@dataclass
class Membro:
    nome: str
    uf: Optional[str]


def membros_csv(zf: zipfile.ZipFile, ufs: Optional[set[str]] = None) -> list[Membro]:
    """CSVs a carregar. Membro.uf: a UF do arquivo, "BR" (arquivo nacional "_BR") ou None
    (arquivo único com todas as UFs, como o perfil do eleitorado de 2012)."""
    escolhidos = []
    sem_uf: list[str] = []
    tem_uf = False
    for info in zf.infolist():
        nome = info.filename
        if info.is_dir():
            continue
        if nome.startswith("/") or ".." in Path(nome).parts or "\\" in nome:
            raise LeituraError(f"Caminho suspeito dentro do ZIP: {nome}")
        if not nome.lower().endswith((".csv", ".txt")):
            continue
        if info.file_size > MAX_MEMBRO_BYTES:
            raise LeituraError(f"{nome}: tamanho descompactado acima do limite.")
        if info.compress_size and info.file_size / info.compress_size > MAX_TAXA_COMPRESSAO:
            raise LeituraError(f"{nome}: taxa de compressão suspeita.")
        m = RE_MEMBRO_UF.search(nome)
        uf = m.group(1).upper() if m else None
        if uf == UF_PRESIDENTE:
            # "_BR.csv": votos para presidente de todas as UFs (e do exterior, ZZ). Entra sempre;
            # o filtro de UFs é aplicado linha a linha na carga.
            escolhidos.append(Membro(nome, uf))
            continue
        if uf is None or uf not in UFS_VALIDAS:
            # Ex.: arquivo "_BRASIL.csv" (agregado nacional) ou documentação: ignorado.
            if uf is None and not re.search(r"_BRASIL\.(csv|txt)$", nome, re.IGNORECASE):
                sem_uf.append(nome)
            continue
        tem_uf = True
        if ufs and uf not in ufs:
            continue
        escolhidos.append(Membro(nome, uf))
    if not tem_uf and len(sem_uf) == 1:
        escolhidos.append(Membro(sem_uf[0], None))
    return sorted(escolhidos, key=lambda m: m.nome)


# Cabeçalhos antigos (prestação de contas 2012-2016, em português) -> nomes atuais do TSE.
ALIAS_CABECALHO = {
    "SEQUENCIAL_CANDIDATO": "SQ_CANDIDATO", "UF": "SG_UF", "NUMERO_UE": "SG_UE", "SIGLA_DA_UE": "SG_UE",
    "NOME_DA_UE": "NM_UE", "MUNICIPIO": "NM_UE", "SIGLA_PARTIDO": "SG_PARTIDO",
    "NUMERO_CANDIDATO": "NR_CANDIDATO", "CARGO": "DS_CARGO", "NOME_CANDIDATO": "NM_CANDIDATO",
    "CPF_CNPJ_DO_DOADOR": "NR_CPF_CNPJ_DOADOR", "NOME_DO_DOADOR": "NM_DOADOR",
    "SETOR_ECONOMICO_DO_DOADOR": "DS_CNAE_DOADOR", "DATA_DA_RECEITA": "DT_RECEITA", "VALOR_RECEITA": "VR_RECEITA",
    "TIPO_RECEITA": "DS_ORIGEM_RECEITA", "FONTE_RECURSO": "DS_FONTE_RECEITA", "ESPECIE_RECURSO": "DS_ESPECIE_RECEITA",
    "DESCRICAO_DA_RECEITA": "DS_RECEITA",
    "CPF_CNPJ_DO_FORNECEDOR": "NR_CPF_CNPJ_FORNECEDOR", "NOME_DO_FORNECEDOR": "NM_FORNECEDOR",
    "SETOR_ECONOMICO_DO_FORNECEDOR": "DS_CNAE_FORNECEDOR", "DATA_DA_DESPESA": "DT_DESPESA",
    "VALOR_DESPESA": "VR_DESPESA_CONTRATADA", "TIPO_DESPESA": "DS_ORIGEM_DESPESA",
    "DESCRICAO_DA_DESPESA": "DS_DESPESA",
}
RE_ANO_MEMBRO = re.compile(r"_(20\d\d)(?=[_.])")


def _normalizar_cabecalho(c: str) -> str:
    c = c.strip().strip('"')
    t = unicodedata.normalize("NFKD", c)
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).upper()
    t = re.sub(r"[^A-Z0-9]+", "_", t).strip("_")
    return ALIAS_CABECALHO.get(t, t)


def ler_linhas(zf: zipfile.ZipFile, membro: str, encoding: str = "latin-1") -> Iterator[tuple[int, dict]]:
    """Linhas do CSV como dicionário. Layouts antigos sem coluna de ano usam o ano do nome do
    arquivo (ex.: receitas_candidatos_2012_AC.txt); cada linha leva também __LINHA__."""
    with zf.open(membro) as bruto:
        texto = io.TextIOWrapper(bruto, encoding=encoding, newline="")
        leitor = csv.reader(texto, delimiter=";", quotechar='"')
        try:
            cab = next(leitor)
        except StopIteration:
            return
        cab = [_normalizar_cabecalho(c) for c in cab]
        extra = {}
        if "ANO_ELEICAO" not in cab and "AA_ELEICAO" not in cab:
            m = RE_ANO_MEMBRO.search(Path(membro).name)
            if not m or "SQ_CANDIDATO" not in cab:
                raise LeituraError(f"{membro}: cabeçalho não reconhecido (sem ANO_ELEICAO). "
                                   "Layout antigo sem cabeçalho não é suportado por este adaptador.")
            extra["ANO_ELEICAO"] = m.group(1)
        n = len(cab)
        for i, valores in enumerate(leitor, start=2):
            if not valores:
                continue
            if len(valores) != n:
                yield i, {"__erro__": f"{len(valores)} colunas, esperado {n}", "__bruto__": valores}
                continue
            yield i, dict(zip(cab, valores)) | extra | {"__LINHA__": i}


# ---------------------------------------------------------------------------
# Conversões
# ---------------------------------------------------------------------------

def _txt(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    v = v.strip()
    return None if v.upper() in NULOS else v


def _int(row: dict, *nomes: str, obrigatorio: bool = True, minimo: Optional[int] = None) -> Optional[int]:
    for nome in nomes:
        if nome in row:
            v = _txt(row[nome])
            if v is None or v in ("-1", "-3"):
                if obrigatorio:
                    raise LinhaInvalida(f"{nome} ausente")
                return None
            try:
                n = int(v)
            except ValueError:
                raise LinhaInvalida(f"{nome} não numérico: {v!r}") from None
            if minimo is not None and n < minimo:
                raise LinhaInvalida(f"{nome} abaixo de {minimo}: {n}")
            return n
    if obrigatorio:
        raise LinhaInvalida(f"coluna ausente: {'/'.join(nomes)}")
    return None


def _data(v: Optional[str]):
    from datetime import datetime

    v = _txt(v)
    if not v:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    return None


def _comum(row: dict, uf_arquivo: Optional[str]) -> dict:
    ano = _int(row, "ANO_ELEICAO")
    if ano < 2012:
        raise LinhaInvalida(f"ano fora do escopo: {ano}")
    uf = (_txt(row.get("SG_UF")) or "").upper()
    if uf not in UFS_VALIDAS:
        raise LinhaInvalida(f"UF inválida: {uf!r}")
    if uf_arquivo and uf != uf_arquivo:
        raise LinhaInvalida(f"UF {uf} diferente da UF do arquivo {uf_arquivo}")
    cargo = _int(row, "CD_CARGO")
    if cargo not in CARGOS_VALIDOS:
        raise LinhaInvalida(f"cargo não suportado: {cargo}")
    turno = _int(row, "NR_TURNO")
    if turno not in (1, 2):
        raise LinhaInvalida(f"turno inválido: {turno}")
    return {
        "ano": ano, "cd_eleicao": _int(row, "CD_ELEICAO"), "nr_turno": turno, "sg_uf": uf,
        "cd_municipio_tse": _int(row, "CD_MUNICIPIO"), "nr_zona": _int(row, "NR_ZONA", minimo=0),
        "cd_cargo": cargo,
    }


def eleicao_de(row: dict) -> dict:
    return {
        "ano": _int(row, "ANO_ELEICAO"), "cd_eleicao": _int(row, "CD_ELEICAO"),
        "ds_eleicao": _txt(row.get("DS_ELEICAO")) or "Eleição",
        "cd_tipo_eleicao": _int(row, "CD_TIPO_ELEICAO", obrigatorio=False),
        "nm_tipo_eleicao": _txt(row.get("NM_TIPO_ELEICAO")),
        "tp_abrangencia": _txt(row.get("TP_ABRANGENCIA")),
        "dt_eleicao": _data(row.get("DT_ELEICAO")),
    }


def municipio_de(row: dict) -> Optional[dict]:
    cd = _int(row, "CD_MUNICIPIO", obrigatorio=False)
    nome = _txt(row.get("NM_MUNICIPIO"))
    if cd is None or not nome:
        return None
    return {"cd_municipio_tse": cd, "uf": (_txt(row.get("SG_UF")) or "").upper(), "nome": nome}


# ---------------------------------------------------------------------------
# Adaptadores
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Adaptador:
    conjunto: str
    tabela: str
    chave: tuple[str, ...]
    medidas: tuple[str, ...]            # colunas somadas quando a chave se repete
    extras: tuple[str, ...]             # colunas não somadas (último valor)
    converter: Callable[[dict, Optional[str]], dict]
    medida_reconciliacao: Optional[str]   # None: reconcilia pelo número de registros
    # Arquivo "_BR.csv": "presidente" = votos para presidente de todas as UFs (tabelas de votos);
    # "uf" = registros nacionais com SG_UF = 'BR' (ex.: candidatos a presidente, pesquisas nacionais).
    modo_br: str = "presidente"
    # Prefixos dos CSVs dentro do ZIP (vários tipos no mesmo ZIP), em ordem de preferência.
    prefixos: tuple[str, ...] = ()
    registra_eleicao: bool = True         # grava a dimensão eleicoes a partir das linhas

    @property
    def colunas(self) -> tuple[str, ...]:
        return self.chave + self.medidas + self.extras


def _cand_munzona(row: dict, uf: Optional[str]) -> dict:
    base = _comum(row, uf)
    sq = _int(row, "SQ_CANDIDATO", minimo=1)
    nr = _int(row, "NR_CANDIDATO", minimo=1)
    votos = _int(row, "QT_VOTOS_NOMINAIS", minimo=0)
    ue = (_txt(row.get("SG_UE")) or "").upper()
    nome = _txt(row.get("NM_CANDIDATO"))
    if not nome:
        raise LinhaInvalida("NM_CANDIDATO ausente")
    urna = _txt(row.get("NM_URNA_CANDIDATO")) or nome
    base |= {"sq_candidato": sq, "qt_votos_nominais": votos,
             "ds_sit_tot_turno": _txt(row.get("DS_SIT_TOT_TURNO"))}
    base["__candidato__"] = {
        "ano": base["ano"], "sq_candidato": sq, "cd_eleicao": base["cd_eleicao"],
        "sg_uf": "BR" if ue == "BR" or base["cd_cargo"] == 1 else base["sg_uf"],
        "sg_ue": ue or base["sg_uf"], "nm_ue": _txt(row.get("NM_UE")), "cd_cargo": base["cd_cargo"],
        "nr_candidato": nr, "nm_candidato": nome, "nm_urna_candidato": urna,
        "nm_social_candidato": _txt(row.get("NM_SOCIAL_CANDIDATO")),
        "nr_partido": _int(row, "NR_PARTIDO", obrigatorio=False),
        "sg_partido": _txt(row.get("SG_PARTIDO")), "nm_partido": _txt(row.get("NM_PARTIDO")),
        "ds_situacao_candidatura": _txt(row.get("DS_SITUACAO_CANDIDATURA")),
        "nm_busca": normalizar_nome(f"{urna} {nome}"),
    }
    return base


def _partido_munzona(row: dict, uf: Optional[str]) -> dict:
    base = _comum(row, uf)
    base |= {
        "nr_partido": _int(row, "NR_PARTIDO", minimo=1),
        "sg_partido": _txt(row.get("SG_PARTIDO")),
        "qt_votos_legenda": _int(row, "QT_VOTOS_LEGENDA_VALIDOS", "QT_VOTOS_LEGENDA", minimo=0),
        "qt_votos_nominais": _int(row, "QT_VOTOS_NOMINAIS_VALIDOS", "QT_VOTOS_NOMINAIS",
                                  obrigatorio=False, minimo=0),
    }
    return base


def _detalhe_munzona(row: dict, uf: Optional[str]) -> dict:
    base = _comum(row, uf)
    opc = dict(obrigatorio=False, minimo=0)
    base |= {
        "qt_aptos": _int(row, "QT_APTOS", **opc),
        "qt_comparecimento": _int(row, "QT_COMPARECIMENTO", **opc),
        "qt_abstencoes": _int(row, "QT_ABSTENCOES", **opc),
        "qt_votos_nominais": _int(row, "QT_VOTOS_NOMINAIS_VALIDOS", "QT_VOTOS_NOMINAIS", **opc),
        "qt_votos_legenda": _int(row, "QT_TOTAL_VOTOS_LEG_VALIDOS", "QT_VOTOS_LEG_VALIDOS",
                                 "QT_VOTOS_LEGENDA", **opc),
        "qt_votos_brancos": _int(row, "QT_VOTOS_BRANCOS", **opc),
        "qt_votos_nulos": _int(row, "QT_TOTAL_VOTOS_NULOS", "QT_VOTOS_NULOS", **opc),
    }
    if base["qt_comparecimento"] is None:
        raise LinhaInvalida("QT_COMPARECIMENTO ausente")
    return base


def _secao(row: dict, uf: Optional[str]) -> dict:
    base = _comum(row, uf)
    base |= {
        "nr_secao": _int(row, "NR_SECAO", minimo=1),
        "nr_local_votacao": _int(row, "NR_LOCAL_VOTACAO", obrigatorio=False),
        "nr_votavel": _int(row, "NR_VOTAVEL", minimo=1),
        "qt_votos": _int(row, "QT_VOTOS", minimo=0),
    }
    return base


_CHAVE_MUNZONA = ("ano", "cd_eleicao", "nr_turno", "sg_uf", "cd_municipio_tse", "nr_zona", "cd_cargo")

ADAPTADORES: dict[str, Adaptador] = {
    "votacao_candidato_munzona": Adaptador(
        "votacao_candidato_munzona", "votos_candidato_munzona", _CHAVE_MUNZONA + ("sq_candidato",),
        ("qt_votos_nominais",), ("ds_sit_tot_turno",), _cand_munzona, "qt_votos_nominais"),
    "votacao_partido_munzona": Adaptador(
        "votacao_partido_munzona", "votos_partido_munzona", _CHAVE_MUNZONA + ("nr_partido",),
        ("qt_votos_legenda", "qt_votos_nominais"), ("sg_partido",), _partido_munzona, "qt_votos_legenda"),
    "detalhe_votacao_munzona": Adaptador(
        "detalhe_votacao_munzona", "detalhe_votacao_munzona", _CHAVE_MUNZONA,
        ("qt_aptos", "qt_comparecimento", "qt_abstencoes", "qt_votos_nominais", "qt_votos_legenda",
         "qt_votos_brancos", "qt_votos_nulos"), (), _detalhe_munzona, "qt_comparecimento"),
    "votacao_secao": Adaptador(
        "votacao_secao", "votos_secao",
        ("ano", "cd_eleicao", "nr_turno", "sg_uf", "cd_municipio_tse", "nr_zona", "nr_secao", "cd_cargo",
         "nr_votavel"), ("qt_votos",), ("nr_local_votacao",), _secao, "qt_votos"),
}
