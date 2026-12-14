# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

## [1.2.4] — 14/12/2026

### Corrigido
- **qBittorrent fora do ar não gera mais traceback.** Quando o qBit não responde (container/CT reiniciando, queda de
  rede), o worker escreve uma linha só no log ("qBittorrent fora do ar …; tento de novo na próxima rodada") e sai
  com código 0, em vez de um traceback de ~25 linhas a cada 5 min.

### Mudou
- **O estado só é gravado quando muda.** Antes o `estado.json` era regravado a cada rodada (288 escritas por dia no
  disco mesmo sem nenhum pedido); agora só quando um aviso, cópia ou importação altera alguma coisa.
- 5 testes novos (qBit fora do ar, resposta inválida, estado sem mudança, estado que muda, torrent que sumiu): 132 no
  total.

## [1.2.3] — 14/12/2026

### Mudou
- **O worker entra nos containers com `lxc-attach`, e não mais com `pct exec`.** O `pct exec` sobe o Perl do Proxmox a
  cada chamada (~0,8 s de CPU, lendo do disco); o `lxc-attach -n <ct> --clear-env --` faz a mesma coisa direto. Vale
  para a importação no Radarr/Sonarr (`executar_midia`) e para os exemplos de `ssh.via` e `avisar` no README. Quem
  usa `pct exec` na própria config não precisa mudar nada: continua funcionando.

## [1.2.2] — 08/12/2026

### Novo
- `tests/test_bot_handlers.py`: 41 testes do bot (`bot/bot.py`) importado de verdade, com stubs mínimos de `discord` e
  `aiohttp` (rodam sem o discord.py e sem rede): hash do magnet (hex e base32) e do `.torrent` (SHA-1 do `info`),
  leitura de `DONOS`/`JELLYFIN`, estado, API do qBit (HTTP 403/500, JSON inválido), mensagens (ignora bots e outros
  canais, separa magnets e anexos `.torrent`, recusa arquivo > 10 MB ou sem hash, "já estava no qBittorrent", qBit que
  recusa) e botões (dono, Filme/Série, torrent que sumiu, permissão por `DONOS_DISCORD` com a mensagem certa para cada
  um, dono desconhecido, erro só para quem clicou).
- `tests/test_worker_fluxo.py`: 52 testes do worker: aviso pelo `avisar.py`, chamadas ao qBit, comando SSH (via,
  chave, known_hosts), modo cópia, PC online, Wake-on-LAN (pacote mágico, broadcast, desiste em ~6 min), escolha do
  disco (mais livre, destino fixo, folga de 10 GB), cópia em 3 rodadas, SHA-256, Radarr/Sonarr num CT (timeout e saída
  inválida) e o `main()` de ponta a ponta: avisos que não se repetem, PC ligado pelo worker é desligado no fim, erro
  para a fila do PC, faixa bloqueada, Jellyfin (filme, série, dúvida perguntada uma vez, erro avisado uma vez) e
  `--teste` sem gravar nada.
- Cobertura (trace): worker 47% → 99%, bot 0% → 96% (só o `__main__` e a função já testada à parte ficam fora).
  127 testes no total.

## [1.2.1] — 08/12/2026

### Novo
- `tests/test_avisar.py`: 10 testes do aviso que o worker manda no canal (`bot/avisar.py`), rodando o script de verdade
  sem rede: responde à mensagem original no canal dela; sem estado (ou com o arquivo corrompido) vai ao canal padrão;
  ninguém é marcado (nem `@everyone` no nome do torrent); texto cortado em 1.990 caracteres; botões Filme/Série no
  formato que o bot entende; cabeçalhos do bot. 34 testes no total.

## [1.2.0] — 02/12/2026

### Novo
- `DONOS_DISCORD` aceita a chave `*` para o dono do bot: ele escolhe qualquer PC ou o Jellyfin
  (ex.: `DONOS_DISCORD="*:123456789012345678"`). Quem não está na lista continua só com o Jellyfin.

## [1.1.1] — 02/12/2026

### Corrigido
- Pasta de destino com espaço (ex.: `D:/Meus Downloads`) quebrava a cópia: o `tar -C` agora vai entre aspas.
- O estado do worker é gravado num arquivo temporário e trocado de uma vez: queda de luz no meio da gravação não deixa
  o JSON pela metade (o worker esqueceria quem ligou qual PC).

### Novo
- `tests/`: 23 testes de unidade sem rede (`python3 -m unittest discover -s tests -t .`): apóstrofo no PowerShell,
  PC em uso não é desligado, SHA-256 que não confere, destino com espaço, feriados móveis e faixas bloqueadas, regra
  `DONOS_DISCORD` do bot.

## [1.1.0] — 02/12/2026

### Novo
- A cópia para o PC agora confere o **SHA-256** de cada arquivo (antes só o tamanho). Se chegar diferente, o arquivo
  é apagado do PC e copiado de novo na próxima rodada.
- `DONOS_DISCORD` (opcional, no `bot/.env`): liga cada conta do Discord ao seu dono; aí cada pessoa só escolhe o
  próprio PC ou o Jellyfin. Sem a variável, tudo continua como antes.

### Mudou
- O PC que o worker ligou não é desligado no fim se alguém começou a usar durante a cópia (sessão ativa no Windows
  com teclado/mouse nos últimos 15 min, pelo `quser`). Erro ao desligar não interrompe mais a rodada.

### Corrigido
- Torrent com apóstrofo no nome (ex.: "Assassin's Creed", "Ocean's Eleven") não era copiado para o PC: o nome ia
  sem escape para o PowerShell e o comando quebrava. Agora vai escapado (e um nome montado de propósito não roda mais
  comando no PC).
- Importação no Jellyfin que passava de 15 min derrubava a rodada inteira (PCs ligados ficavam ligados e os avisos se
  repetiam); agora vira um erro só daquele torrent.

## [1.0.0] — 29/11/2026
Primeira versão marcada; é o que roda em produção hoje.

### Novo
- Bot do Discord para pedir torrents e worker que entrega no PC do dono ou no Jellyfin (26/11).
- Modo cópia opcional no worker (pausa torrents e limita a leitura durante a cópia).

### Corrigido
- Criação da pasta no PC com PowerShell 5.1 (`New-Item` não aceita `-LiteralPath`).
