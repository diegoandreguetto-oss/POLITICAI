"""Conjuntos do TSE além dos resultados: candidaturas, bens, eleitorado, comparecimento por
perfil e pesquisas eleitorais registradas.

Dados pessoais sensíveis publicados pelo TSE (CPF, título de eleitor, e-mail) NÃO são gravados.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from .leitor import (ADAPTADORES, CARGOS_VALIDOS, UFS_VALIDAS, Adaptador, LinhaInvalida, _data, _int, _txt,
                     normalizar_nome)

UFS_COM_BR = UFS_VALIDAS | {"BR"}


def _ano(row: dict) -> int:
    ano = _int(row, "ANO_ELEICAO", "AA_ELEICAO")
    if ano < 2012:
        raise LinhaInvalida(f"ano fora do escopo: {ano}")
    return ano


def _uf(row: dict, uf_arquivo: Optional[str], validas=UFS_COM_BR) -> str:
    uf = (_txt(row.get("SG_UF")) or "").upper()
    if uf not in validas:
        raise LinhaInvalida(f"UF inválida: {uf!r}")
    if uf_arquivo and uf != uf_arquivo:
        raise LinhaInvalida(f"UF {uf} diferente da UF do arquivo {uf_arquivo}")
    return uf


def _cod(row: dict, *nomes: str) -> int:
    """Código de categoria; ausente/#NE vira -1 (faz parte da chave)."""
    v = _int(row, *nomes, obrigatorio=False)
    return -1 if v is None else v


def _dec(row: dict, *nomes: str) -> Optional[Decimal]:
    for nome in nomes:
        if nome in row:
            v = _txt(row[nome])
            if v is None:
                return None
            v = v.replace(".", "").replace(",", ".") if "," in v else v
            try:
                return Decimal(v)
            except InvalidOperation:
                raise LinhaInvalida(f"{nome} não numérico: {v!r}") from None
    return None


def _dia(v: Optional[str]) -> Optional[date]:
    v = _txt(v)
    return _data(v[:10]) if v else None


def _t(row: dict, *nomes: str) -> Optional[str]:
    for n in nomes:
        if n in row:
            return _txt(row[n])
    return None


# ---------------------------------------------------------------------------
# Candidaturas (consulta_cand)
# ---------------------------------------------------------------------------

