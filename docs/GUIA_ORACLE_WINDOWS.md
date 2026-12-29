# Publicar o POLITIC AI no Oracle Cloud (gratuito) a partir do Windows

Este guia é para quem nunca usou servidor. Tudo é feito pelo navegador e pelo
**PowerShell** do Windows. No fim, o site e a API rodam numa máquina gratuita da
Oracle. Os dados eleitorais ficam no PostgreSQL dessa máquina. O Supabase cuida só
do login (Supabase Auth).

> **Segurança:** nunca cole senhas ou chaves em chats, e-mails ou no GitHub. Elas
> ficam só no servidor (o instalador grava em arquivos protegidos, fora do Git).

## O que você vai precisar

| Item | Custo | Observação |
|---|---|---|
| Conta Oracle Cloud | Grátis (pede cartão para verificação) | Plano *Always Free* |
| Conta Supabase | Grátis | Só para o login |
| Conta GitHub | Grátis | O código já está lá |
| Um domínio (ex.: `politicai.com.br`) | ~R$ 40/ano no registro.br | Necessário para HTTPS |

Tempo estimado: 1 a 2 horas na primeira vez, mais a carga de dados (várias horas,
roda sozinha no servidor).

---

## Parte 1 — Supabase (login)

1. Acesse <https://supabase.com> → **Start your project** → entre com o GitHub.
2. **New project**: nome `politicai`, região **South America (São Paulo)**, crie uma
   senha forte para o banco e guarde num gerenciador de senhas (não será usada no dia a dia).
3. Quando o projeto abrir, vá em **Project Settings → API** (ou **API Keys**) e anote:
   - **Project URL** (ex.: `https://abcdxyz.supabase.co`)
   - **anon / publishable key** (é pública, pode ficar no site)
   - **Não** use a `service_role`/`secret` key: este projeto não precisa dela.
4. Em **Authentication → Sign In / Providers**, deixe **Email** ligado.

Os passos de URL do site no Supabase ficam para a Parte 6, quando o domínio existir.

## Parte 2 — Criar a máquina na Oracle

1. Crie a conta em <https://cloud.oracle.com/free>. Escolha a **Home Region
   Brazil East (São Paulo)**. A região não pode ser trocada depois.
2. No painel, menu ☰ → **Compute → Instances → Create instance**.
3. **Name:** `politicai`.
4. **Image and shape → Edit**:
   - **Image:** *Canonical Ubuntu* **24.04**.
   - **Shape:** *Ampere* → **VM.Standard.A1.Flex**, com **2 OCPUs** e **12 GB** de memória
     (é o limite gratuito atual; acima disso a Oracle cobra).
5. **Networking:** deixe criar uma VCN nova, com **subnet pública** e
   **Assign a public IPv4 address** marcado.
