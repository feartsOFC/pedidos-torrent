# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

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
