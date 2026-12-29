# Guia de publicação do POLITIC AI no Windows (para quem está começando)

Este guia leva você do zero até o site no ar: instalar os programas, criar as contas
(GitHub, Supabase e Render), preparar o banco, carregar os dados oficiais do TSE e publicar.
Faça uma parte de cada vez e confira o resultado indicado antes de seguir.

> **Nunca** cole senhas ou chaves secretas em chats, e-mails ou no GitHub. Elas só vão
> em três lugares: no seu gerenciador de senhas, no arquivo `.env` do seu computador e nas
> telas de configuração do Supabase/Render.

---

## 0. Antes de começar: custos (verificado em dezembro de 2026)

| Serviço | Plano gratuito | O que muda para o POLITIC AI |
|---|---|---|
| Supabase | Banco de **500 MB** por projeto; projeto pausa após 1 semana sem uso | A base nacional (27 UFs, eleições de 2012 a 2024) **não cabe em 500 MB**. Estimativa: alguns GB, a confirmar após a primeira carga. O plano **Pro** custa a partir de **US$ 25/mês** com 8 GB de disco (US$ 0,125 por GB extra). |
| Render | Serviços web gratuitos **dormem após 15 min** sem acesso (o primeiro acesso depois leva cerca de 1 minuto); 750 horas grátis por mês | Bom para testes. Para uso real, o plano pago evita a espera. |
| GitHub | Repositórios privados gratuitos | Sem custo. |

