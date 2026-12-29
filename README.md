# POLITIC AI — Inteligência Eleitoral

Plataforma web para consulta e análise de eleições brasileiras com dados oficiais do TSE,
cruzados com os municípios do IBGE. Cada usuário escolhe sua UF **uma única vez** e só
consulta dados dessa UF (garantido na API **e** no PostgreSQL com RLS).

- **Frontend**: Next.js 16 / React 19 / TypeScript (`frontend/`)
- **API**: FastAPI / Python 3.13 (`backend/app/`)
- **Banco e login**: Supabase (PostgreSQL + Supabase Auth), migrações em `supabase/migrations/`
- **Ingestão TSE/IBGE**: `python -m ingestion` (`backend/ingestion/`)
- **Publicação**: numa máquina com Ubuntu (notebook antigo em casa ou Oracle Cloud *Always Free*) — dados no PostgreSQL da própria máquina, Supabase só para login, site em `/` e API em `/api` no mesmo endereço. Instalação com um comando (`sudo bash deploy/servidor/instalar.sh`), com acesso por Tailscale, Cloudflare Tunnel, domínio próprio ou só rede local. Passo a passo: [notebook](docs/GUIA_NOTEBOOK_WINDOWS.md) ou [Oracle](docs/GUIA_ORACLE_WINDOWS.md)
- **Alternativa**: Render + banco Supabase (`render.yaml`) — [docs/GUIA_PUBLICACAO_WINDOWS.md](docs/GUIA_PUBLICACAO_WINDOWS.md). Atenção: os dados nacionais não cabem no Supabase gratuito (500 MB)

## Estado atual (sem exageros)

| Item | Implementado | Testado localmente | Testado em Supabase real | Publicado |
|---|---|---|---|---|
| UF permanente (escolha única, trava no banco, troca só por admin com auditoria imutável) | sim | sim (Postgres 16 + simulação do ambiente Supabase) | não | não |
| RLS por UF em todas as tabelas eleitorais, partições bloqueadas | sim | sim | não | não |
| Login Supabase Auth (e-mail/senha, confirmação, recuperação) | sim | build ok; fluxo real não testado | não | não |
| Pesquisa de candidatos (nome sem acento, número, partido, cargo, município) com paginação | sim | sim | não | não |
| Ranking, votos por partido (nominal + legenda), totais (brancos/nulos/comparecimento) | sim | sim | não | não |
| Painel do candidato (turnos, municípios, zonas, melhor/pior município) | sim | sim (API) | não | não |
| Relatórios CSV/XLSX/PDF com UF, filtros, fonte e data | sim | sim | não | não |
| Administração (usuários, bloqueio, troca de UF, auditoria, cargas) | sim | sim (API) | não | não |
| Ingestão TSE munzona (candidato, partido, detalhe), presidente (arquivo `_BR`), seção; IBGE | sim | **sim, com os arquivos oficiais** do TSE/IBGE (29/12/2026): todos os anos 2012–2026 para o PR, somas do arquivo = somas do banco, conferido com resultados públicos (ex.: Curitiba 2024, presidente 2022 no PR); carga nacional completa ainda não rodada | não | não |
| Detalhamento candidato > município > bairro > local > seção, ficha e foto do candidato | sim | **sim, com arquivos oficiais** (29/12/2026): votos por seção do PR 2012–2026 e de presidente em todo o país, locais de votação de todo o país 2012–2026, fotos de amostra (PR, AC, RR, BR); carga nacional completa ainda não rodada. O bairro é o do endereço do local de votação no cadastro do TSE | não | não |
| Candidaturas e bens declarados (sem CPF/título/e-mail), perfil do eleitorado, comparecimento por perfil, pesquisas eleitorais registradas | sim | **sim, com os arquivos oficiais** do PR, 2012–2026 (eleitorado/comparecimento: 2012, 2018, 2022, 2024), somas reconciliadas | não | não |
| Prestação de contas de candidatos: receitas e despesas contratadas linha a linha (sem CPF de pessoa física), layouts 2012–2016 e 2018+ | sim | **sim, com os arquivos oficiais** do PR: 2012, 2014, 2016, 2020, 2022, 2024, 2026 (2018 usa o mesmo layout de 2020+, não testado à parte) | não | não |
| Modo banco local (Oracle): espelho de `auth.users`, migrações versionadas (`backend/migrar.py --local`), dono sem superusuário | sim | sim (testes automatizados) | — | não |
| Instalador (`deploy/servidor/instalar.sh`): Postgres, API, site, Caddy, serviços, backup diário; notebook (tampa fechada, swap), Tailscale/Cloudflare/domínio/local | sim | sim, em Ubuntu 24.04 simulado no modo local: migrações, build, site e `/api` respondendo pelo Caddy; configs de túnel e domínio validadas. Notebook real, Tailscale, Cloudflare, HTTPS e systemd **não** testados | — | não |
| CI (GitHub Actions) | sim | — | — | — |

**Ainda não feito:** telas de eleitorado e pesquisas eleitorais (os dados já ficam no banco com RLS por UF), boletins de urna (repetem os votos por seção), mapas, comparação histórica,
painel partidário dedicado, testes de interface automatizados, monitoramento/alertas.
A modelagem de presidente considera apenas votos apurados na UF do usuário (votos no exterior, UF `ZZ`,
só para administradores).

## Testes

```bash
cd backend
pip install -r requirements-dev.txt
# precisa de um PostgreSQL local; padrão: postgresql://politicai:politicai@localhost:5432/postgres
TEST_DATABASE_URL=postgresql://USUARIO:SENHA@localhost:5432/postgres python -m pytest
```

Os testes criam um banco descartável, aplicam `supabase/tests/supabase_shim.sql` (papéis e
`auth.uid()` como no Supabase) e **todas** as migrações, e verificam: isolamento por UF por
acesso direto ao banco (como via PostgREST) e pela API, tentativas de alterar a UF por UPDATE,
RPC, `service_role` e superusuário, auditoria imutável, concorrência na escolha da UF,
relatórios e ingestão (reconciliação, quarentena, idempotência, ZIP malicioso, URLs não oficiais).

## Como a autorização funciona

1. O navegador faz login no Supabase Auth e envia o token à API.
2. A API confirma o token no Supabase (`/auth/v1/user`).
3. Cada consulta roda em transação com `set local role authenticated` e as claims do usuário,
   então o **RLS do PostgreSQL** vale para tudo (listas, agregações, relatórios).
4. A UF nunca vem do cliente: é lida do perfil (`private.current_uf()`).
5. A UF só muda por `public.admin_change_uf` (admin + justificativa). Um trigger recusa qualquer
   outra alteração, inclusive de `service_role` e superusuário, se não houver registro de auditoria
   na mesma transação.
