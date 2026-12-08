#!/usr/bin/env bash
# POLITIC AI - instalação completa em um servidor Ubuntu 24.04 (Oracle Cloud).
#
# Arquitetura: login no Supabase Auth (gratuito); banco PostgreSQL, API e site neste servidor.
#
# Uso (no servidor, dentro da pasta do projeto clonada do GitHub):
#   sudo bash deploy/oracle/instalar.sh
#
# Pergunta só o necessário (domínios, URL e chave pública do Supabase, e-mail), instala
# PostgreSQL, Python, Node.js 22 e Caddy (HTTPS automático), cria o banco com senha
# aleatória, aplica as migrações, compila o site, cria os serviços (reiniciam sozinhos),
# agenda backup diário do banco e libera as portas 80/443.
# Pode ser executado de novo com segurança: reaproveita configurações e senha já gravadas.
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Rode com sudo: sudo bash deploy/oracle/instalar.sh" >&2
  exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DONO="${SUDO_USER:-ubuntu}"
BACKEND_ENV="${REPO_DIR}/backend/.env"
FRONTEND_ENV="${REPO_DIR}/frontend/.env.local"
DB_NOME="politicai"
DB_USUARIO="politicai"
BACKUP_DIR="/var/backups/politicai"

passo() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
erro() { printf '\033[1;31mERRO: %s\033[0m\n' "$*" >&2; exit 1; }

[[ -f "${REPO_DIR}/backend/app/main.py" && -f "${REPO_DIR}/frontend/package.json" ]] \
  || erro "Execute a partir da pasta do projeto POLITICAI (não encontrei backend/ e frontend/)."
grep -qi ubuntu /etc/os-release || erro "Este script foi feito para Ubuntu."

valor_atual() { if [[ -f "$1" ]]; then grep -E "^$2=" "$1" | head -1 | cut -d= -f2- || true; fi; }

perguntar() { # variável  mensagem  arquivo  chave
  local atual resposta=""
  atual="$(valor_atual "$3" "$4")"
  if [[ -n "${atual}" ]]; then
    read -r -p "$2 [Enter mantém: ${atual}]: " resposta || true
  else
    while [[ -z "${resposta}" ]]; do read -r -p "$2: " resposta; done
  fi
  printf -v "$1" '%s' "${resposta:-$atual}"
}

passo "Configuração (as respostas ficam só neste servidor)"
perguntar DOMINIO_SITE "Domínio do SITE (ex.: politicai.com.br)" "${BACKEND_ENV}" SITE_DOMAIN
perguntar DOMINIO_API "Domínio da API (ex.: api.politicai.com.br)" "${BACKEND_ENV}" API_DOMAIN
perguntar SUPABASE_URL "Supabase Project URL (https://xxxx.supabase.co)" "${BACKEND_ENV}" SUPABASE_URL
perguntar SUPABASE_ANON_KEY "Supabase chave anon/publishable (pública)" "${BACKEND_ENV}" SUPABASE_ANON_KEY
perguntar EMAIL_HTTPS "Seu e-mail (avisos do certificado HTTPS)" "${BACKEND_ENV}" HTTPS_EMAIL

