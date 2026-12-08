# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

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