6. **Add SSH keys → Generate a key pair for me** → clique em
   **Save private key** e **Save public key**. Guarde o arquivo `.key` na pasta
   `C:\Users\SEU_USUARIO\.ssh\` com o nome `politicai.key`.
   Sem esse arquivo você não entra no servidor.
7. **Boot volume:** marque *Specify a custom boot volume size* e use **150 GB**
   (o gratuito vai até 200 GB no total).
8. **Create**. Em alguns minutos o estado fica **Running**. Anote o **Public IP address**.

> **"Out of capacity"?** Acontece com frequência no plano gratuito. Tente de novo
> mais tarde (madrugada costuma funcionar) ou troque o *Availability Domain*.
> Não mude para um *shape* pago.

### Abrir as portas 80 e 443 na Oracle

1. Na página da instância, clique na **Subnet** → **Security Lists** →
   **Default Security List**.
2. **Add Ingress Rules**, duas vezes:
   - Source CIDR `0.0.0.0/0`, protocolo TCP, **Destination port 80**.
   - Source CIDR `0.0.0.0/0`, protocolo TCP, **Destination port 443**.

(O firewall interno do Ubuntu é liberado pelo instalador.)

## Parte 3 — Entrar no servidor pelo PowerShell

Abra o **PowerShell** (tecla Windows → digite *PowerShell*). Ajuste a permissão da
chave uma única vez:

```powershell
icacls "$env:USERPROFILE\.ssh\politicai.key" /inheritance:r /grant:r "$($env:USERNAME):R"
```

Conecte (troque pelo IP anotado):

```powershell
ssh -i "$env:USERPROFILE\.ssh\politicai.key" ubuntu@IP_DO_SERVIDOR
```

Na primeira vez, responda `yes`. O prompt passa a ser `ubuntu@politicai:~$`:
tudo o que vem a seguir é digitado **nessa janela**.

## Parte 4 — Baixar o código

O repositório deve ser **privado**. Para baixá-lo no servidor, crie um token de leitura:

1. No GitHub: foto → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**.
2. *Repository access:* **Only select repositories** → `POLITICAI`.
   *Permissions → Contents:* **Read-only**. Validade: 90 dias.
3. Copie o token (começa com `github_pat_`).

No servidor:

```bash
git clone https://github.com/diegoandreguetto-oss/POLITICAI.git
cd POLITICAI
```

Quando pedir **Username**, digite seu usuário do GitHub; em **Password**, cole o
token (nada aparece enquanto cola, é normal).

## Parte 5 — Instalar tudo com um comando

```bash
sudo bash deploy/servidor/instalar.sh
```

O instalador pergunta:

1. Como o site será acessado: digite `3` (**dominio**, seu domínio apontando para o IP do servidor)
2. Domínio do site (ex.: `politicai.com.br`). A API fica no mesmo endereço, em `/api`
3. Seu e-mail (avisos do certificado HTTPS)
4. Project URL do Supabase
5. Chave anon/publishable do Supabase

Sem domínio? Digite `1` (**tailscale**): o instalador cria um endereço `https://...ts.net`
gratuito. Veja a Parte 6 do [guia do notebook](GUIA_NOTEBOOK_WINDOWS.md).

Depois ele, sozinho: atualiza o Ubuntu; instala PostgreSQL, Python, Node.js 22 e
Caddy (HTTPS automático); cria o banco com senha aleatória; aplica as migrações
(inclusive as regras de segurança RLS e a trava de UF); compila o site; cria os
serviços que reiniciam sozinhos; agenda backup diário do banco (03:30, guarda 7 dias).

Leva de 10 a 20 minutos. No fim deve aparecer:

```
API: OK
Site: OK
```

Pode rodar o instalador de novo sem medo: ele reaproveita as respostas e a senha do banco.

## Parte 6 — Domínio, HTTPS e Supabase

1. No site onde o domínio foi comprado (ex.: registro.br → **DNS → Editar zona**),
   crie um registro **A**: `politicai.com.br` → IP do servidor.
