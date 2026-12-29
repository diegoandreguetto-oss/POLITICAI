# Guia: POLITIC AI num notebook antigo (começando do Windows)

Este guia transforma um notebook velho num servidor que fica ligado o tempo todo com o
POLITIC AI. Não precisa saber programar: é copiar e colar comandos. Leva uma tarde.

> ## ⚠️ Antes de tudo: o notebook será APAGADO
>
> Instalar o Ubuntu apaga **tudo** o que está no disco do notebook: Windows, fotos, documentos,
> programas. Não dá para desfazer.
>
> Copie para um HD externo, pendrive ou nuvem (Google Drive, OneDrive) tudo o que quiser guardar
> **antes** de começar. Na dúvida, não continue.

## O que você vai precisar

| Item | Detalhe |
|---|---|
| Notebook | Processador de 64 bits (quase todos de 2010 para cá). Mínimo 2 GB de memória; **4 GB ou mais** recomendado |
| Disco | Mínimo 60 GB livres; **120 GB ou mais** para carregar o Brasil inteiro (os dados ocupam cerca de 45 a 60 GB, com votos por seção e fotos, e a carga usa até uns 15 GB temporários). SSD deixa tudo bem mais rápido |
| Pendrive | 8 GB ou mais (também será apagado) |
| Outro computador com Windows | Para preparar o pendrive e depois comandar o servidor |
| Internet | De preferência **cabo de rede** ligado ao roteador; Wi-Fi também funciona |
| Contas gratuitas | GitHub (já tem o código), Supabase (login dos usuários) e Tailscale (endereço na internet) |

Custo: zero, fora a energia (um notebook gasta pouco, uns 15 a 30 W).

## Parte 1 — Supabase (login dos usuários)

1. Acesse <https://supabase.com> → **Start your project** → entre com o GitHub.
2. **New project**: nome `politicai`, crie uma senha forte (guarde num gerenciador de senhas;
   ela não será usada neste guia), região **South America (São Paulo)**.
3. Em **Project Settings → API** (ou **Data API**), anote:
   - **Project URL** (ex.: `https://abcd1234.supabase.co`)
   - Chave **anon** / **publishable** (pública; pode aparecer na tela)
4. **Não** copie a chave `service_role`/`secret`: ela não é necessária e nunca deve ser
   colada em chat, e-mail ou no código.

## Parte 2 — Criar o pendrive do Ubuntu (no Windows)

1. Baixe o **Ubuntu Server 24.04 LTS** em <https://ubuntu.com/download/server>
   (botão *Download Ubuntu Server*; arquivo `.iso` de uns 3 GB).
   Se o notebook tiver processador ARM (raro), use a versão *ARM* da mesma página.
2. Baixe o **Rufus** em <https://rufus.ie> (ou o **balenaEtcher** em <https://etcher.balena.io>).
3. Coloque o pendrive, abra o Rufus, escolha o pendrive em **Dispositivo**, clique em
   **SELECIONAR** e escolha o `.iso`. Deixe o resto como está e clique em **INICIAR**.
   Confirme que o pendrive será apagado.

## Parte 3 — Instalar o Ubuntu no notebook

1. Ligue o notebook **na tomada** e, se puder, no **cabo de rede**.
2. Com o pendrive espetado, ligue o notebook e aperte repetidamente a tecla do **menu de boot**.
   Costuma ser **F12** (Dell, Lenovo, Acer), **F9** (HP), **Esc** (Asus) ou **F11**.
   Escolha o pendrive (às vezes aparece como *USB* ou *UEFI: nome do pendrive*).
   - Se não aparecer: entre na BIOS (**F2** ou **Del** ao ligar), desative **Secure Boot**
     e tente de novo.
3. No instalador (use as setas e Enter):
   - Idioma: **English** (as mensagens em português às vezes falham no modo texto) ou Português.
   - Teclado: **Portuguese (Brazil)**.
   - Tipo: **Ubuntu Server** (não o *minimized*).
   - Rede: deve aparecer um IP (ex.: `192.168.0.25`). **Anote esse número.**
   - Disco: **Use an entire disk** → confirme. *É aqui que tudo é apagado.*
   - Perfil: seu nome, nome do servidor `politicai`, usuário (ex.: `diego`) e uma senha.
   - **Marque `Install OpenSSH server`** (essencial: é por ele que você comanda o servidor).
   - Não marque nenhum pacote extra (*snaps*).
4. Quando terminar, escolha **Reboot Now** e tire o pendrive quando pedir.
5. Entre com o usuário e a senha. Se não anotou o IP, digite `hostname -I` (o primeiro número).

