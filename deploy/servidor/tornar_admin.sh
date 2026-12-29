#!/usr/bin/env bash
# POLITIC AI - torna administrador o usuário com este e-mail.
# A pessoa precisa ter entrado no site pelo menos uma vez antes.
# Uso (no servidor, na pasta do projeto, SEM sudo):  bash deploy/servidor/tornar_admin.sh voce@exemplo.com
set -euo pipefail
EMAIL="${1:-}"
[[ "${EMAIL}" == *@* ]] || { echo "Uso: bash deploy/servidor/tornar_admin.sh voce@exemplo.com" >&2; exit 1; }
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${REPO_DIR}/backend"
set -a; . ./.env; set +a
.venv/bin/python - "${EMAIL}" <<'EOF'
import os, sys, psycopg
email = sys.argv[1]
with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
    row = conn.execute("select id from auth.users where lower(email) = lower(%s)", (email,)).fetchone()
    if not row:
        sys.exit(f"Usuário {email} não encontrado. Entre no site uma vez com esse e-mail e tente de novo.")
    conn.execute("insert into public.admins (user_id, note) values (%s, 'definido por tornar_admin.sh') "
                 "on conflict do nothing", (row[0],))
    print(f"{email} agora é administrador. Saia e entre de novo no site.")
EOF
