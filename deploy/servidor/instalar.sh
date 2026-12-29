#!/usr/bin/env bash
# POLITIC AI - instalação completa em uma máquina com Ubuntu 22.04/24.04 (notebook antigo,
# PC, ou servidor na nuvem como a Oracle). Processadores Intel/AMD (x86_64) ou ARM (aarch64).
#
# Arquitetura: login no Supabase Auth (gratuito); banco PostgreSQL, API e site nesta máquina.
# O site e a API ficam no mesmo endereço: o site em "/", a API em "/api".
#
# Uso (na máquina, dentro da pasta do projeto clonada do GitHub):
#   sudo bash deploy/servidor/instalar.sh
#
# Formas de acesso (pergunta na primeira vez):
#   tailscale  - endereço https gratuito (xxx.ts.net), sem domínio e sem abrir portas do roteador
#   cloudflare - seu domínio pelo Cloudflare Tunnel, sem abrir portas do roteador
#   dominio    - seu domínio apontando para o IP desta máquina (nuvem, ou portas 80/443 liberadas)
#   local      - só na rede de casa (http://IP-da-máquina)
# Pode ser executado de novo com segurança: reaproveita configurações e senha já gravadas.
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Rode com sudo: sudo bash deploy/servidor/instalar.sh" >&2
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
grep -qi ubuntu /etc/os-release || erro "Este script foi feito para Ubuntu (22.04 ou 24.04)."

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

passo "Configuração (as respostas ficam só nesta máquina)"
cat <<'TXT'
Como o site será acessado?
  1) tailscale  - endereço https gratuito, sem comprar domínio, sem mexer no roteador (recomendado)
  2) cloudflare - seu próprio domínio, pelo Cloudflare Tunnel, sem mexer no roteador
  3) dominio    - seu domínio apontando para o IP desta máquina (servidor na nuvem)
  4) local      - só dentro da rede de casa
TXT
perguntar ACESSO "Digite 1, 2, 3 ou 4" "${BACKEND_ENV}" ACESSO
case "${ACESSO}" in
  1) ACESSO=tailscale ;; 2) ACESSO=cloudflare ;; 3) ACESSO=dominio ;; 4) ACESSO=local ;;
esac
[[ "${ACESSO}" =~ ^(tailscale|cloudflare|dominio|local)$ ]] || erro "Opção inválida: ${ACESSO}"