def _candidatura(row: dict, uf: Optional[str]) -> dict:
    ano = _ano(row)
    sg_uf = _uf(row, uf)
    sq = _int(row, "SQ_CANDIDATO", minimo=1)
    nome = _txt(row.get("NM_CANDIDATO"))
    if not nome:
        raise LinhaInvalida("NM_CANDIDATO ausente")
    urna = _txt(row.get("NM_URNA_CANDIDATO")) or nome
    cargo = _int(row, "CD_CARGO")
    rec = {
        "ano": ano, "sq_candidato": sq, "cd_eleicao": _int(row, "CD_ELEICAO"), "sg_uf": sg_uf,
        "sg_ue": _txt(row.get("SG_UE")), "nm_ue": _txt(row.get("NM_UE")), "cd_cargo": cargo,
        "ds_cargo": _txt(row.get("DS_CARGO")), "nr_candidato": _int(row, "NR_CANDIDATO", minimo=0),
        "nm_candidato": nome, "nm_urna_candidato": urna, "nm_social_candidato": _t(row, "NM_SOCIAL_CANDIDATO"),
        "tp_agremiacao": _t(row, "TP_AGREMIACAO"), "nr_partido": _int(row, "NR_PARTIDO", obrigatorio=False),
        "sg_partido": _t(row, "SG_PARTIDO"), "nm_partido": _t(row, "NM_PARTIDO"),
        "sg_federacao": _t(row, "SG_FEDERACAO"), "nm_coligacao": _t(row, "NM_COLIGACAO"),
        "ds_composicao_coligacao": _t(row, "DS_COMPOSICAO_COLIGACAO"),
        "ds_situacao_candidatura": _t(row, "DS_SITUACAO_CANDIDATURA"),
        "ds_detalhe_situacao_cand": _t(row, "DS_DETALHE_SITUACAO_CAND"),
        "ds_sit_tot_turno": _t(row, "DS_SIT_TOT_TURNO"),
        "sg_uf_nascimento": _t(row, "SG_UF_NASCIMENTO"), "dt_nascimento": _dia(row.get("DT_NASCIMENTO")),
        "nr_idade_data_posse": _int(row, "NR_IDADE_DATA_POSSE", obrigatorio=False),
        "ds_genero": _t(row, "DS_GENERO"), "ds_grau_instrucao": _t(row, "DS_GRAU_INSTRUCAO"),
        "ds_estado_civil": _t(row, "DS_ESTADO_CIVIL"), "ds_cor_raca": _t(row, "DS_COR_RACA"),
        "ds_ocupacao": _t(row, "DS_OCUPACAO"),
        "vr_despesa_max_campanha": _dec(row, "VR_DESPESA_MAX_CAMPANHA"),
        "st_reeleicao": _t(row, "ST_REELEICAO"), "st_declarar_bens": _t(row, "ST_DECLARAR_BENS"),
    }
    if cargo not in CARGOS_VALIDOS:
        return rec  # vice e suplentes: só no cadastro de candidaturas, não na busca de votados
    rec["__candidato__"] = {
        "ano": ano, "sq_candidato": sq, "cd_eleicao": rec["cd_eleicao"], "sg_uf": sg_uf,
        "sg_ue": rec["sg_ue"] or sg_uf, "nm_ue": rec["nm_ue"], "cd_cargo": cargo,
        "nr_candidato": rec["nr_candidato"], "nm_candidato": nome, "nm_urna_candidato": urna,
        "nm_social_candidato": rec["nm_social_candidato"], "nr_partido": rec["nr_partido"],
        "sg_partido": rec["sg_partido"], "nm_partido": rec["nm_partido"],
        "ds_situacao_candidatura": rec["ds_situacao_candidatura"],
        "nm_busca": normalizar_nome(f"{urna} {nome}"),
    }
    return rec


def _bem(row: dict, uf: Optional[str]) -> dict:
    return {
        "ano": _ano(row), "sq_candidato": _int(row, "SQ_CANDIDATO", minimo=1),
        "nr_ordem": _int(row, "NR_ORDEM_BEM_CANDIDATO", "NR_ORDEM_CANDIDATO", minimo=0),
        "sg_uf": _uf(row, uf), "sg_ue": _t(row, "SG_UE"),
        "cd_tipo_bem": _int(row, "CD_TIPO_BEM_CANDIDATO", obrigatorio=False),
        "ds_tipo_bem": _t(row, "DS_TIPO_BEM_CANDIDATO"), "ds_bem": _t(row, "DS_BEM_CANDIDATO"),
        "vr_bem": _dec(row, "VR_BEM_CANDIDATO") or Decimal(0),
    }


# ---------------------------------------------------------------------------
# Eleitorado e comparecimento por perfil (agregados por município, zona, gênero, faixa etária
# e escolaridade; demais recortes do TSE são somados).
# ---------------------------------------------------------------------------

def _perfil_base(row: dict, uf: Optional[str]) -> dict:
    return {
        "ano": _ano(row), "sg_uf": _uf(row, uf, UFS_VALIDAS),
        "cd_municipio_tse": _int(row, "CD_MUNICIPIO"), "nr_zona": _int(row, "NR_ZONA", minimo=0),
        "cd_genero": _cod(row, "CD_GENERO"), "ds_genero": _t(row, "DS_GENERO"),
        "cd_faixa_etaria": _cod(row, "CD_FAIXA_ETARIA"),
        "ds_faixa_etaria": (_t(row, "DS_FAIXA_ETARIA") or "").strip() or None,
        "cd_grau_escolaridade": _cod(row, "CD_GRAU_ESCOLARIDADE"),
        "ds_grau_escolaridade": _t(row, "DS_GRAU_ESCOLARIDADE"),
    }