A partir daqui o notebook pode ficar de lado: tudo é feito pelo outro computador.

## Parte 4 — Comandar o servidor pelo Windows

No outro computador, abra o **PowerShell** (menu Iniciar → digite *PowerShell*) e conecte,
trocando o usuário e o IP pelos seus:

```powershell
ssh diego@192.168.0.25
```

Na primeira vez, digite `yes` e depois a senha do Ubuntu (ela não aparece enquanto digita).

> Dica: no roteador, reserve esse IP para o notebook (procure *DHCP* → *Reserva de endereço*),
> para ele não mudar depois de uma queda de energia.

## Parte 5 — Baixar o código e instalar

1. No GitHub, crie um token para baixar o repositório privado:
   **Settings → Developer settings → Personal access tokens → Fine-grained tokens →
   Generate new token**, acesso só ao repositório `POLITICAI`, permissão **Contents: Read-only**.
   Copie o token (ele não aparece de novo).
2. No PowerShell conectado ao servidor:

   ```bash
   sudo apt-get install -y git
   git clone https://github.com/diegoandreguetto-oss/POLITICAI.git
   cd POLITICAI
   ```

   Quando pedir *Username*, use seu usuário do GitHub. Em *Password*, cole o **token**
   (botão direito do mouse cola no PowerShell; não aparece nada na tela, é normal).
3. Rode o instalador:

   ```bash
   sudo bash deploy/servidor/instalar.sh
   ```

   Ele pergunta como o site será acessado (veja a Parte 6 antes de responder), a Project URL e
   a chave anon do Supabase. Depois faz tudo sozinho em 15 a 40 minutos: atualiza o Ubuntu,
   instala banco PostgreSQL, Python, Node.js e Caddy, aplica as regras de segurança (RLS e a
   trava de UF), compila o site, cria os serviços que voltam sozinhos depois de reiniciar e
   agenda backup diário.

   Por ser um notebook, o instalador também:
   - faz o notebook **continuar ligado com a tampa fechada** e nunca suspender;
   - cria 4 GB de memória virtual (swap) se tiver menos de 6 GB de memória;
   - avisa se o disco tiver menos de 100 GB livres.

   No fim deve aparecer `API: OK`, `Site: OK` e o **endereço do site**.
   Pode rodar o instalador de novo sem medo: ele reaproveita as respostas.

## Parte 6 — Como o site será acessado

Não é preciso abrir portas no roteador em nenhuma das opções recomendadas.

| Opção | Endereço | Precisa de | Quando usar |
|---|---|---|---|
| **1 tailscale** (recomendada) | `https://politicai.algo.ts.net` | conta gratuita no Tailscale | Acesso de qualquer lugar, de graça, sem domínio |
| **2 cloudflare** | `https://seudominio.com.br` | domínio (~R$ 40/ano) com DNS no Cloudflare | Quer um endereço bonito, próprio |
| 3 dominio | `https://seudominio.com.br` | domínio + abrir portas 80/443 no roteador | Só para servidor na nuvem; em casa, prefira a 2 |
| 4 local | `http://192.168.0.25` | nada | Só dentro de casa (mesmo Wi-Fi). O login do Supabase pode exigir https em alguns navegadores |

### Opção 1 — Tailscale

1. Crie a conta em <https://tailscale.com> (entrar com Google, Microsoft ou GitHub).
2. Na instalação, escolha `1`. O instalador mostra um link: abra no navegador e autorize o
   notebook. Em seguida pode aparecer outro link pedindo para **habilitar o Funnel**
   (o recurso que publica o site na internet): abra, confirme e espere o instalador continuar.
3. O endereço final aparece na tela, algo como `https://politicai.tail1234.ts.net`.

### Opção 2 — Cloudflare Tunnel

1. Compre o domínio (ex.: registro.br) e adicione-o a uma conta gratuita do Cloudflare,
   trocando os servidores DNS no registro.br pelos que o Cloudflare indicar.
2. No Cloudflare: **Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared**.
   Dê o nome `politicai`. Copie o **token** (o texto comprido depois de `--token`, ou do comando
   de instalação mostrado na página).
3. Em **Public Hostname**: domínio `seudominio.com.br`, *Service* **HTTP**, URL `localhost:8080`.
4. Na instalação, escolha `2`, informe o domínio e cole o token quando pedir
   (ele não aparece na tela e não é gravado em arquivo do projeto).

### Depois de qualquer opção: ligar o login

No Supabase → **Authentication → URL Configuration**, use o endereço que o instalador mostrou:

- **Site URL:** `https://politicai.tail1234.ts.net` (o seu)
- **Redirect URLs:** `https://politicai.tail1234.ts.net/**`

Teste no navegador: `SEU_ENDEREÇO/api/health` deve mostrar `{"status":"ok"}`.

## Parte 7 — Primeiro acesso e administrador

1. Abra o endereço do site, crie sua conta e confirme o e-mail.
2. Escolha sua UF. **Atenção:** é permanente para usuários comuns; só um administrador troca.
3. Para virar administrador, no servidor:

   ```bash
   cd ~/POLITICAI
   bash deploy/servidor/tornar_admin.sh seu@email.com
   ```

   Saia e entre de novo no site.

## Parte 8 — Carregar os dados do TSE

Igual à Parte 8 do [guia da Oracle](GUIA_ORACLE_WINDOWS.md#parte-8--carregar-os-dados-do-tse-e-do-ibge).
Comece com um ano e uma UF para ver se está tudo certo:

```bash
cd ~/POLITICAI
bash deploy/servidor/carregar_dados.sh 2024 PR
tail -f ~/politicai_carga.log
```

Depois, tudo (todas as UFs, 2012 a 2026; leva muitas horas, num notebook pode levar mais de um dia):

```bash
bash deploy/servidor/carregar_dados.sh
```

Pode fechar o PowerShell: a carga continua no notebook. Se cair (falta de luz), rode de novo;
ela substitui sem duplicar.

## Parte 9 — Deixar o notebook como servidor

- **Tampa fechada:** pode fechar, o instalador já desligou a suspensão. Deixe num lugar
  ventilado, de preferência com a tampa entreaberta ou sobre um suporte: notebook fechado
  esquenta mais.
- **Sempre na tomada.** A bateria funciona como um pequeno nobreak. Se ela estiver estufada
  (o notebook "levanta" ou o touchpad empena), **retire a bateria**: é risco de incêndio.
- **Voltar sozinho depois de falta de luz:** na BIOS (F2/Del ao ligar), procure
  *Power On AC*, *AC Recovery*, *Restore on AC Power Loss* ou *Wake on AC* e ative.
  Nem todo notebook tem; sem isso, é preciso apertar o botão depois de uma queda.
- **Tela:** desliga sozinha depois de alguns minutos; não atrapalha.

## Atualizar quando houver código novo

```bash
cd ~/POLITICAI
sudo bash deploy/servidor/atualizar.sh
```

## Backups

- **Automático:** `/var/backups/politicai`, um arquivo por dia, guarda 7 dias. Fica no mesmo disco:
  se o disco do notebook morrer, perde junto.
- **Cópia no seu PC** (no PowerShell do Windows, sem estar conectado ao servidor), de vez em quando:

  ```powershell
  scp "diego@192.168.0.25:/var/backups/politicai/*" .
  ```

  Os dados do TSE podem ser baixados de novo a qualquer hora; o que importa guardar são os
  usuários e as UFs escolhidas, que estão nesses backups.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| O notebook não inicia pelo pendrive | Desative *Secure Boot* na BIOS; refaça o pendrive no Rufus com esquema **GPT** |
| `ssh: connect ... timed out` | O IP mudou ou o notebook desligou. Veja o IP no próprio notebook com `hostname -I` |
| `Pouca memória` no instalador | Abaixo de 2 GB não roda. Dá para trocar o pente de memória (barato em notebooks antigos) |
| `API: FALHOU` | `sudo journalctl -u politicai-api -n 100` e envie as últimas linhas (sem senhas) |
| Endereço `.ts.net` não abre | `sudo tailscale funnel status`; se vazio, `sudo tailscale funnel --bg 8080`. Confirme que o Funnel está habilitado no painel do Tailscale |
| Site Cloudflare com erro 502/1033 | `sudo systemctl status cloudflared`; confira o Public Hostname apontando para `HTTP localhost:8080` |
| Login não volta para o site | Revise as URLs do Supabase na Parte 6 |
| Notebook muito quente ou desligando | Limpe as saídas de ar, deixe a tampa aberta, use um suporte com ventoinha |

## O que foi testado

O instalador foi testado num Ubuntu 24.04 simulado no modo `local` e com as configurações de
túnel e de domínio do Caddy validadas: banco, migrações, API e site respondem pelo mesmo endereço
(`/` e `/api/health`). **Não** foram testados num notebook de verdade: a instalação do Ubuntu, a
tampa fechada, o Tailscale Funnel e o Cloudflare Tunnel. Se algo falhar, envie a mensagem de erro.
