# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

## [1.0.0] — 29/11/2026
Primeira versão marcada; é o que roda em produção hoje.

### Novo
- Bot do Discord para pedir torrents e worker que entrega no PC do dono ou no Jellyfin (26/11).
- Modo cópia opcional no worker (pausa torrents e limita a leitura durante a cópia).

### Corrigido
- Criação da pasta no PC com PowerShell 5.1 (`New-Item` não aceita `-LiteralPath`).