def _eleitorado(row: dict, uf: Optional[str]) -> dict:
    opc = dict(obrigatorio=False, minimo=0)
    rec = _perfil_base(row, uf)
    rec |= {
        "qt_eleitores": _int(row, "QT_ELEITORES", "QT_ELEITORES_PERFIL", minimo=0),
        "qt_eleitores_biometria": _int(row, "QT_ELEITORES_BIOMETRIA", **opc) or 0,
        "qt_eleitores_deficiencia": _int(row, "QT_ELEITORES_DEFICIENCIA", **opc) or 0,
    }
    return rec


def _comparecimento(row: dict, uf: Optional[str]) -> dict:
    rec = _perfil_base(row, uf)
    turno = _int(row, "NR_TURNO")
    if turno not in (1, 2):
        raise LinhaInvalida(f"turno inválido: {turno}")
    rec |= {
        "nr_turno": turno,
        "qt_aptos": _int(row, "QT_APTOS", minimo=0),
        "qt_comparecimento": _int(row, "QT_COMPARECIMENTO", minimo=0),
        "qt_abstencao": _int(row, "QT_ABSTENCAO", "QT_ABSTENCOES", minimo=0),
    }
    return rec


# ---------------------------------------------------------------------------
# Pesquisas eleitorais registradas
# ---------------------------------------------------------------------------

def _pesquisa(row: dict, uf: Optional[str]) -> dict:
    prot = _txt(row.get("NR_PROTOCOLO_REGISTRO"))
    if not prot:
        raise LinhaInvalida("NR_PROTOCOLO_REGISTRO ausente")
    return {
        "ano": _ano(row), "nr_protocolo_registro": prot, "sg_uf": _uf(row, uf),
        "sg_ue": _t(row, "SG_UE"), "nm_ue": _t(row, "NM_UE"), "ds_cargo": _t(row, "DS_CARGO"),
        "dt_registro": _dia(row.get("DT_REGISTRO")), "st_pesquisa_propria": _t(row, "ST_PESQUISA_PROPRIA"),
        "nr_cnpj_empresa": _t(row, "NR_CNPJ_EMPRESA"), "nm_empresa": _t(row, "NM_EMPRESA"),
        "nm_empresa_fantasia": _t(row, "NM_EMPRESA_FANTASIA"),
        "dt_inicio_pesquisa": _dia(row.get("DT_INICIO_PESQUISA")),
        "dt_fim_pesquisa": _dia(row.get("DT_FIM_PESQUISA")),
        "dt_divulgacao": _dia(row.get("DT_DIVULGACAO")),
        "qt_entrevistado": _int(row, "QT_ENTREVISTADO", obrigatorio=False, minimo=0),
        "vr_pesquisa": _dec(row, "VR_PESQUISA"), "nm_estatistico_resp": _t(row, "NM_ESTATISTICO_RESP"),
        "ds_metodologia_pesquisa": _t(row, "DS_METODOLOGIA_PESQUISA"),
        "ds_plano_amostral": _t(row, "DS_PLANO_AMOSTRAL"),
    }


_PERFIL_CHAVE = ("ano", "sg_uf", "cd_municipio_tse", "nr_zona", "cd_genero", "cd_faixa_etaria",
                 "cd_grau_escolaridade")
_PERFIL_DS = ("ds_genero", "ds_faixa_etaria", "ds_grau_escolaridade")
_CANDIDATURA_EXTRAS = (
    "cd_eleicao", "sg_uf", "sg_ue", "nm_ue", "cd_cargo", "ds_cargo", "nr_candidato", "nm_candidato",
    "nm_urna_candidato", "nm_social_candidato", "tp_agremiacao", "nr_partido", "sg_partido", "nm_partido",
    "sg_federacao", "nm_coligacao", "ds_composicao_coligacao", "ds_situacao_candidatura",
    "ds_detalhe_situacao_cand", "ds_sit_tot_turno", "sg_uf_nascimento", "dt_nascimento",
    "nr_idade_data_posse", "ds_genero", "ds_grau_instrucao", "ds_estado_civil", "ds_cor_raca", "ds_ocupacao",
    "vr_despesa_max_campanha", "st_reeleicao", "st_declarar_bens")
