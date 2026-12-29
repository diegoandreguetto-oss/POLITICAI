"""Linha de comando da ingestão.

Exemplos (PowerShell, dentro de backend/, com DATABASE_URL definida):
  python -m ingestion catalogo --ano 2022
  python -m ingestion ibge --dry-run
  python -m ingestion ibge
  python -m ingestion tse --conjunto votacao_candidato_munzona --anos 2012-2026
  python -m ingestion tse --conjunto votacao_candidato_munzona --anos 2022 --ufs PR,SC
  python -m ingestion tse --conjunto todos --anos 2012-2026
  python -m ingestion tse --conjunto candidatos --anos 2024 --ufs PR
  python -m ingestion tse --conjunto secoes --anos 2012-2026            (locais, bairros e votos por seção)
  python -m ingestion tse --conjunto fotos --anos 2024 --ufs PR
  python -m ingestion tse --conjunto votacao_candidato_munzona --anos 2022 --arquivo C:\\dados\\arquivo.zip --url https://cdn.tse.jus.br/...
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
from pathlib import Path

import psycopg

from . import fontes, ibge
from .carga import carregar_zip
from .secoes import CONJUNTOS_GRANDES, carregar_grande


def _anos(txt: str) -> list[int]:
    anos: set[int] = set()
    for parte in txt.split(","):
        if "-" in parte:
            a, b = (int(x) for x in parte.split("-"))
            anos.update(x for x in fontes.ANOS_ELEITORAIS if a <= x <= b)
        else:
            anos.add(int(parte))
    invalidos = [a for a in anos if a < 2012 or a % 2]
    if invalidos:
        raise SystemExit(f"Anos inválidos (eleições ordinárias a partir de 2012, anos pares): {invalidos}")
    return sorted(anos)


def _conectar() -> psycopg.Connection:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("Defina DATABASE_URL (conexão administrativa do Supabase) antes de rodar a ingestão.")
    return psycopg.connect(url, prepare_threshold=None, autocommit=True)


def cmd_catalogo(args) -> int:
    for conjunto in fontes.CONJUNTOS:
        if conjunto in fontes.POR_UF and not args.uf:
            continue
        info = fontes.resolver_url(conjunto, args.ano, args.uf)
        print(json.dumps({"conjunto": conjunto, "ano": args.ano} | info, ensure_ascii=False))
    return 0


def cmd_ibge(args) -> int:
    dados = ibge.baixar_municipios()
    with _conectar() as conn:
        print(json.dumps(ibge.importar(conn, dados, dry_run=args.dry_run), ensure_ascii=False, indent=2))
        if not args.dry_run:
            v = ibge.vincular_tse_ibge(conn)
            print(json.dumps({"vinculados": v["vinculados"], "sem_vinculo": len(v["sem_vinculo"]),
                              "exemplos_sem_vinculo": v["sem_vinculo"][:20]}, ensure_ascii=False, indent=2))
    return 0


def _apagar(dl: fontes.Download, pasta) -> None:
    if pasta:
        dl.caminho.unlink(missing_ok=True)
    else:
        shutil.rmtree(dl.caminho.parent, ignore_errors=True)


def cmd_tse(args) -> int:
    conjuntos = fontes.GRUPOS.get(args.conjunto, (args.conjunto,))
    ufs = {u.strip().upper() for u in args.ufs.split(",")} if args.ufs else None
    falhas = 0
    with _conectar() as conn:
        for ano in _anos(args.anos):
            baixados: dict[str, fontes.Download] = {}  # receitas e despesas usam o mesmo ZIP
            for conjunto in conjuntos:
                if conjunto not in fontes.POR_UF:
                    alvos = [None]
                elif args.arquivo:
                    if not ufs or len(ufs) != 1:
                        raise SystemExit(f"--arquivo com {conjunto}: informe em --ufs a UF do arquivo (ou BR).")
                    alvos = sorted(ufs)
                else:
                    alvos = fontes.ufs_publicadas(ano, ufs)
                for uf in alvos:
                    if args.arquivo:
                        caminho, url, sha, tam = Path(args.arquivo), fontes.validar_url(args.url), None, None
                    else:
                        info = fontes.resolver_url(conjunto, ano, uf, usar_catalogo=not args.sem_catalogo)
                        dl = baixados.get(info["url"])
                        if dl is None:
                            print(f"[{conjunto} {ano} {uf or ''}] baixando {info['url']} ({info['origem']})", flush=True)
                            try:
                                dl = fontes.baixar(info["url"], Path(args.pasta) if args.pasta else None)
                            except Exception as exc:
                                print(f"  FALHA no download: {exc}", flush=True)
                                falhas += 1
                                continue
                            baixados[info["url"]] = dl
                        else:
                            print(f"[{conjunto} {ano} {uf or ''}] usando o arquivo já baixado", flush=True)
                        caminho, url, sha, tam = dl.caminho, dl.url, dl.sha256, dl.bytes
                    filtro = {uf} if uf and uf != "BR" else (ufs - {"BR"} if ufs else None) or None
                    if conjunto in CONJUNTOS_GRANDES:
                        resultados = carregar_grande(conn, conjunto, caminho, url, sha, tam, ano, filtro)
                        if not args.arquivo and not args.manter_arquivos:
                            _apagar(baixados.pop(info["url"]), args.pasta)  # libera o disco já
                    else:
                        resultados = carregar_zip(conn, conjunto, caminho, url, sha, tam, filtro)
                    for r in resultados:
                        print(f"  {r.uf or 'todas as UFs'}: {r.status} | lidas={r.linhas_lidas} carregadas={r.linhas_carregadas} "
                              f"quarentena={r.linhas_quarentena} soma_arquivo={r.total_arquivo} "
                              f"soma_banco={r.total_banco}" + (f" | erro: {r.erro}" if r.erro else ""), flush=True)
                        falhas += r.status != "concluida"
            if not args.manter_arquivos:
                for dl in baixados.values():
                    _apagar(dl, args.pasta)
    print("Concluído sem falhas." if not falhas else f"Concluído com {falhas} falha(s). Veja ingestao_cargas.")
    return 1 if falhas else 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="python -m ingestion", description="Ingestão TSE/IBGE do POLITIC AI")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("catalogo", help="Mostra os endereços oficiais que seriam usados")
    c.add_argument("--ano", type=int, required=True)
    c.add_argument("--uf")
    c.set_defaults(func=cmd_catalogo)

    i = sub.add_parser("ibge", help="Importa municípios do IBGE e vincula aos códigos do TSE")
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(func=cmd_ibge)

    t = sub.add_parser("tse", help="Baixa e carrega dados do TSE")
    t.add_argument("--conjunto", required=True, choices=list(fontes.CONJUNTOS) + list(fontes.GRUPOS),
                   help="Um conjunto, ou um grupo: resultados, candidatos, eleitorado, pesquisas, contas, "
                        "secoes (locais, bairros e votos por seção), fotos, todos")
    t.add_argument("--anos", required=True, help="Ex.: 2022 ou 2012-2026 ou 2018,2022")
    t.add_argument("--ufs", help="Ex.: PR,SC (padrão: todas)")
    t.add_argument("--pasta", help="Pasta para guardar os downloads")
    t.add_argument("--manter-arquivos", action="store_true")
    t.add_argument("--sem-catalogo", action="store_true", help="Não consultar o CKAN; usar o padrão do CDN")
    t.add_argument("--arquivo", help="Usar um ZIP já baixado (exige --url com o endereço oficial)")
    t.add_argument("--url")
    t.set_defaults(func=cmd_tse)

    args = p.parse_args(argv)
    if getattr(args, "arquivo", None) and not args.url:
        p.error("--arquivo exige --url (endereço oficial de origem, para rastreabilidade)")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
