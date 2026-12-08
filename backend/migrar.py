"""Aplica as migrações SQL em ordem e registra as já aplicadas (pode rodar várias vezes).

Uso (dentro de backend/, com DATABASE_URL definida):
  python migrar.py --local     # PostgreSQL no próprio servidor (Oracle): inclui supabase/local/
  python migrar.py             # Supabase hospedado (alternativa ao SQL Editor)
  python migrar.py --status    # só mostra o que falta aplicar
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

import psycopg

RAIZ = Path(__file__).resolve().parents[1] / "supabase"


def arquivos(local: bool) -> list[Path]:
    lista = sorted((RAIZ / "local").glob("*.sql")) if local else []
    return lista + sorted((RAIZ / "migrations").glob("*.sql"))


def migrar(conn: psycopg.Connection, local: bool, so_status: bool = False) -> list[str]:
    conn.execute("""create table if not exists public.schema_migrations (
                      nome text primary key, sha256 text not null, aplicada_em timestamptz not null default now())""")
    conn.execute("alter table public.schema_migrations enable row level security")
    for papel in ("anon", "authenticated"):
        if conn.execute("select 1 from pg_roles where rolname = %s", (papel,)).fetchone():
            conn.execute(f"revoke all on public.schema_migrations from {papel}")
    feitas = {r[0]: r[1] for r in conn.execute("select nome, sha256 from public.schema_migrations")}
    aplicadas = []
    for arq in arquivos(local):
        sql = arq.read_text(encoding="utf-8")
        h = hashlib.sha256(sql.encode()).hexdigest()
        if arq.name in feitas:
            if feitas[arq.name] != h:
                raise SystemExit(f"A migração {arq.name} foi alterada depois de aplicada. Crie uma nova migração.")
            continue
        if so_status:
            aplicadas.append(arq.name)
            continue
        with conn.transaction():
            conn.execute(sql)
            conn.execute("insert into public.schema_migrations (nome, sha256) values (%s, %s)", (arq.name, h))
        aplicadas.append(arq.name)
    return aplicadas


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Aplica migrações do POLITIC AI")
    p.add_argument("--local", action="store_true", help="Banco no próprio servidor (aplica supabase/local/)")
    p.add_argument("--status", action="store_true")
    args = p.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("Defina DATABASE_URL.")
    with psycopg.connect(url, autocommit=True, prepare_threshold=None) as conn:
        nomes = migrar(conn, args.local, args.status)
    verbo = "Pendentes" if args.status else "Aplicadas agora"
    print(f"{verbo}: {', '.join(nomes) if nomes else 'nenhuma'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