_PESQUISA_EXTRAS = (
    "sg_uf", "sg_ue", "nm_ue", "ds_cargo", "dt_registro", "st_pesquisa_propria", "nr_cnpj_empresa",
    "nm_empresa", "nm_empresa_fantasia", "dt_inicio_pesquisa", "dt_fim_pesquisa", "dt_divulgacao",
    "qt_entrevistado", "vr_pesquisa", "nm_estatistico_resp", "ds_metodologia_pesquisa", "ds_plano_amostral")

EXTRAS: dict[str, Adaptador] = {
    "consulta_cand": Adaptador(
        "consulta_cand", "candidaturas", ("ano", "sq_candidato"), (), _CANDIDATURA_EXTRAS, _candidatura,
        None, modo_br="uf"),
    "bem_candidato": Adaptador(
        "bem_candidato", "bens_candidato", ("ano", "sq_candidato", "nr_ordem"), ("vr_bem",),
        ("sg_uf", "sg_ue", "cd_tipo_bem", "ds_tipo_bem", "ds_bem"), _bem, "vr_bem",
        modo_br="uf", registra_eleicao=False),
    "perfil_eleitorado": Adaptador(
        "perfil_eleitorado", "perfil_eleitorado", _PERFIL_CHAVE,
        ("qt_eleitores", "qt_eleitores_biometria", "qt_eleitores_deficiencia"), _PERFIL_DS, _eleitorado,
        "qt_eleitores", modo_br="uf", registra_eleicao=False),
    "perfil_comparecimento_abstencao": Adaptador(
        "perfil_comparecimento_abstencao", "perfil_comparecimento", _PERFIL_CHAVE[:1] + ("nr_turno",) + _PERFIL_CHAVE[1:],
        ("qt_aptos", "qt_comparecimento", "qt_abstencao"), _PERFIL_DS, _comparecimento, "qt_comparecimento",
        modo_br="uf", registra_eleicao=False),
    "pesquisa_eleitoral": Adaptador(
        "pesquisa_eleitoral", "pesquisas_eleitorais", ("ano", "nr_protocolo_registro"), (), _PESQUISA_EXTRAS,
        _pesquisa, None, modo_br="uf", registra_eleicao=False),
}

ADAPTADORES.update(EXTRAS)


# ---------------------------------------------------------------------------
# Prestação de contas de candidatos (receitas e despesas contratadas), linha a linha.
# CPF de pessoas físicas (doadores, fornecedores, candidatos) NÃO é gravado; CNPJ sim.
# 2018+: cada lançamento tem SQ_RECEITA/SQ_DESPESA, que pode se repetir entre prestações
# (parcial, final, 2º turno) e é gravado uma vez só. 2012-2016: sem identificador; usa a linha.
# ---------------------------------------------------------------------------

def _cnpj(v: Optional[str]) -> Optional[str]:
    d = "".join(ch for ch in (v or "") if ch.isdigit())
    return d if len(d) == 14 else None


def _lancamento_base(row: dict, uf: Optional[str], campo_sq: str) -> dict:
    sq = _txt(row.get(campo_sq))
    return {
        "ano": _ano(row), "id_lancamento": f"S{sq}" if sq and sq not in ("-1", "-3") else f"L{row['__LINHA__']}",
        "sg_uf": _uf(row, uf), "sg_ue": _t(row, "SG_UE"), "nm_ue": _t(row, "NM_UE"),
        "sq_candidato": _int(row, "SQ_CANDIDATO", minimo=1),
        "nr_candidato": _int(row, "NR_CANDIDATO", obrigatorio=False),
        "ds_cargo": _t(row, "DS_CARGO"), "sg_partido": _t(row, "SG_PARTIDO"),
        "tp_prestacao_contas": _t(row, "TP_PRESTACAO_CONTAS"),
    }