DOMINIO_SITE=""
EMAIL_HTTPS=""
if [[ "${ACESSO}" == "dominio" || "${ACESSO}" == "cloudflare" ]]; then
  perguntar DOMINIO_SITE "Endereço do site (ex.: politicai.com.br, sem https://)" "${BACKEND_ENV}" SITE_DOMAIN
  [[ "${DOMINIO_SITE}" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || erro "Domínio inválido: ${DOMINIO_SITE} (sem https:// e sem barra)."
fi
if [[ "${ACESSO}" == "dominio" ]]; then
  perguntar EMAIL_HTTPS "Seu e-mail (avisos do certificado HTTPS)" "${BACKEND_ENV}" HTTPS_EMAIL
  [[ "${EMAIL_HTTPS}" == *@* ]] || erro "E-mail inválido."
fi
perguntar SUPABASE_URL "Supabase Project URL (https://xxxx.supabase.co)" "${BACKEND_ENV}" SUPABASE_URL
perguntar SUPABASE_ANON_KEY "Supabase chave anon/publishable (pública)" "${BACKEND_ENV}" SUPABASE_ANON_KEY
[[ "${SUPABASE_URL}" =~ ^https://[A-Za-z0-9.-]+$ ]] || erro "SUPABASE_URL deve ser como https://xxxx.supabase.co"

ARQ="$(uname -m)"
[[ "${ARQ}" == "x86_64" || "${ARQ}" == "aarch64" ]] \
  || erro "Processador ${ARQ} não suportado: precisa ser de 64 bits (x86_64 ou aarch64)."
MEM_MB="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)"
LIVRE_GB="$(df -BG --output=avail "${REPO_DIR}" | tail -1 | tr -dc 0-9)"
echo "Máquina: ${ARQ}, ${MEM_MB} MB de memória, ${LIVRE_GB} GB livres no disco."
(( MEM_MB >= 1800 )) || erro "Pouca memória (${MEM_MB} MB). O mínimo é 2 GB; o recomendado, 4 GB ou mais."
if (( LIVRE_GB < 100 )); then
  echo "ATENÇÃO: só ${LIVRE_GB} GB livres. Todos os dados do TSE (Brasil, 2012-2026, com votos por seção)"
  echo "         devem ocupar 45 a 60 GB no banco, mais uns 15 GB temporários durante a carga."
  echo "         Dá para instalar e carregar só algumas UFs, mas a carga completa pode não caber."
fi

passo "Atualizando o sistema e instalando pacotes"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y git curl ca-certificates gnupg openssl debian-keyring debian-archive-keyring \
  apt-transport-https python3 python3-venv python3-dev build-essential postgresql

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

if [[ "${ACESSO}" == "dominio" || "${ACESSO}" == "local" ]]; then
  passo "Liberando o acesso web no firewall"
  PORTAS="80 443"
  [[ "${ACESSO}" == "local" ]] && PORTAS="80"
  if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
    for porta in ${PORTAS}; do ufw allow "${porta}/tcp"; done
  elif iptables -S INPUT 2>/dev/null | grep -q -- "-j REJECT"; then
    # Imagens da Oracle Cloud trazem regras iptables que bloqueiam tudo além do SSH.
    apt-get install -y iptables-persistent
    for porta in ${PORTAS}; do
      iptables -C INPUT -p tcp --dport "${porta}" -m state --state NEW -j ACCEPT 2>/dev/null \
        || iptables -I INPUT 1 -p tcp --dport "${porta}" -m state --state NEW -j ACCEPT
    done
    netfilter-persistent save
  else
    echo "Nenhum firewall bloqueando: nada a fazer."
  fi
fi

if ls /sys/class/power_supply/BAT* >/dev/null 2>&1 || [[ -d /proc/acpi/button/lid ]]; then
  passo "Notebook: continuar ligado com a tampa fechada e nunca suspender"
  mkdir -p /etc/systemd/logind.conf.d
  printf '%s\n' '[Login]' 'HandleLidSwitch=ignore' 'HandleLidSwitchExternalPower=ignore' \
    'HandleLidSwitchDocked=ignore' 'IdleAction=ignore' > /etc/systemd/logind.conf.d/politicai-servidor.conf
  systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null
  systemctl restart systemd-logind || true
fi

if (( MEM_MB < 6000 )) && ! swapon --show | grep -q .; then
  passo "Criando 4 GB de memória virtual (swap), útil em máquinas com pouca memória"
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

passo "Configurando o PostgreSQL (somente acesso local)"
PG_VER="$(ls /etc/postgresql | sort -V | tail -1)"
PG_CONF_DIR="/etc/postgresql/${PG_VER}/main/conf.d"
mkdir -p "${PG_CONF_DIR}"
cat > "${PG_CONF_DIR}/politicai.conf" <<EOF
# POLITIC AI (gerado por instalar.sh)
listen_addresses = 'localhost'
shared_buffers = $(( MEM_MB / 4 ))MB
effective_cache_size = $(( MEM_MB / 2 ))MB
work_mem = $(( MEM_MB >= 8000 ? 32 : 16 ))MB
maintenance_work_mem = $(( MEM_MB >= 8000 ? 512 : 128 ))MB
max_wal_size = 4GB
EOF
systemctl restart postgresql

DB_SENHA=""
URL_ATUAL="$(valor_atual "${BACKEND_ENV}" DATABASE_URL)"
if [[ "${URL_ATUAL}" =~ ^postgresql://${DB_USUARIO}:([^@]+)@127\.0\.0\.1 ]]; then
  DB_SENHA="${BASH_REMATCH[1]}"
fi
[[ -n "${DB_SENHA}" ]] || DB_SENHA="$(openssl rand -hex 24)"

sudo -u postgres psql -v ON_ERROR_STOP=1 -q < "${REPO_DIR}/deploy/servidor/papeis.sql"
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

case "${ACESSO}" in
  dominio|cloudflare) SITE_URL="https://${DOMINIO_SITE}" ;;
  *) SITE_URL="$(valor_atual "${BACKEND_ENV}" SITE_URL)"; SITE_URL="${SITE_URL:-http://localhost}" ;;
esac

passo "Gravando configurações (arquivos protegidos, fora do Git)"
umask 077
cat > "${BACKEND_ENV}" <<EOF
DATABASE_URL=${DATABASE_URL}
SUPABASE_URL=${SUPABASE_URL}
SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
FRONTEND_ORIGINS=${SITE_URL}
AUTH_USERS_SYNC=true
RATE_LIMIT_PER_MINUTE=120
ACESSO=${ACESSO}
SITE_URL=${SITE_URL}
SITE_DOMAIN=${DOMINIO_SITE}
HTTPS_EMAIL=${EMAIL_HTTPS}
EOF
cat > "${FRONTEND_ENV}" <<EOF
NEXT_PUBLIC_SUPABASE_URL=${SUPABASE_URL}
NEXT_PUBLIC_SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
NEXT_PUBLIC_API_URL=/api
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

ROTAS="$(printf '\t%s\n' 'encode gzip' 'handle_path /api/* {' '	reverse_proxy 127.0.0.1:8000' '}' \
  'handle {' '	reverse_proxy 127.0.0.1:3000' '}')"
case "${ACESSO}" in
  dominio)
    printf '{\n\temail %s\n}\n\n%s {\n%s\n}\n' "${EMAIL_HTTPS}" "${DOMINIO_SITE}" "${ROTAS}" > /etc/caddy/Caddyfile ;;
  local)
    printf ':80 {\n%s\n}\n' "${ROTAS}" > /etc/caddy/Caddyfile ;;
  *)  # túnel: só esta máquina acessa a porta 8080; o túnel leva o tráfego de fora até ela
    printf '{\n\tauto_https off\n}\n\nhttp://:8080 {\n\tbind 127.0.0.1\n%s\n}\n' "${ROTAS}" > /etc/caddy/Caddyfile ;;
esac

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

case "${ACESSO}" in
  tailscale)
    passo "Tailscale: endereço público gratuito (https://...ts.net)"
    command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh
    if ! tailscale status >/dev/null 2>&1; then
      echo "Abra no navegador o link que aparecer abaixo e entre com sua conta (Google, Microsoft ou GitHub)."
      tailscale up
    fi
    echo "Se aparecer um link pedindo para habilitar o Funnel, abra-o, confirme e aguarde."
    tailscale funnel --bg 8080
    HOST="$(tailscale status --json | python3 -c 'import sys, json; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
    SITE_URL="https://${HOST}" ;;
  cloudflare)
    passo "Cloudflare Tunnel"
    if ! command -v cloudflared >/dev/null; then
      mkdir -p /usr/share/keyrings
      curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
      echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
        > /etc/apt/sources.list.d/cloudflared.list
      apt-get update -y && apt-get install -y cloudflared
    fi
    if ! systemctl is-active --quiet cloudflared; then
      echo "Cole o token do túnel (Cloudflare > Zero Trust > Networks > Tunnels). Ele não aparece na tela."
      read -r -s -p "Token: " TOKEN_TUNEL
      echo
      [[ -n "${TOKEN_TUNEL}" ]] || erro "Token vazio."
      cloudflared service install "${TOKEN_TUNEL}"
      unset TOKEN_TUNEL
    fi ;;
  local)
    SITE_URL="http://$(hostname -I | awk '{print $1}')" ;;