2. Aguarde de 5 minutos a algumas horas. Teste no navegador:
   `https://politicai.com.br/api/health` deve mostrar `{"status":"ok"}`.
   O cadeado do HTTPS aparece sozinho (Caddy + Let's Encrypt).
3. No Supabase → **Authentication → URL Configuration**:
   - **Site URL:** `https://politicai.com.br`
   - **Redirect URLs:** `https://politicai.com.br/**`

## Parte 7 — Primeiro acesso e administrador

1. Abra `https://politicai.com.br`, crie sua conta e confirme o e-mail.
2. Ao entrar, você escolhe a UF. **Essa escolha é permanente**; só um administrador
   pode trocar, com justificativa registrada em auditoria.
3. Para virar administrador, no servidor:

   ```bash
   cd ~/POLITICAI
   bash deploy/servidor/tornar_admin.sh seu@email.com
   ```

   Saia e entre de novo no site.

## Parte 8 — Carregar os dados do TSE e do IBGE

Teste primeiro com um ano e uma UF:

```bash
cd ~/POLITICAI
bash deploy/servidor/carregar_dados.sh 2024 PR
tail -f ~/politicai_carga.log
```

`Ctrl+C` só para de acompanhar; a carga continua. Se terminar com `== Fim`,
confira no site. Depois carregue tudo (todas as UFs, 2012 a 2026):

```bash
bash deploy/servidor/carregar_dados.sh
```

Pode fechar o PowerShell: roda no servidor e leva horas. A carga é idempotente:
se cair, rode de novo e ela substitui os dados de cada ano/UF sem duplicar.

O que é carregado (tudo do portal de dados abertos do TSE, 2012 a 2026):

| Grupo | Conteúdo |
|---|---|
| `resultados` | votos por candidato, partido e totais (comparecimento, brancos, nulos) por município e zona, incluindo presidente |
| `candidatos` | cadastro das candidaturas (situação, partido, coligação, gênero, escolaridade, ocupação) e bens declarados. CPF, título e e-mail **não** são gravados |
| `eleitorado` | perfil do eleitorado e comparecimento/abstenção por gênero, faixa etária e escolaridade, por município e zona |
| `pesquisas` | pesquisas eleitorais registradas (empresa, período, entrevistados, valor, metodologia) |
| `contas` | prestação de contas dos candidatos: cada receita (doador, origem, valor) e despesa contratada (fornecedor, tipo, valor). CPF de pessoas físicas **não** é gravado |

Espaço estimado no banco para todas as UFs, 2012 a 2026: cerca de 45 a 60 GB (estimativa feita a
partir do Paraná, que ocupou 1,9 GB, mais votos por seção e fotos). Cabe no disco de 150 GB sugerido na Parte 2. Os downloads
são apagados depois de cada carga.

Para carregar só um grupo (ex.: os candidatos de 2024 no PR):

```bash
cd ~/POLITICAI/backend && set -a && . ./.env && set +a
.venv/bin/python -m ingestion tse --conjunto candidatos --anos 2024 --ufs PR
```

Os votos por seção, os locais de votação com bairro (`--conjunto secoes`) e as fotos dos candidatos
(`--conjunto fotos`) entram na carga completa. São cerca de 52 GB de downloads, apagados à medida que
são importados, e somam uns 15 GB no banco.

> Boletins de urna não são importados: são cerca de 14 GB compactados (uns 100 GB de texto) e
> repetem os votos por seção, que já podem ser carregados com `votacao_secao`.
>
> A importação foi conferida com os arquivos oficiais do Paraná, de 2012 a 2026 (as somas do
> arquivo e do banco batem). A carga nacional completa ainda não foi rodada. Se o log mostrar
> erro, copie as últimas linhas (sem senhas) e envie para correção.

## Atualizar quando houver código novo

```bash
cd ~/POLITICAI
sudo bash deploy/servidor/atualizar.sh
```

Baixa o código, aplica migrações novas, recompila e reinicia. Se o token do GitHub
expirou, gere outro (Parte 4) e use quando o `git` pedir senha.

## Backups

- **Automático, no próprio servidor:** `/var/backups/politicai`, um arquivo por dia, 7 dias.
- **Recomendado, fora do disco:** Oracle → **Block Storage → Boot Volumes** → seu volume →
  **Backup policies** → *Bronze* (gratuito dentro do limite de 5 backups).
- **Cópia no seu PC** (no PowerShell, não no servidor):

  ```powershell
  scp -i "$env:USERPROFILE\.ssh\politicai.key" "ubuntu@IP_DO_SERVIDOR:/var/backups/politicai/*" .
  ```

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| `ssh: Connection timed out` | Confira o IP e se a instância está *Running*. |
| `Permission denied (publickey)` | Use o arquivo `.key` certo e rode o `icacls` da Parte 3. |
| `API: FALHOU` ou `Site: FALHOU` | `sudo journalctl -u politicai-api -u politicai-web -n 100` |
| Site sem cadeado / erro de certificado | DNS ainda não propagou, ou portas 80/443 fechadas na Security List. `sudo journalctl -u caddy -n 50` |
| Login não volta para o site | Revise as URLs da Parte 6, item 3. |
| Instância parada sozinha | A Oracle pode recuperar máquinas gratuitas **ociosas**. Converter a conta para *Pay As You Go* evita isso e continua sem custo se você ficar dentro dos limites *Always Free* (confira em **Billing**). |

Comandos úteis no servidor:

```bash
sudo systemctl status politicai-api politicai-web caddy postgresql
sudo systemctl restart politicai-api politicai-web
df -h /          # espaço em disco
```

## Custos

- Oracle *Always Free*: 2 OCPUs Ampere, 12 GB de RAM, até 200 GB de disco, 10 TB de
  tráfego/mês. **R$ 0** dentro desses limites.
- Supabase gratuito: suficiente, pois só guarda os logins.
- Domínio: ~R$ 40/ano.

Os limites gratuitos mudam (a Oracle reduziu o Ampere pela metade em 2026). Confira
em <https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm> antes de criar.