def _receita(row: dict, uf: Optional[str]) -> dict:
    rec = _lancamento_base(row, uf, "SQ_RECEITA")
    vr = _dec(row, "VR_RECEITA")
    if vr is None:
        raise LinhaInvalida("VR_RECEITA ausente")
    rec |= {
        "ds_fonte_receita": _t(row, "DS_FONTE_RECEITA"), "ds_origem_receita": _t(row, "DS_ORIGEM_RECEITA"),
        "ds_natureza_receita": _t(row, "DS_NATUREZA_RECEITA"), "ds_especie_receita": _t(row, "DS_ESPECIE_RECEITA"),
        "nm_doador": _t(row, "NM_DOADOR_RFB", "NM_DOADOR") or _t(row, "NM_DOADOR"),
        "nr_cnpj_doador": _cnpj(row.get("NR_CPF_CNPJ_DOADOR")),
        "ds_cnae_doador": _t(row, "DS_CNAE_DOADOR"), "sg_partido_doador": _t(row, "SG_PARTIDO_DOADOR"),
        "dt_receita": _dia(row.get("DT_RECEITA")), "ds_receita": _t(row, "DS_RECEITA"), "vr_receita": vr,
    }
    return rec


def _despesa(row: dict, uf: Optional[str]) -> dict:
    rec = _lancamento_base(row, uf, "SQ_DESPESA")
    vr = _dec(row, "VR_DESPESA_CONTRATADA", "VR_DESPESA")
    if vr is None:
        raise LinhaInvalida("VR_DESPESA ausente")
    rec |= {
        "ds_tipo_fornecedor": _t(row, "DS_TIPO_FORNECEDOR"),
        "nm_fornecedor": _t(row, "NM_FORNECEDOR_RFB", "NM_FORNECEDOR") or _t(row, "NM_FORNECEDOR"),
        "nr_cnpj_fornecedor": _cnpj(row.get("NR_CPF_CNPJ_FORNECEDOR")),
        "ds_cnae_fornecedor": _t(row, "DS_CNAE_FORNECEDOR"), "ds_origem_despesa": _t(row, "DS_ORIGEM_DESPESA"),
        "dt_despesa": _dia(row.get("DT_DESPESA")), "ds_despesa": _t(row, "DS_DESPESA"), "vr_despesa": vr,
    }
    return rec


_LANC = ("sg_ue", "nm_ue", "sq_candidato", "nr_candidato", "ds_cargo", "sg_partido", "tp_prestacao_contas")
EXTRAS_CONTAS = {
    "receitas_candidatos": Adaptador(
        "receitas_candidatos", "receitas_candidatos", ("ano", "sg_uf", "id_lancamento"), (),
        _LANC + ("ds_fonte_receita", "ds_origem_receita", "ds_natureza_receita", "ds_especie_receita", "nm_doador",
                 "nr_cnpj_doador", "ds_cnae_doador", "sg_partido_doador", "dt_receita", "ds_receita", "vr_receita"),
        _receita, None, modo_br="uf", registra_eleicao=False,
        prefixos=(r"receitas_candidatos_prestacao_contas_final_\d{4}_", r"receitas_candidatos_\d{4}_")),
    "despesas_candidatos": Adaptador(
        "despesas_candidatos", "despesas_candidatos", ("ano", "sg_uf", "id_lancamento"), (),
        _LANC + ("ds_tipo_fornecedor", "nm_fornecedor", "nr_cnpj_fornecedor", "ds_cnae_fornecedor",
                 "ds_origem_despesa", "dt_despesa", "ds_despesa", "vr_despesa"),
        _despesa, None, modo_br="uf", registra_eleicao=False,
        prefixos=(r"despesas_contratadas_candidatos_\d{4}_", r"despesas_candidatos_prestacao_contas_final_\d{4}_",
                  r"despesas_candidatos_\d{4}_")),
}
ADAPTADORES.update(EXTRAS_CONTAS)
