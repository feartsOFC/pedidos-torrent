<div align="center">

# 📥 Pedidos Torrent

**Mande um torrent num canal do Discord e ele aparece no PC certo ou no Jellyfin, sem ninguém mexer em nada.**

[![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![discord.py](https://img.shields.io/badge/discord.py-2.5-5865F2?logo=discord&logoColor=white)](https://discordpy.readthedocs.io/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![qBittorrent](https://img.shields.io/badge/qBittorrent-WebAPI-2F67BA?logo=qbittorrent&logoColor=white)](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-(qBittorrent-5.0))
[![Jellyfin](https://img.shields.io/badge/Jellyfin-Radarr%20%2B%20Sonarr-00A4DC?logo=jellyfin&logoColor=white)](https://jellyfin.org/)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-green)](LICENSE)

</div>

---

## Como funciona

1. Alguém cola um **link magnet** ou anexa um **arquivo `.torrent`** no canal.
2. O bot coloca no qBittorrent e pergunta **de quem é** com botões.
3. Quando o download termina, o worker leva o arquivo para o lugar certo e avisa no mesmo fio:
   - **Dono com PC** → liga o PC pela rede (Wake-on-LAN), copia, confere arquivo por arquivo (tamanho e SHA-256), apaga do servidor e desliga o PC de novo (só se foi ele que ligou e ninguém começou a usar).
   - **Jellyfin** → descobre se é filme ou série, entrega para o Radarr/Sonarr importar e o Jellyfin já mostra.

```mermaid
flowchart LR
    U([👤 Discord]) -- magnet / .torrent --> B[🤖 Bot]
    B -- adiciona + etiqueta --> Q[(qBittorrent)]
    B -. botões: Ana · Bruno · Jellyfin .-> U
    W[⚙️ Worker<br/>cron 5 min] -- torrent completo? --> Q
    W -- Wake-on-LAN + SSH + tar --> PC[🖥️ PC do dono]
    W -- importação manual --> A[Radarr / Sonarr]
    A --> J[🎬 Jellyfin]
    W -. avisos no fio .-> B
```

### No Discord

```text
você      magnet:?xt=urn:btih:08ada5a7…&dn=Sintel
bot       📥 Sintel · 0.1 GB
          Quem é o dono?   [🖥️ Ana]  [💻 Bruno]  [🎬 Jellyfin]
bot       🎬 Dono: Jellyfin — vai para a biblioteca do Jellyfin quando terminar.
bot       ✅ Download concluído: Sintel (0.1 GB).
bot       🎬 Não consegui saber se Sintel é filme ou série. Qual é?   [Filme]  [Série]
bot       🍿 Sintel (2010) já está no Jellyfin. Pode assistir.
```

E quando o dono tem PC (a cópia é feita com Wake-on-LAN e conferência de tamanho):

![Pedido indo para o PC no Discord](docs/img/discord.png)

## Destaques

- **Respeita a conta de luz.** Faixas de horário bloqueadas são configuráveis, por exemplo a ponta da Tarifa Branca (17:30–20:30 em dias úteis, sem os feriados nacionais) ou a janela do backup. O worker não começa uma cópia que vá cruzar uma delas.
- **Liga e desliga sozinho.** O PC acorda por Wake-on-LAN e só é desligado se estava desligado antes.
- **Escolhe o disco.** O destino pode ser fixo (`F:/torrents`) ou o disco NTFS com mais espaço livre do PC, sempre deixando uma folga.
- **Não afoga o disco do servidor.** A leitura roda com `nice`. Se existir o módulo opcional `homelab_modo_copia` (em `/usr/local/bin`), a cópia entra nele: pausa os torrents enquanto copia e limita a leitura se o disco continuar saturado. Sem o módulo, nada muda.
- **Cópia conferida e retomável.** Cada arquivo é comparado pelo tamanho. Se o PC reiniciar no meio, a próxima rodada continua de onde parou, e o servidor só apaga depois que tudo bate.
- **Jellyfin sem trabalho manual.** Ele usa o parse do Radarr/Sonarr para saber se é filme ou série. Se não conseguir, pergunta com botões. Depois adiciona o título sem disparar busca e importa por hardlink, sem ocupar o dobro do espaço.
- **Sem portas novas.** O bot só fala com o Discord e com o qBittorrent, e o worker usa SSH de saída.
- **Chaves ficam onde estão.** As chaves de API do Radarr/Sonarr são lidas na própria máquina deles e nunca passam pelo bot.

## Estrutura

```text
pedidos-torrent/
├── bot/                    # bot do Discord (container)
│   ├── bot.py              # escuta o canal, fala com o qBittorrent, botões
│   ├── avisar.py           # o worker usa para responder no fio da mensagem
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── worker/
│   ├── torrent_destino.py  # leva os torrents prontos ao destino (cron)
│   ├── config.example.json
│   └── pedidos-torrent.cron
├── docker-compose.yml
└── LICENSE
```

## Requisitos

| Peça | Para quê |
|---|---|
| **qBittorrent 5.x** com WebUI | A API precisa responder sem login para o bot e o worker. Use a whitelist de sub-rede do qBit. |
| **Docker + Compose** | Rodar o bot |
| **Python 3.11+** no worker | Só biblioteca padrão |
| **PCs Windows 10/11** | OpenSSH Server com chave, `tar.exe` (já vem no Windows) e Wake-on-LAN ligado na BIOS e na placa |
| **Radarr + Sonarr** (opcional) | Para o dono "Jellyfin". A pasta de downloads e a biblioteca precisam estar no mesmo disco (hardlink). |
| **Proxmox** (opcional) | Se o qBit e o *arr rodam num container LXC, o worker usa `lxc-attach` (o mesmo que o `pct exec` faz, mais leve) e lê os arquivos por `/proc/<pid>/root` |

## Instalação

### 1. Aplicação no Discord

1. Em [discord.com/developers/applications](https://discord.com/developers/applications), clique em **New Application** e depois em **Bot**.
2. Ligue o **Message Content Intent**. Sem ele o bot não lê os links.
3. Clique em **Reset Token** e guarde o token. Ele vai só no `.env`.
4. Convide o bot para o servidor com as permissões *View Channel*, *Send Messages* e *Read Message History* (`permissions=68608`):
   ```
   https://discord.com/oauth2/authorize?client_id=<ID_DA_APLICAÇÃO>&scope=bot&permissions=68608
   ```

### 2. Bot

```bash
git clone https://github.com/feartsOFC/pedidos-torrent.git
cd pedidos-torrent
cp bot/.env.example bot/.env && chmod 600 bot/.env
nano bot/.env            # DISCORD_TOKEN, CANAL_ID, QBIT_URL, DONOS
docker compose up -d --build
docker logs -f pedidos-torrent   # "conectado como … ouvindo o canal …"
```

| Variável | Exemplo | Descrição |
|---|---|---|
| `DISCORD_TOKEN` | — | Token do bot |
| `CANAL_ID` | `1234567890123456789` | Canal que o bot escuta (Modo Desenvolvedor → Copiar ID) |
| `QBIT_URL` | `http://192.168.1.50:8080/api/v2` | API do qBittorrent |
| `DONOS` | `ana:Ana:🖥️,bruno:Bruno:💻` | `chave:Nome:emoji`. A chave precisa existir em `pcs` no config do worker. |
| `JELLYFIN` | `1` | `1` mostra o botão Jellyfin |
| `DONOS_DISCORD` | `ana:123456789012345678,bruno:…` | Opcional. `chave:id da conta no Discord`. Vazio = qualquer pessoa do canal escolhe qualquer dono; preenchido = cada um escolhe o próprio PC ou o Jellyfin (quem não está na lista, só o Jellyfin). Chave `*` = dono do bot: escolhe qualquer PC (`*:123456789012345678`). |

### 3. Worker

```bash
sudo mkdir -p /etc/pedidos-torrent
sudo cp worker/config.example.json /etc/pedidos-torrent/config.json
sudo chmod 600 /etc/pedidos-torrent/config.json && sudo nano /etc/pedidos-torrent/config.json
sudo install -m 755 worker/torrent_destino.py /usr/local/bin/pedidos-torrent-worker
pedidos-torrent-worker --teste          # mostra o que faria, sem mexer em nada
sudo cp worker/pedidos-torrent.cron /etc/cron.d/pedidos-torrent
```

<details>
<summary><b>Referência do <code>config.json</code></b></summary>

| Chave | Descrição |
|---|---|
| `qbit_url` | API do qBittorrent vista pelo worker |
| `avisar` | Comando que roda o `avisar.py` do bot (ex.: `["docker","exec","pedidos-torrent","python","avisar.py"]`). Via Proxmox: prefixe com `["lxc-attach","-n","<ct>","--clear-env","--"]`. |
| `ssh.via` | Prefixo opcional para sair por outra máquina (ex.: `["lxc-attach","-n","204","--clear-env","--"]` quando só ela pode entrar nos PCs) |
| `ssh.chave`, `ssh.known_hosts` | Chave e known_hosts usados no SSH para os PCs |
| `broadcast` | Endereço de broadcast da rede para o Wake-on-LAN |
| `velocidade_mb_s` | Velocidade estimada da cópia. Serve para não começar uma cópia que cruze uma faixa bloqueada. |
| `folga_gb` | Espaço que precisa sobrar no disco do PC |
| `bloqueios[]` | `{nome, inicio, fim, so_dias_uteis}`. Horários sem cópia. |
| `feriados_brasil` | Feriados nacionais contam como fim de semana nas faixas `so_dias_uteis` |
| `pcs.<chave>` | `{nome, ip, mac, usuario, destino}`. Com `destino: null`, usa o disco com mais espaço livre + `\torrents`. |
| `midia.ct` | ID do CT do Proxmox onde roda o qBit/*arr (`null` = mesma máquina) |
| `midia.qbit_url_local` | API do qBit vista de dentro dessa máquina |
| `arr.radarr` / `arr.sonarr` | `{url, config_xml, perfil, raiz}`. A chave de API é lida do `config.xml` na hora. |

</details>

### 4. PCs Windows

No PowerShell como administrador:

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service sshd -StartupType Automatic; Start-Service sshd
# conta administradora: a chave pública vai em C:\ProgramData\ssh\administrators_authorized_keys
New-NetFirewallRule -DisplayName "SSH Pedidos Torrent" -Direction Inbound -Protocol TCP -LocalPort 22 `
  -RemoteAddress 192.168.1.10 -Action Allow     # só a máquina do worker
```

## Etiquetas no qBittorrent

| Etiqueta | Quem põe | Significado |
|---|---|---|
| `discord` | bot | O torrent veio do canal e o worker deve cuidar dele |
| `dono-<chave>` | bot (botão) | Para onde vai |
| `jellyfin-filme` / `jellyfin-serie` | bot (botão) | Tipo, quando o parse não decidiu |

Torrents sem a etiqueta `discord` são ignorados. Torrent sem dono fica no servidor, e o canal recebe um lembrete depois de 6 h.

## Limitações conhecidas

- Os PCs de destino precisam ser Windows (usa `tar.exe` e `shutdown.exe`).
- Torrents só com executáveis falsos não têm o que copiar. Vale configurar a lista de exclusão de arquivos do qBittorrent (`*.exe`, `*.lnk`, `*.scr`…).
- O parse de filme ou série depende do nome do release. Nomes sem ano ou sem `S01E01` caem na pergunta.

## Licença

[MIT](LICENSE)

Histórico de versões: [CHANGELOG.md](CHANGELOG.md).

## Testes

```bash
python3 -m unittest discover -s tests -t .
```
Sem rede, sem PC, sem qBit e sem Discord (tudo substituído): 127 testes, menos de 1 s. O bot é testado sem o
discord.py (stubs mínimos de `discord` e `aiohttp`); o worker, do aviso ao `main()` de ponta a ponta.