for d in "${DOMINIO_SITE}" "${DOMINIO_API}"; do
  [[ "${d}" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || erro "Domínio inválido: ${d} (escreva sem https:// e sem barra)."
done
[[ "${DOMINIO_SITE}" != "${DOMINIO_API}" ]] || erro "Site e API precisam de domínios diferentes."
[[ "${SUPABASE_URL}" =~ ^https://[A-Za-z0-9.-]+$ ]] || erro "SUPABASE_URL deve ser como https://xxxx.supabase.co"
[[ "${EMAIL_HTTPS}" == *@* ]] || erro "E-mail inválido."

passo "Atualizando o sistema e instalando pacotes"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y git curl ca-certificates gnupg openssl debian-keyring debian-archive-keyring \
  apt-transport-https python3 python3-venv python3-dev build-essential iptables-persistent postgresql

if ! command -v node >/dev/null || [[ "$(node -v | cut -d. -f1 | tr -d v)" -lt 22 ]]; then
  passo "Instalando Node.js 22"
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y nodejs
fi

if ! command -v caddy >/dev/null; then
  passo "Instalando Caddy (HTTPS automático)"
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y
  apt-get install -y caddy
fi

passo "Liberando as portas 80 e 443 no firewall do Ubuntu"
for porta in 80 443; do
  iptables -C INPUT -p tcp --dport "${porta}" -m state --state NEW -j ACCEPT 2>/dev/null \
    || iptables -I INPUT 5 -p tcp --dport "${porta}" -m state --state NEW -j ACCEPT
done
netfilter-persistent save

passo "Configurando o PostgreSQL (somente acesso local)"
PG_VER="$(ls /etc/postgresql | sort -V | tail -1)"
PG_CONF_DIR="/etc/postgresql/${PG_VER}/main/conf.d"
mkdir -p "${PG_CONF_DIR}"
MEM_MB="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)"
cat > "${PG_CONF_DIR}/politicai.conf" <<EOF
# POLITIC AI (gerado por instalar.sh)
listen_addresses = 'localhost'
shared_buffers = $(( MEM_MB / 4 ))MB
effective_cache_size = $(( MEM_MB / 2 ))MB
work_mem = 32MB
maintenance_work_mem = 512MB
max_wal_size = 4GB
EOF
systemctl restart postgresql

DB_SENHA=""
URL_ATUAL="$(valor_atual "${BACKEND_ENV}" DATABASE_URL)"
if [[ "${URL_ATUAL}" =~ ^postgresql://${DB_USUARIO}:([^@]+)@127\.0\.0\.1 ]]; then
  DB_SENHA="${BASH_REMATCH[1]}"
fi
[[ -n "${DB_SENHA}" ]] || DB_SENHA="$(openssl rand -hex 24)"

sudo -u postgres psql -v ON_ERROR_STOP=1 -q < "${REPO_DIR}/deploy/oracle/papeis.sql"
sudo -u postgres psql -v ON_ERROR_STOP=1 -q <<EOF
do \$\$
begin
  if not exists (select 1 from pg_roles where rolname = '${DB_USUARIO}') then
    create role ${DB_USUARIO} login nosuperuser nocreatedb nocreaterole;
  end if;
end;
\$\$;
alter role ${DB_USUARIO} password '${DB_SENHA}';
grant anon, authenticated, service_role to ${DB_USUARIO};
EOF
if ! sudo -u postgres psql -tAc "select 1 from pg_database where datname = '${DB_NOME}'" | grep -q 1; then
  sudo -u postgres createdb -O "${DB_USUARIO}" "${DB_NOME}"
fi
DATABASE_URL="postgresql://${DB_USUARIO}:${DB_SENHA}@127.0.0.1:5432/${DB_NOME}"

passo "Gravando configurações (arquivos protegidos, fora do Git)"
umask 077
cat > "${BACKEND_ENV}" <<EOF
DATABASE_URL=${DATABASE_URL}
SUPABASE_URL=${SUPABASE_URL}
SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
FRONTEND_ORIGINS=https://${DOMINIO_SITE}
AUTH_USERS_SYNC=true
RATE_LIMIT_PER_MINUTE=120
SITE_DOMAIN=${DOMINIO_SITE}
API_DOMAIN=${DOMINIO_API}
HTTPS_EMAIL=${EMAIL_HTTPS}
EOF
cat > "${FRONTEND_ENV}" <<EOF
NEXT_PUBLIC_SUPABASE_URL=${SUPABASE_URL}
NEXT_PUBLIC_SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
NEXT_PUBLIC_API_URL=https://${DOMINIO_API}
EOF
umask 022
chown "${DONO}:${DONO}" "${BACKEND_ENV}" "${FRONTEND_ENV}"
chmod 600 "${BACKEND_ENV}" "${FRONTEND_ENV}"

passo "Instalando a API (Python) e aplicando as migrações do banco"
sudo -u "${DONO}" bash -c "
  set -e
  cd '${REPO_DIR}/backend'
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip -q
  .venv/bin/pip install -q -r requirements.txt
  set -a; . ./.env; set +a
  .venv/bin/python migrar.py --local
"

passo "Compilando o site (Next.js) - pode levar alguns minutos"
sudo -u "${DONO}" bash -c "cd '${REPO_DIR}/frontend' && npm ci --no-audit --no-fund && npm run build"

passo "Criando os serviços"
NPM_BIN="$(command -v npm)"
NODE_DIR="$(dirname "$(command -v node)")"
cat > /etc/systemd/system/politicai-api.service <<EOF
[Unit]
Description=POLITIC AI - API (FastAPI)
After=network-online.target postgresql.service
Wants=network-online.target
Requires=postgresql.service

[Service]
User=${DONO}
WorkingDirectory=${REPO_DIR}/backend
EnvironmentFile=${BACKEND_ENV}
ExecStart=${REPO_DIR}/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2 --proxy-headers
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/politicai-web.service <<EOF
[Unit]
Description=POLITIC AI - site (Next.js)
After=network-online.target politicai-api.service

[Service]
User=${DONO}
WorkingDirectory=${REPO_DIR}/frontend
Environment=NODE_ENV=production
Environment=PATH=${NODE_DIR}:/usr/local/bin:/usr/bin:/bin
ExecStart=${NPM_BIN} run start -- -p 3000 -H 127.0.0.1
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

passo "Agendando backup diário do banco (03:30, guarda 7 dias em ${BACKUP_DIR})"
mkdir -p "${BACKUP_DIR}"
chown postgres:postgres "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"
cat > /etc/systemd/system/politicai-backup.service <<EOF
[Unit]
Description=POLITIC AI - backup do banco

[Service]
Type=oneshot
User=postgres
ExecStart=/bin/bash -c 'pg_dump -Fc ${DB_NOME} -f ${BACKUP_DIR}/politicai_\$\$(date +%%Y%%m%%d).dump && find ${BACKUP_DIR} -name "politicai_*.dump" -mtime +7 -delete'
EOF
cat > /etc/systemd/system/politicai-backup.timer <<EOF
[Unit]
Description=POLITIC AI - backup diário

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

cat > /etc/caddy/Caddyfile <<EOF
{
	email ${EMAIL_HTTPS}
}

${DOMINIO_SITE} {
	encode gzip
	reverse_proxy 127.0.0.1:3000
}

${DOMINIO_API} {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOF

systemctl daemon-reload
systemctl enable --now politicai-api politicai-web politicai-backup.timer
systemctl restart politicai-api politicai-web
systemctl enable caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy

passo "Verificando"
ok=1
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && break; sleep 2; done
curl -fsS http://127.0.0.1:8000/health >/dev/null && echo "API: OK" || { echo "API: FALHOU"; ok=0; }
for _ in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:3000/login 2>/dev/null && break; sleep 2; done
curl -fsS -o /dev/null http://127.0.0.1:3000/login && echo "Site: OK" || { echo "Site: FALHOU"; ok=0; }
IP="$(curl -fsS https://api.ipify.org 2>/dev/null || echo 'IP_DO_SERVIDOR')"

cat <<EOF

IP público deste servidor: ${IP}
Próximos passos (docs/GUIA_ORACLE_WINDOWS.md):
  1. No site onde comprou o domínio, crie dois registros do tipo A:
       ${DOMINIO_SITE}  ->  ${IP}
       ${DOMINIO_API}   ->  ${IP}
  2. Aguarde alguns minutos e abra https://${DOMINIO_API}/health e https://${DOMINIO_SITE}
  3. No Supabase > Authentication > URL Configuration, use https://${DOMINIO_SITE}
  4. Carregue os dados: bash deploy/oracle/carregar_dados.sh
EOF
if [[ ${ok} -eq 0 ]]; then
  echo "Algo falhou. Veja os registros com: sudo journalctl -u politicai-api -u politicai-web -n 100"
  exit 1
fi
