"""Fontes oficiais: catálogo CKAN do TSE, endereços de arquivos e download seguro.

O endereço de cada arquivo é descoberto no catálogo oficial (CKAN) do TSE. Se o catálogo
estiver indisponível, usa-se o padrão de endereço do CDN do TSE, que é o mesmo publicado no
catálogo (ex.: recurso "Votação nominal por município e zona" do conjunto resultados-2024:
https://cdn.tse.jus.br/estatistica/sead/odsele/votacao_candidato_munzona/votacao_candidato_munzona_2024.zip).
Somente HTTPS em domínios *.tse.jus.br / *.ibge.gov.br é aceito.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx

CKAN_API = "https://dadosabertos.tse.jus.br/api/3/action"
CDN_BASE = "https://cdn.tse.jus.br/estatistica/sead/odsele"
DOMINIOS_PERMITIDOS = ("tse.jus.br", "ibge.gov.br")
ANOS_ELEITORAIS = (2012, 2014, 2016, 2018, 2020, 2022, 2024, 2026)
MAX_DOWNLOAD_BYTES = int(os.environ.get("INGESTAO_MAX_BYTES", str(4 * 1024**3)))  # 4 GiB
USER_AGENT = "politicai-ingestao/0.2"

CONJUNTOS = {
    "votacao_candidato_munzona": "Votação nominal por município e zona",
    "votacao_partido_munzona": "Votação em partido por município e zona",
    "detalhe_votacao_munzona": "Detalhe da apuração por município e zona",
    "votacao_secao": "Votação por seção eleitoral",
    "eleitorado_local_votacao": "Locais de votação (endereço, bairro, coordenadas e seções)",
    "foto_cand": "Fotos oficiais dos candidatos",
    "consulta_cand": "Candidatos (cadastro, sem CPF/título/e-mail)",
    "bem_candidato": "Bens declarados de candidatos",
    "perfil_eleitorado": "Perfil do eleitorado",
    "perfil_comparecimento_abstencao": "Comparecimento e abstenção por perfil",
    "pesquisa_eleitoral": "Pesquisas eleitorais registradas",
    "receitas_candidatos": "Prestação de contas: receitas de candidatos",
    "despesas_candidatos": "Prestação de contas: despesas contratadas de candidatos",
}
# Publicados em um arquivo por UF (e "BR" para presidente, nas eleições gerais).
POR_UF = ("votacao_secao", "foto_cand")
CONTAS = ("receitas_candidatos", "despesas_candidatos")

# Conjunto do catálogo CKAN (dadosabertos.tse.jus.br) em que cada arquivo é publicado.
PACOTE_CKAN = {
    "consulta_cand": "candidatos", "bem_candidato": "candidatos",
    "foto_cand": "candidatos", "eleitorado_local_votacao": "eleitorado",
    "perfil_eleitorado": "eleitorado", "perfil_comparecimento_abstencao": "comparecimento-e-abstencao",
    "pesquisa_eleitoral": "pesquisas-eleitorais",
    "receitas_candidatos": "prestacao-de-contas-eleitorais", "despesas_candidatos": "prestacao-de-contas-eleitorais",
}

# Grupos aceitos em --conjunto.
GRUPOS = {
    "resultados": ("votacao_candidato_munzona", "votacao_partido_munzona", "detalhe_votacao_munzona"),
    "candidatos": ("consulta_cand", "bem_candidato"),
    "eleitorado": ("perfil_eleitorado", "perfil_comparecimento_abstencao"),
    "pesquisas": ("pesquisa_eleitoral",),
    "contas": CONTAS,
    "secoes": ("eleitorado_local_votacao", "votacao_secao"),
    "fotos": ("foto_cand",),
}
UFS_BRASIL = ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI",
              "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")
GRUPOS["todos"] = tuple(c for g in ("resultados", "candidatos", "eleitorado", "pesquisas", "contas", "secoes", "fotos")
                        for c in GRUPOS[g])


class FonteError(RuntimeError):
    pass


def validar_url(url: str) -> str:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not any(host == d or host.endswith("." + d) for d in DOMINIOS_PERMITIDOS):
        raise FonteError(f"URL fora das fontes oficiais permitidas: {url}")
    return url


def ufs_publicadas(ano: int, ufs: Optional[set[str]] = None) -> list[str]:
    """UFs com arquivo próprio nos conjuntos POR_UF. Eleição municipal não tem DF nem BR; o voto
    para presidente (inclusive no exterior) fica no arquivo BR."""
    geral = ano % 4 == 2
    todas = [u for u in UFS_BRASIL if geral or u != "DF"]
    escolhidas = [u for u in todas if not ufs or u in ufs]
    return escolhidas + (["BR"] if geral else [])


def url_padrao(conjunto: str, ano: int, uf: Optional[str] = None) -> str:
    if conjunto not in CONJUNTOS:
        raise FonteError(f"Conjunto desconhecido: {conjunto}")
    if conjunto == "votacao_secao":
        if not uf:
            raise FonteError("votacao_secao é publicado por UF: informe a UF.")
        return f"{CDN_BASE}/votacao_secao/votacao_secao_{ano}_{uf.upper()}.zip"
    if conjunto == "foto_cand":
        if not uf:
            raise FonteError("foto_cand é publicado por UF: informe a UF.")
        base = CDN_BASE.rsplit("/", 1)[0]
        return f"{base}/eleicoes/eleicoes{ano}/fotos/foto_cand{ano}_{uf.upper()}_div.zip"
    if conjunto == "eleitorado_local_votacao":
        return f"{CDN_BASE}/eleitorado_locais_votacao/eleitorado_local_votacao_{ano}.zip"
    if conjunto in CONTAS:
        # Receitas e despesas vêm no mesmo ZIP, cujo nome mudou ao longo dos anos.
        nome = {2012: "prestacao_final_2012", 2014: "prestacao_final_2014", 2016: "prestacao_contas_final_2016"}.get(
            ano, f"prestacao_de_contas_eleitorais_candidatos_{ano}")
        return f"{CDN_BASE}/prestacao_contas/{nome}.zip"
    return f"{CDN_BASE}/{conjunto}/{conjunto}_{ano}.zip"


def descobrir_no_catalogo(conjunto: str, ano: int, uf: Optional[str] = None,
                          client: Optional[httpx.Client] = None) -> Optional[dict]:
    """Procura o recurso no conjunto '<pacote>-<ano>' do catálogo CKAN do TSE."""
    alvo = Path(urlparse(url_padrao(conjunto, ano, uf)).path).name.lower()
    own = client is None
    client = client or httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        pacote = PACOTE_CKAN.get(conjunto, "resultados")
        r = client.get(f"{CKAN_API}/package_show", params={"id": f"{pacote}-{ano}"})
        r.raise_for_status()
        recursos = r.json().get("result", {}).get("resources", [])
    except (httpx.HTTPError, ValueError):
        return None
    finally:
        if own:
            client.close()
    for rec in recursos:
        url = rec.get("url") or ""
        if Path(urlparse(url).path).name.lower() == alvo:
            validar_url(url)
            return {"id": rec.get("id"), "nome": rec.get("name"), "url": url,
                    "modificado": rec.get("last_modified") or rec.get("metadata_modified")}
    return None


def resolver_url(conjunto: str, ano: int, uf: Optional[str] = None, usar_catalogo: bool = True) -> dict:
    if usar_catalogo:
        achado = descobrir_no_catalogo(conjunto, ano, uf)
        if achado:
            return achado | {"origem": "catalogo_ckan"}
    return {"url": url_padrao(conjunto, ano, uf), "origem": "padrao_cdn"}


@dataclass
class Download:
    caminho: Path
    sha256: str
    bytes: int
    url: str


def baixar(url: str, destino_dir: Optional[Path] = None, client: Optional[httpx.Client] = None) -> Download:
    """Download em streaming para disco, com limite de tamanho e SHA-256."""
    validar_url(url)
    destino_dir = Path(destino_dir or tempfile.mkdtemp(prefix="politicai_"))
    destino_dir.mkdir(parents=True, exist_ok=True)
    destino = destino_dir / Path(urlparse(url).path).name
    h = hashlib.sha256()
    total = 0
    own = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(60, read=300),
                                    headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        with client.stream("GET", url) as r:
            validar_url(str(r.url))  # redirecionamento também precisa ser oficial
            if r.status_code != 200:
                raise FonteError(f"HTTP {r.status_code} ao baixar {url}")
            with open(destino, "wb") as f:
                for bloco in r.iter_bytes(1024 * 1024):
                    total += len(bloco)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise FonteError(f"Arquivo excede o limite de {MAX_DOWNLOAD_BYTES} bytes.")
                    h.update(bloco)
                    f.write(bloco)
    finally:
        if own:
            client.close()
    return Download(destino, h.hexdigest(), total, url)
