#!/usr/bin/env bash
# POLITIC AI - atualiza o servidor com a versão mais recente do GitHub.
# Uso (no servidor, na pasta do projeto, SEM sudo):  bash deploy/servidor/atualizar.sh
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${REPO_DIR}"

echo "==> Baixando a versão mais recente"
git pull --ff-only

echo "==> API: dependências e migrações do banco"
cd backend
.venv/bin/pip install -q -r requirements.txt
set -a; . ./.env; set +a
.venv/bin/python migrar.py --local

echo "==> Site: compilando"
cd ../frontend
npm ci --no-audit --no-fund
npm run build

echo "==> Reiniciando serviços"
sudo systemctl restart politicai-api politicai-web
sleep 5
curl -fsS http://127.0.0.1:8000/health && echo " API OK"
echo "Atualização concluída."
