#!/usr/bin/env bash
# POLITIC AI - carrega os dados oficiais no banco deste servidor, em segundo plano.
# Uso (no servidor, na pasta do projeto, SEM sudo):
#   bash deploy/servidor/carregar_dados.sh                 # IBGE + todos os dados do TSE 2012-2026 (resultados, candidatos, eleitorado, pesquisas, contas, votos por seção com bairros, fotos), todas as UFs
#   bash deploy/servidor/carregar_dados.sh 2024 PR         # teste rápido: um ano, uma UF
# Acompanhe com:  tail -f ~/politicai_carga.log
# Pode fechar o PowerShell: a carga continua rodando no servidor.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ANOS="${1:-2012-2026}"
UFS="${2:-}"
LOG="${HOME}/politicai_carga.log"

cd "${REPO_DIR}/backend"
[[ -f .env ]] || { echo "Rode antes: sudo bash deploy/servidor/instalar.sh" >&2; exit 1; }

EXTRA=()
[[ -n "${UFS}" ]] && EXTRA=(--ufs "${UFS}")

nohup bash -c "
  set -a; . ./.env; set +a
  echo \"== Início: \$(date)\"
  .venv/bin/python -m ingestion ibge
  .venv/bin/python -m ingestion tse --conjunto todos --anos '${ANOS}' ${EXTRA[*]:-}
  .venv/bin/python -m ingestion ibge
  echo \"== Fim: \$(date)\"
" > "${LOG}" 2>&1 &

echo "Carga iniciada em segundo plano (anos ${ANOS}${UFS:+, UFs ${UFS}})."
echo "Acompanhe com:  tail -f ${LOG}   (Ctrl+C só para de acompanhar, não interrompe a carga)"
echo "Resultado de cada UF: site > Administração > Cargas de dados."