Fontes: [supabase.com/pricing](https://supabase.com/pricing) e [render.com/docs/free](https://render.com/docs/free).
Confira os preços no dia em que for contratar.

Sugestão: faça tudo primeiro no plano gratuito carregando **um ano e poucas UFs** para validar;
depois passe o Supabase para o Pro e carregue a base nacional.

---

## 1. Instalar os programas no Windows

1. **Git**: baixe em <https://git-scm.com/download/win> e instale com as opções padrão.
2. **Python 3.13**: baixe em <https://www.python.org/downloads/windows/>. Na primeira tela do
   instalador, **marque "Add python.exe to PATH"**.
3. **Node.js 22 LTS**: baixe em <https://nodejs.org/> (versão LTS) e instale com as opções padrão.
4. (Opcional) **VS Code**: <https://code.visualstudio.com/>.

Abra o **PowerShell** (menu Iniciar → digite "PowerShell") e confira:

```powershell
git --version
py --version
node --version
npm --version
```

Cada comando deve mostrar um número de versão. Se algum disser "não reconhecido", feche e
abra o PowerShell de novo; se continuar, reinstale o programa.

---

## 2. GitHub (código)

1. Crie a conta em <https://github.com/signup> e confirme o e-mail (se ainda não tiver).
2. O repositório do projeto é `POLITICAI`. **Deixe-o privado**: no repositório, clique em
   **Settings** → role até **Danger Zone** → **Change repository visibility** → **Private**.
3. Baixe o código para o seu computador:

```powershell
cd $HOME\Documents
git clone https://github.com/SEU-USUARIO/POLITICAI.git
cd POLITICAI
```

(O navegador pode abrir pedindo para autorizar o Git no GitHub: autorize.)

---

## 3. Supabase (banco de dados e login)

### 3.1 Criar o projeto
1. Entre em <https://supabase.com/dashboard> e clique em **Continue with GitHub**.
2. Clique em **New project**. Nome: `politicai`. Em **Database Password** clique em
   **Generate a password** e **guarde essa senha no seu gerenciador de senhas**.
   Região: **South America (São Paulo)**. Clique em **Create new project** e aguarde.

### 3.2 Criar as tabelas e a segurança (migrações)
1. No menu da esquerda, abra **SQL Editor** → **New query**.
2. No seu computador, abra a pasta `supabase\migrations` do projeto. Para **cada arquivo, nesta ordem**:
   1. `20261207000100_foundation.sql`
   2. `20261207000200_uf_permanente.sql`
   3. `20261207000300_dados_eleitorais.sql`
   4. `20261207000400_consultas.sql`

   abra o arquivo no Bloco de Notas, copie **todo** o conteúdo, cole no SQL Editor e clique
   em **Run**. Deve aparecer "Success. No rows returned". Use uma **New query** para cada arquivo.
   **Não** rode o arquivo `supabase\tests\supabase_shim.sql` (ele é só para testes locais).
3. Confira em **Table Editor**: devem existir tabelas como `profiles`, `ufs`, `candidatos`,
   `votos_candidato_munzona`, todas com o selo **RLS enabled**.

### 3.3 Configurar o login por e-mail
1. **Authentication** → **Sign In / Providers** → confirme que **Email** está habilitado e que
   **Confirm email** está ligado.
2. O envio de e-mails embutido do Supabase tem limite baixo de mensagens por hora: serve para
   testes. Para muitos usuários, configure um SMTP próprio em **Authentication → Emails → SMTP Settings**.

### 3.4 Anotar os dados de conexão (sem colar em lugar público)
- **Project Settings → API Keys**: copie a **Project URL** e a chave **anon / publishable**
  (esta é pública). **Não use** a chave `service_role`/secret no site.
- Botão **Connect** (topo da página) → aba **Connection string** → **Session pooler** → copie a
  URI e troque `[YOUR-PASSWORD]` pela senha do banco. Essa é a sua `DATABASE_URL` (**secreta**).

---

## 4. Rodar no seu computador (teste antes de publicar)

### 4.1 API (backend)
```powershell
cd $HOME\Documents\POLITICAI\backend
Copy-Item .env.example .env
notepad .env
```
No Bloco de Notas, preencha `DATABASE_URL`, `SUPABASE_URL` e `SUPABASE_ANON_KEY`, salve e feche. Depois:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Get-Content .env | ForEach-Object { if ($_ -match '^([A-Z_]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] } }
uvicorn app.main:app --port 8000
```
Se o PowerShell recusar o `Activate.ps1`, rode uma vez:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` e confirme com `S`.

Abra <http://localhost:8000/health>: deve mostrar `{"status":"ok"}`. Deixe essa janela aberta.

### 4.2 Site (frontend), em OUTRA janela do PowerShell
```powershell
cd $HOME\Documents\POLITICAI\frontend
Copy-Item .env.local.example .env.local
notepad .env.local
```
Preencha `NEXT_PUBLIC_SUPABASE_URL` e `NEXT_PUBLIC_SUPABASE_ANON_KEY` (os mesmos do passo 3.4),
deixe `NEXT_PUBLIC_API_URL=http://localhost:8000`, salve. Depois:
```powershell
npm install
npm run build
npm run start
```
Abra <http://localhost:3000>, crie sua conta, confirme pelo e-mail, entre e escolha a UF.

### 4.3 Tornar sua conta administradora
No Supabase, **SQL Editor** → New query, troque o e-mail e rode:
```sql
insert into public.admins (user_id, note)
select id, 'administrador inicial' from auth.users where email = 'seu-email@exemplo.com';
```
Saia e entre de novo no site: aparece o menu **Administração**.

### 4.4 (Opcional) Testes automáticos
Os testes de segurança precisam de um PostgreSQL local descartável; o GitHub já roda todos
eles automaticamente a cada envio (aba **Actions** do repositório).

---

## 5. Carregar os dados oficiais (IBGE e TSE)

A carga roda **no seu computador** e grava direto no Supabase. Use a janela do backend
(com o `.venv` ativado e as variáveis do `.env` carregadas, como no passo 4.1).

```powershell
# 1) Ver os endereços oficiais que serão usados (não grava nada)
python -m ingestion catalogo --ano 2024

# 2) Municípios do IBGE (primeiro simula, depois grava)
python -m ingestion ibge --dry-run
python -m ingestion ibge

# 3) Teste pequeno: 2024, só Paraná
python -m ingestion tse --conjunto todos --anos 2024 --ufs PR

# 4) Base nacional, eleições de 2012 a 2024 (exige plano Pro do Supabase; leva horas)
python -m ingestion tse --conjunto todos --anos 2012-2024

# 5) Depois de carregar o TSE, refazer o vínculo TSE x IBGE
python -m ingestion ibge
```

- Cada UF de cada arquivo vira uma linha em **Administração → Cargas de dados**, com linhas
  lidas, carregadas, em quarentena (linhas inválidas, com o motivo) e a **reconciliação**
  (soma de votos no arquivo = soma gravada no banco).
- Rodar o mesmo comando de novo **substitui** os dados daquele ano/UF (não duplica).
- Votação por **seção** com bairros e **fotos** entram em `todos`. Para carregar só essas partes:
  `python -m ingestion tse --conjunto secoes --anos 2022 --ufs PR` (ou `--conjunto fotos`).
- Os downloads usam a pasta temporária do Windows e são apagados ao final
  (use `--pasta C:\dados_tse --manter-arquivos` para guardar).

---

## 6. Render (publicar na internet)

1. Entre em <https://dashboard.render.com/register> com **GitHub** e autorize o acesso ao
   repositório `POLITICAI`.
2. Clique em **New** → **Blueprint** → escolha o repositório `POLITICAI` → **Connect**.
   O Render lê o arquivo `render.yaml` e propõe dois serviços: `politicai-api` e `politicai-web`.
3. Preencha os valores pedidos:
   - `politicai-api`: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`,
     `FRONTEND_ORIGINS` (por enquanto `http://localhost:3000`).
   - `politicai-web`: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`,
     `NEXT_PUBLIC_API_URL` (por enquanto deixe `http://localhost:8000`).
4. Clique em **Apply** e aguarde os dois serviços ficarem **Live**. Anote os endereços,
   por exemplo `https://politicai-api.onrender.com` e `https://politicai-web.onrender.com`
   (os seus podem ter um sufixo diferente).
5. Acerte os endereços definitivos:
   - `politicai-api` → **Environment** → `FRONTEND_ORIGINS` = endereço do site → **Save** (reinicia sozinho).
   - `politicai-web` → **Environment** → `NEXT_PUBLIC_API_URL` = endereço da API → **Save, rebuild and deploy**.
6. No Supabase → **Authentication → URL Configuration**:
   - **Site URL**: endereço do site no Render.
   - **Redirect URLs**: adicione `https://SEU-SITE.onrender.com/painel` e
     `https://SEU-SITE.onrender.com/nova-senha`.

---

## 7. Teste final obrigatório (antes de liberar para outras pessoas)

Faça no celular e no computador, usando o endereço `https://` do Render:

- [ ] `https://SUA-API.onrender.com/health` mostra `{"status":"ok"}`.
- [ ] Criar uma conta nova, confirmar o e-mail, entrar.
- [ ] A tela pede a UF, mostra o aviso de definitiva e exige a confirmação.
- [ ] Depois de escolher, a pesquisa mostra somente dados dessa UF.
- [ ] Criar uma segunda conta com **outra** UF e conferir que ela não vê os dados da primeira.
- [ ] Na barra de endereço da página de candidato, trocar `uf=` por outra UF: deve aparecer erro de acesso.
- [ ] Baixar CSV, XLSX e PDF do ranking: o arquivo traz UF, filtros, fonte e data.
- [ ] Com a conta de administrador: ver usuários, fazer uma troca de UF com justificativa e
      conferir o registro na auditoria.

Só considere o site "publicado" depois de todos os itens marcados.

---

## 8. Segurança e cuidados contínuos

- `DATABASE_URL`, senha do banco e chave `service_role` são **secretas**. Se vazarem, troque a
  senha em Supabase → **Project Settings → Database → Reset database password** e atualize o Render.
- Os arquivos `.env` e `.env.local` já estão no `.gitignore`: confira com `git status` que
  eles **nunca** aparecem antes de um `git push`.
- **Backup**: o plano Pro do Supabase faz backups diários. No gratuito, faça cópias manuais
  (Supabase → **Database → Backups**, ou `pg_dump` com a `DATABASE_URL`).
- Atualize os dados após cada eleição rodando o passo 5 para o novo ano.

## 9. Problemas comuns

| Sintoma | Causa provável e solução |
|---|---|
| Site mostra "Faça login" em loop | `NEXT_PUBLIC_SUPABASE_URL`/`ANON_KEY` errados, ou Site URL/Redirect URLs não configurados (passo 6.6). |
| Erro de CORS no navegador | `FRONTEND_ORIGINS` da API não tem exatamente o endereço do site (sem `/` no final). |
| API não conecta no banco | Use a string do **Session pooler** (o Render não alcança a conexão direta IPv6). Confira a senha. |
| Primeiro acesso demora ~1 min | Plano gratuito do Render "acordando". Normal. |
| Carga com status "falhou" | Veja a coluna **Erro** em Administração → Cargas. Linhas inválidas ficam em quarentena com o motivo. |
| "database size exceeded" no Supabase | Plano gratuito cheio (500 MB). Passe para o Pro antes da carga nacional. |