esac

if [[ "$(valor_atual "${BACKEND_ENV}" SITE_URL)" != "${SITE_URL}" ]]; then
  sed -i "s#^SITE_URL=.*#SITE_URL=${SITE_URL}#; s#^FRONTEND_ORIGINS=.*#FRONTEND_ORIGINS=${SITE_URL}#" "${BACKEND_ENV}"
  systemctl restart politicai-api
fi

echo
echo "Endereço do site: ${SITE_URL}"
echo "Próximos passos (docs/GUIA_NOTEBOOK_WINDOWS.md ou docs/GUIA_ORACLE_WINDOWS.md):"
case "${ACESSO}" in
  dominio)
    IP="$(curl -fsS https://api.ipify.org 2>/dev/null || echo 'IP_DO_SERVIDOR')"
    echo "  - No site onde comprou o domínio, crie um registro A: ${DOMINIO_SITE} -> ${IP}" ;;
  cloudflare)
    echo "  - No túnel do Cloudflare, o Public Hostname ${DOMINIO_SITE} deve apontar para HTTP localhost:8080" ;;
  local)
    echo "  - Só funciona em aparelhos ligados na mesma rede (Wi-Fi ou cabo) desta máquina." ;;
esac
echo "  - No Supabase > Authentication > URL Configuration: Site URL = ${SITE_URL}"
echo "    e Redirect URLs = ${SITE_URL}/**"
echo "  - Teste: ${SITE_URL}/api/health deve mostrar {\"status\":\"ok\"}"
echo "  - Carregue os dados: bash deploy/servidor/carregar_dados.sh"
if [[ ${ok} -eq 0 ]]; then
  echo "Algo falhou. Veja os registros com: sudo journalctl -u politicai-api -u politicai-web -n 100"
  exit 1
fi
