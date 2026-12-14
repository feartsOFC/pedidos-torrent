#!/usr/bin/env python3
"""Pedidos Torrent — worker. Rode a cada 5 min (cron + flock).

Para cada torrent COMPLETO no qBittorrent com a etiqueta `discord`:
  dono-<pc>   → fora das faixas bloqueadas (ex.: horário de ponta da tarifa de energia, backup), liga o PC
                (Wake-on-LAN) se estiver desligado, copia por SSH + tar.exe do Windows, confere o tamanho de
                cada arquivo, apaga do servidor (torrent + arquivos) e desliga o PC só se foi o worker que ligou.
  dono-jellyfin → descobre se é filme ou série (etiqueta jellyfin-filme/-serie ou parse do Radarr/Sonarr;
                na dúvida pergunta no Discord), adiciona no Radarr/Sonarr sem busca, importa (hardlink) e tira
                o torrent do qBit. O Radarr/Sonarr avisa o Jellyfin.
Os avisos saem pelo próprio bot (avisar.py), respondendo à mensagem original.

Uso: torrent_destino.py [--config /etc/pedidos-torrent/config.json] [--teste]
     --teste mostra o que faria, sem copiar, importar, apagar nem avisar.
"""
import datetime as dt, json, os, re, socket, subprocess, sys, time, urllib.parse, urllib.request

ARGS = sys.argv[1:]
TESTE = "--teste" in ARGS
CFG_PATH = ARGS[ARGS.index("--config") + 1] if "--config" in ARGS else os.environ.get("PEDIDOS_TORRENT_CONFIG", "/etc/pedidos-torrent/config.json")
CFG = json.load(open(CFG_PATH))
QBIT = CFG["qbit_url"].rstrip("/")
LOG = CFG.get("log", "/var/log/pedidos-torrent.log")
ESTADO = CFG.get("estado", "/var/lib/pedidos-torrent/estado.json")
VELOCIDADE = CFG.get("velocidade_mb_s", 40) * 1e6        # estimativa para não começar cópia que cruze uma faixa bloqueada
FOLGA = CFG.get("folga_gb", 10) * 1e9                     # espaço que precisa sobrar no disco do PC
PCS = CFG.get("pcs", {})
MIDIA = CFG.get("midia", {})                              # {"ct": 206} = qBit/Radarr/Sonarr num CT do Proxmox; sem "ct" = local
ARR = CFG.get("arr", {})

# Modo cópia do homelab (pausa os torrents e limita a leitura se o disco saturar). Opcional: fora do host do
# homelab o módulo não existe e as cópias rodam só com nice.
sys.path.append("/usr/local/bin")
try:
    import homelab_modo_copia as MODO_COPIA
except ImportError:
    MODO_COPIA = None


def leitor_tar(cmd, quem):
    """Comando que lê o arquivo do disco do servidor; entra no modo cópia na primeira vez."""
    if MODO_COPIA and not TESTE:
        MODO_COPIA.inicio(quem)
        return MODO_COPIA.comando(["nice", "-n", "10"] + cmd)
    return ["nice", "-n", "10"] + cmd


def gravar_estado(est):
    """Grava em .tmp e troca: um reboot/queda no meio não deixa o estado truncado (o worker leria {} e
    esqueceria quem ligou qual PC)."""
    os.makedirs(os.path.dirname(ESTADO), exist_ok=True)
    with open(ESTADO + ".tmp", "w") as f:
        json.dump(est, f)
    os.replace(ESTADO + ".tmp", ESTADO)


def minutos(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


FAIXAS = [(minutos(f["inicio"]), minutos(f["fim"]), f["nome"], f.get("so_dias_uteis", False)) for f in CFG.get("bloqueios", [])]


def log(msg):
    linha = time.strftime("%F %T ") + "pedidos-torrent: " + msg
    print(linha, flush=True)
    if not TESTE:
        with open(LOG, "a") as f:
            f.write(linha + "\n")


def avisar(hash_, texto, perguntar_tipo=False):
    if TESTE:
        print("  [discord]", texto)
        return
    cmd = CFG["avisar"] + [hash_, texto]
    if perguntar_tipo:
        cmd.append("--perguntar-tipo")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode:
        log(f"aviso não enviado ({r.stderr.strip()[-150:]}): {texto}")


def qbit(caminho, dados=None):
    req = urllib.request.Request(QBIT + caminho, data=urllib.parse.urlencode(dados).encode() if dados else None)
    return urllib.request.urlopen(req, timeout=30).read()


# ---------- horário ----------
def pascoa(ano):
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    return dt.date(ano, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)


def feriado(dia):  # feriados nacionais do Brasil (os mesmos que a ANEEL usa na tarifa branca)
    if not CFG.get("feriados_brasil", True):
        return False
    p = pascoa(dia.year)
    moveis = {p - dt.timedelta(days=47), p - dt.timedelta(days=2), p + dt.timedelta(days=60)}
    fixos = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)}
    return dia in moveis or (dia.month, dia.day) in fixos


def bloqueios(dia):
    d0 = dt.datetime.combine(dia, dt.time())
    util = dia.weekday() < 5 and not feriado(dia)
    return [(d0 + dt.timedelta(minutes=a), d0 + dt.timedelta(minutes=b), nome)
            for a, b, nome, so_util in FAIXAS if util or not so_util]


def bloqueado(duracao_s):
    """Devolve o motivo se [agora, agora+duração] cruza uma faixa bloqueada; senão None."""
    ini = dt.datetime.now()
    fim = ini + dt.timedelta(seconds=duracao_s)
    dia = ini.date()
    while dia <= fim.date():
        for a, b, nome in bloqueios(dia):
            if ini < b and fim > a:
                return f"{nome} ({a:%H:%M}–{b:%H:%M})"
        dia += dt.timedelta(days=1)
    return None


# ---------- PCs ----------
def ssh(pc, comando, entrada=None, timeout=300):
    s = CFG.get("ssh", {})
    base = list(s.get("via", [])) + ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                                     "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=6"]
    if s.get("chave"):
        base += ["-i", s["chave"]]
    if s.get("known_hosts"):
        base += ["-o", f"UserKnownHostsFile={s['known_hosts']}"]
    base += [f"{pc['usuario']}@{pc['ip']}", comando]
    return subprocess.run(base, stdin=entrada, capture_output=True, text=True, errors="replace", timeout=timeout)


def ps(pc, script, timeout=300):
    import base64
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; " + script
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    return ssh(pc, f"powershell -NoProfile -NonInteractive -EncodedCommand {enc}", timeout=timeout)


def lit(texto):
    """Texto para ir entre aspas simples no PowerShell: ' vira ''. Sem isso um torrent como "Assassin's Creed"
    quebrava o comando (e um nome montado de propósito rodaria comando no PC)."""
    return str(texto).replace("'", "''")


OCIOSO_EM_USO_MIN = 15


def ocioso_min(t):
    """Coluna de ocioso do quser: "none"/"nenhum"/"." = 0; "5" = 5 min; "1:05" = 65; "2+03:00" = 2 dias e 3 h."""
    t = t.strip().lower()
    if t in ("none", "nenhum", "nenhuma", "."):
        return 0
    m = re.fullmatch(r"(?:(\d+)\+)?(?:(\d+):)?(\d+)", t)
    if not m:
        return None
    d, h, mi = (int(x) if x else 0 for x in m.groups())
    return d * 1440 + h * 60 + mi


def em_uso(saida_quser, limite_min=OCIOSO_EM_USO_MIN):
    """True se há sessão ativa no Windows com uso (teclado/mouse) nos últimos `limite_min` minutos.
    Entende o quser em inglês (Active) e em português (Ativo)."""
    for linha in saida_quser.splitlines()[1:]:
        cols = linha.lstrip(">").split()
        for i, c in enumerate(cols[:-1]):
            if c.lower() in ("active", "ativo", "ativa"):
                o = ocioso_min(cols[i + 1])
                if o is None or o < limite_min:
                    return True
    return False


def desligar(pc):
    """Desliga o PC que o worker ligou, menos se alguém começou a usar no meio da cópia. Nunca levanta exceção
    (o estado da rodada ainda precisa ser gravado). Devolve True se mandou desligar."""
    try:
        if em_uso(ssh(pc, "quser", timeout=60).stdout):
            log(f"{pc['nome']}: ficou ligado — tem alguém usando")
            return False
        ssh(pc, "shutdown.exe /s /t 120", timeout=60)
        log(f"{pc['nome']}: desligando (foi ligado pelo worker)")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"{pc['nome']}: não consegui desligar ({e})")
        return False


def online(pc):
    try:
        return ps(pc, "'ok'").stdout.strip().endswith("ok")
    except Exception:
        return False


def acordar(pc):
    pacote = b"\xff" * 6 + bytes.fromhex(pc["mac"].replace(":", "").replace("-", "")) * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    for _ in range(3):
        s.sendto(pacote, (CFG.get("broadcast", "255.255.255.255"), 9))
    for _ in range(40):  # até ~6 min
        time.sleep(8)
        if online(pc):
            time.sleep(30)  # deixa o Windows terminar de subir
            return True
    return False


def escolher_destino(pc, tamanho):
    r = ps(pc, "Get-Volume | ? { $_.DriveLetter -and $_.DriveType -eq 'Fixed' -and $_.FileSystem -eq 'NTFS' } | "
               "% { \"$($_.DriveLetter)|$($_.SizeRemaining)\" }")
    vols = sorted(((int(l.split("|")[1]), l.split("|")[0]) for l in r.stdout.splitlines() if "|" in l), reverse=True)
    if not vols:
        raise RuntimeError(f"não consegui listar os discos do {pc['nome']}: {r.stderr.strip()[-200:]}")
    if pc.get("destino"):
        letra = pc["destino"][0]
        livre = dict((l, s) for s, l in vols).get(letra)
        if livre is None:
            raise RuntimeError(f"disco {letra}: não encontrado no {pc['nome']}")
        destino = pc["destino"]
    else:
        livre, letra = vols[0]
        destino = f"{letra}:/torrents"
    if livre - tamanho < FOLGA:
        raise RuntimeError(f"sem espaço no {letra}: do {pc['nome']} ({livre / 1e9:.0f} GB livres, precisa {tamanho / 1e9:.1f} GB + 10)")
    return destino


def remotos(pc, destino, topo):
    alvo, destino = lit(f"{destino}/{topo}"), lit(destino)
    r = ps(pc, f"[IO.Directory]::CreateDirectory('{destino}') | Out-Null; "  # New-Item do PowerShell 5.1 não tem -LiteralPath
               f"$b=(Resolve-Path -LiteralPath '{destino}').ProviderPath.TrimEnd('\\').Length+1; "
               f"if (Test-Path -LiteralPath '{alvo}') {{ Get-Item -LiteralPath '{alvo}' | ? {{ -not $_.PSIsContainer }} | "
               f"% {{ $_.FullName.Substring($b).Replace('\\','/') + '|' + $_.Length }}; "
               f"Get-ChildItem -Recurse -File -LiteralPath '{alvo}' -ErrorAction SilentlyContinue | "
               f"% {{ $_.FullName.Substring($b).Replace('\\','/') + '|' + $_.Length }} }}")
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-200:])
    return {l.rsplit("|", 1)[0]: int(l.rsplit("|", 1)[1]) for l in r.stdout.splitlines() if "|" in l}


def copiar(pc, t, base_host, destino):
    rel_topo = os.path.relpath(t["content_path"], t["save_path"])
    topo_host = os.path.join(base_host, rel_topo)
    if os.path.isfile(topo_host):
        arquivos = [(rel_topo, os.path.getsize(topo_host))]
    else:
        arquivos = [(os.path.relpath(os.path.join(r, n), base_host), os.path.getsize(os.path.join(r, n)))
                    for r, _, ns in os.walk(topo_host) for n in ns]
    for rodada in range(3):
        ja = remotos(pc, destino, rel_topo)
        faltam = [(p, s) for p, s in arquivos if ja.get(p) != s]
        if not faltam:
            return len(arquivos)
        for p, s in faltam:
            leitor = subprocess.Popen(leitor_tar(["tar", "--format=pax", "-cf", "-", "-C", base_host, p], "torrentbot"),
                                      stdout=subprocess.PIPE)
            r = ssh(pc, f'tar -xf - -C "{destino}"', entrada=leitor.stdout, timeout=None)  # aspas: destino com espaço
            leitor.stdout.close()
            leitor.wait()
            if r.returncode or leitor.returncode:
                log(f"erro copiando {p}: tar {leitor.returncode}, ssh {r.returncode} {r.stderr.strip()[-150:]}")
                time.sleep(30)
    ja = remotos(pc, destino, rel_topo)
    erradas = [p for p, s in arquivos if ja.get(p) != s]
    if erradas:
        raise RuntimeError(f"{len(erradas)} arquivo(s) não conferem no PC (ex.: {erradas[0]})")
    conferir_hash(pc, base_host, destino, arquivos)
    return len(arquivos)


def conferir_hash(pc, base_host, destino, arquivos):
    """SHA-256 de cada arquivo no servidor × no PC (Get-FileHash). Pega a cópia que chegou corrompida (o tamanho
    bate, o conteúdo não). Se não bater, apaga o arquivo do PC (a próxima rodada copia de novo) e falha."""
    for p, tam in arquivos:
        r = subprocess.run(leitor_tar(["sha256sum", os.path.join(base_host, p)], "torrentbot"), capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"sha256 no servidor falhou: {r.stderr.strip()[-150:]}")
        local = r.stdout.split()[0].lower()
        alvo = lit(f"{destino}/{p}")
        r = ps(pc, f"(Get-FileHash -Algorithm SHA256 -LiteralPath '{alvo}').Hash", timeout=max(600, tam / 20e6))
        if (r.stdout.strip().splitlines() or [""])[-1].strip().lower() != local:
            ps(pc, f"Remove-Item -LiteralPath '{alvo}' -Force")
            raise RuntimeError(f"{os.path.basename(p)} chegou diferente no PC (SHA-256 não confere) — apagado, copio de novo")


# ---------- Jellyfin (roda onde estão o Radarr/Sonarr; as chaves de API são lidas lá e não saem de lá) ----------
JELLY = r'''
import json, os, re, sys, time, urllib.parse, urllib.request
hash_, tipo, CFG = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
def chave(a): return re.search("<ApiKey>(.*?)</ApiKey>", open(CFG[a]["config_xml"]).read()).group(1)
APIS = {a: (CFG[a]["url"].rstrip("/") + "/api/v3/", chave(a)) for a in ("radarr", "sonarr")}
def api(app, caminho, corpo=None, metodo=None):
    url, k = APIS[app]
    req = urllib.request.Request(url + caminho, data=json.dumps(corpo).encode() if corpo is not None else None,
                                 headers={"X-Api-Key": k, "Content-Type": "application/json"}, method=metodo)
    return json.load(urllib.request.urlopen(req, timeout=60))
def q(s): return urllib.parse.quote(s)
Q0 = {"quality": {"id": 0, "name": "Unknown"}, "revision": {"version": 1, "real": 0, "isRepack": False}}
VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".ts", ".m2ts", ".webm")
def criar(p):  # Radarr/Sonarr dão 500 no manualimport se a pasta do filme/série ainda não existe
    if not os.path.isdir(p):
        os.makedirs(p); os.chmod(p, 0o2775)
        try: os.chown(p, 0, __import__("grp").getgrnam(CFG.get("grupo", "media")).gr_gid)
        except Exception: pass
t = json.load(urllib.request.urlopen(CFG["qbit_url"].rstrip("/") + f"/torrents/info?hashes={hash_}"))[0]
nome, caminho = t["name"], t["content_path"]
if tipo == "auto":
    ep = (api("sonarr", "parse?title=" + q(nome)) or {}).get("parsedEpisodeInfo") or {}
    fm = (api("radarr", "parse?title=" + q(nome)) or {}).get("parsedMovieInfo") or {}
    if ep.get("seriesTitle") and (ep.get("episodeNumbers") or ep.get("fullSeason") or ep.get("isMultiSeason")):
        tipo = "serie"
    elif fm.get("movieTitles") and fm.get("year"):
        tipo = "filme"
    else:
        print(json.dumps({"duvida": True})); sys.exit()
def esperar(app, cmd):
    for _ in range(120):
        c = api(app, f"command/{cmd['id']}")
        if c["status"] in ("completed", "failed", "aborted", "cancelled", "orphaned"):
            return c
        time.sleep(5)
    return c
if tipo == "filme":
    fm = (api("radarr", "parse?title=" + q(nome)) or {}).get("parsedMovieInfo") or {}
    titulo, ano = (fm.get("movieTitles") or [re.sub(r"[._]+", " ", nome)])[0], fm.get("year") or 0
    res = api("radarr", "movie/lookup?term=" + q(f"{titulo} {ano}" if ano else titulo))
    if not res:
        print(json.dumps({"erro": f"não achei o filme '{titulo}' no TMDB"})); sys.exit()
    m = next((x for x in res if ano and abs(x.get("year", 0) - ano) <= 1), res[0])
    if not m.get("id"):
        m = api("radarr", "movie", {"title": m["title"], "tmdbId": m["tmdbId"], "year": m["year"], "qualityProfileId": CFG["radarr"]["perfil"],
                                    "rootFolderPath": CFG["radarr"]["raiz"], "monitored": False,
                                    "addOptions": {"searchForMovie": False}})
    criar(m["path"])
    itens = api("radarr", f"manualimport?folder={q(caminho)}&filterExistingFiles=false")
    arqs = [i for i in itens if i["path"].lower().endswith(VIDEO) and not any("ample" in r.get("reason", "") for r in i.get("rejections", []))]
    if not arqs:
        print(json.dumps({"erro": "nenhum arquivo de vídeo importável", "rejeicoes": [r.get("reason") for i in itens for r in i.get("rejections", [])][:5]})); sys.exit()
    arqs = [max(arqs, key=lambda i: i.get("size", 0))]
    files = [{"path": i["path"], "movieId": m["id"], "quality": i.get("quality") or Q0, "languages": i.get("languages") or [{"id": 1, "name": "English"}],
              "releaseGroup": i.get("releaseGroup") or "", "indexerFlags": 0, "downloadId": hash_.upper()} for i in arqs]
    c = esperar("radarr", api("radarr", "command", {"name": "ManualImport", "files": files, "importMode": "copy"}))
    ok = api("radarr", f"movie/{m['id']}").get("hasFile")
    print(json.dumps({"ok": bool(ok), "tipo": "filme", "titulo": f"{m['title']} ({m['year']})", "status": c.get("status"),
                      "msg": c.get("message", "")}))
else:
    ep = (api("sonarr", "parse?title=" + q(nome)) or {}).get("parsedEpisodeInfo") or {}
    info = ep.get("seriesTitleInfo") or {}
    titulo = info.get("titleWithoutYear") or ep.get("seriesTitle") or re.sub(r"[._]+", " ", nome)
    res = api("sonarr", "series/lookup?term=" + q(f"{titulo} {info.get('year') or ''}".strip()))
    if not res:
        print(json.dumps({"erro": f"não achei a série '{titulo}' no TVDB"})); sys.exit()
    s = next((x for x in res if info.get("year") and x.get("year") == info["year"]), res[0])
    if not s.get("id"):
        s = api("sonarr", "series", {"title": s["title"], "tvdbId": s["tvdbId"], "qualityProfileId": CFG["sonarr"]["perfil"], "seasonFolder": True,
                                     "rootFolderPath": CFG["sonarr"]["raiz"], "monitored": False, "seasons": s.get("seasons", []),
                                     "addOptions": {"monitor": "none", "searchForMissingEpisodes": False}})
    criar(s["path"])
    antes = api("sonarr", f"series/{s['id']}").get("statistics", {}).get("episodeFileCount", 0)
    itens = api("sonarr", f"manualimport?folder={q(caminho)}&filterExistingFiles=false")
    eps = {}
    files, sem = [], []
    for i in itens:
        if not i["path"].lower().endswith(VIDEO) or any("ample" in r.get("reason", "") for r in i.get("rejections", [])):
            continue
        ids = [e["id"] for e in i.get("episodes") or []]
        if not ids:
            n = i.get("seasonNumber"); nums = [e.get("episodeNumber") for e in i.get("episodes") or []]
            pe = (api("sonarr", "parse?title=" + q(os.path.basename(i["path"]))) or {}).get("parsedEpisodeInfo") or {}
            n = pe.get("seasonNumber", n); nums = pe.get("episodeNumbers") or nums
            if n is not None and nums:
                if n not in eps:
                    eps[n] = {e["episodeNumber"]: e["id"] for e in api("sonarr", f"episode?seriesId={s['id']}&seasonNumber={n}")}
                ids = [eps[n][x] for x in nums if x in eps[n]]
        if ids:
            files.append({"path": i["path"], "seriesId": s["id"], "episodeIds": ids, "quality": i.get("quality") or Q0,
                          "languages": i.get("languages") or [], "releaseGroup": i.get("releaseGroup") or "",
                          "indexerFlags": 0, "releaseType": i.get("releaseType", "singleEpisode"), "downloadId": hash_.upper()})
        else:
            sem.append(os.path.basename(i["path"]))
    if not files:
        print(json.dumps({"erro": "não consegui casar nenhum episódio", "sem": sem[:5]})); sys.exit()
    c = esperar("sonarr", api("sonarr", "command", {"name": "ManualImport", "files": files, "importMode": "copy"}))
    depois = api("sonarr", f"series/{s['id']}").get("statistics", {}).get("episodeFileCount", 0)
    print(json.dumps({"ok": depois - antes >= len(files), "tipo": "serie", "titulo": s["title"], "importados": depois - antes,
                      "esperados": len(files), "sem": sem[:5], "status": c.get("status"), "msg": c.get("message", "")}))
'''


def executar_midia(cmd):
    # lxc-attach direto (é o que o `pct exec` faz por baixo, sem subir o Perl do Proxmox: ~0,8 s de CPU a menos e
    # sem ler do HD a cada chamada, que pesa com o disco saturado).
    return (["lxc-attach", "-n", str(MIDIA["ct"]), "--clear-env", "--"] + cmd) if MIDIA.get("ct") else cmd


def raiz_midia():
    """Caminho, visto do worker, para a raiz do sistema de arquivos onde o qBit grava."""
    if not MIDIA.get("ct"):
        return ""
    pid = subprocess.check_output(["lxc-info", "-n", str(MIDIA["ct"]), "-p", "-H"], text=True).strip()
    return f"/proc/{pid}/root"


def jellyfin(t, tipo):
    cfg = {"qbit_url": MIDIA.get("qbit_url_local", QBIT), "grupo": ARR.get("grupo", "media"),
           "radarr": ARR["radarr"], "sonarr": ARR["sonarr"]}
    try:
        r = subprocess.run(executar_midia(["python3", "-c", JELLY, t["hash"], tipo, json.dumps(cfg)]),
                           capture_output=True, text=True, errors="replace", timeout=900)
    except subprocess.TimeoutExpired:  # não derruba a rodada (PCs ligados e estado ficariam para trás)
        return {"erro": "Radarr/Sonarr não terminaram a importação em 15 min"}
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"erro": (r.stderr or r.stdout).strip()[-300:]}


# ---------- principal ----------
def main():
    if MODO_COPIA and not TESTE:
        MODO_COPIA.limpar()
    try:
        with open(ESTADO) as f:
            est = json.load(f)
        lido = json.dumps(est, sort_keys=True)
    except Exception:
        est, lido = {}, None
    def marca(h, chave):
        """True se é a primeira vez (para não repetir aviso)."""
        e = est.setdefault(h, {})
        if e.get(chave):
            return False
        e[chave] = time.time()
        return True

    try:
        ts = json.loads(qbit("/torrents/info?tag=discord"))
    except (OSError, ValueError) as e:  # URLError/timeout/JSON: qBit fora do ar (CT reiniciando) — uma linha, sem traceback
        log(f"qBittorrent fora do ar ({getattr(e, 'reason', e)}); tento de novo na próxima rodada")
        return
    raiz = raiz_midia()
    acordados = set()
    pendentes_pc = {}
    for t in ts:
        h, tags = t["hash"], {x.strip() for x in t["tags"].split(",")}
        if t["progress"] < 1 or t["state"] in ("checkingUP", "checkingDL", "moving", "missingFiles", "error"):
            continue
        if marca(h, "concluido"):
            avisar(h, f"✅ Download concluído: **{t['name']}** ({t['size'] / 1e9:.1f} GB).")
        dono = next((x[5:] for x in tags if x.startswith("dono-")), None)
        if not dono:
            if time.time() - t.get("completion_on", time.time()) > 6 * 3600 and marca(h, "sem_dono"):
                avisar(h, f"⏳ **{t['name']}** terminou há mais de 6 h e ninguém escolheu o dono — continua no servidor.")
            continue
        if dono == "jellyfin" and ARR:
            tipo = "filme" if "jellyfin-filme" in tags else "serie" if "jellyfin-serie" in tags else "auto"
            if est.get(h, {}).get("perguntou") and tipo == "auto":
                continue
            log(f"jellyfin {tipo}: {t['name']}")
            if TESTE:
                continue
            r = jellyfin(t, tipo)
            if r.get("duvida"):
                est.setdefault(h, {})["perguntou"] = time.time()
                avisar(h, f"🎬 Não consegui saber se **{t['name']}** é filme ou série. Qual é?", perguntar_tipo=True)
            elif r.get("ok"):
                qbit("/torrents/delete", {"hashes": h, "deleteFiles": "true"})
                extra = f" ({r['importados']} episódio(s))" if r.get("tipo") == "serie" else ""
                avisar(h, f"🍿 **{r['titulo']}** já está no Jellyfin{extra}. Pode assistir (o Jellyfin atualiza em ~1 min).")
                log(f"jellyfin ok: {r}")
                est.pop(h, None)
            else:
                log(f"jellyfin falhou: {r}")
                if marca(h, "erro_jellyfin"):
                    avisar(h, f"❌ Não consegui colocar **{t['name']}** no Jellyfin: {json.dumps(r, ensure_ascii=False)[:500]}\n"
                              "O torrent continua no servidor; vou tentar de novo a cada 5 min sem avisar de novo.")
            continue
        if dono in PCS:
            pendentes_pc.setdefault(dono, []).append(t)

    for dono, lista in pendentes_pc.items():
        pc = PCS[dono]
        for t in lista:
            h = t["hash"]
            motivo = bloqueado(t["size"] / VELOCIDADE + 600)
            if motivo:
                log(f"{pc['nome']}: esperando ({motivo}) — {t['name']}")
                if marca(h, "esperando"):
                    avisar(h, f"🕔 **{t['name']}** vai para o {pc['nome']} depois do {motivo}.")
                continue
            log(f"{pc['nome']}: copiar {t['name']} ({t['size'] / 1e9:.1f} GB)")
            if TESTE:
                continue
            try:
                if dono not in acordados and not online(pc):
                    log(f"{pc['nome']} desligado → WoL")
                    if not acordar(pc):
                        raise RuntimeError(f"o {pc['nome']} não ligou pelo WoL em 6 min")
                    acordados.add(dono)
                destino = escolher_destino(pc, t["size"])
                avisar(h, f"📤 Copiando **{t['name']}** para o {pc['nome']} em `{destino.replace('/', chr(92))}`...")
                t0 = time.time()
                base_host = raiz + t["save_path"].rstrip("/")
                n = copiar(pc, t, base_host, destino)
                qbit("/torrents/delete", {"hashes": h, "deleteFiles": "true"})
                mins = (time.time() - t0) / 60
                avisar(h, f"💾 **{t['name']}** está no {pc['nome']} em `{destino.replace('/', chr(92))}` "
                          f"({n} arquivo(s), {t['size'] / 1e9:.1f} GB, {mins:.0f} min, conferido por SHA-256). Apagado do servidor.")
                log(f"{pc['nome']}: ok {t['name']} em {mins:.0f} min")
                est.pop(h, None)
            except Exception as e:
                log(f"{pc['nome']}: falhou {t['name']}: {e}")
                if marca(h, "erro_pc"):
                    avisar(h, f"❌ Não consegui copiar **{t['name']}** para o {pc['nome']}: {str(e)[:300]}\n"
                              "Continua no servidor; tento de novo a cada 5 min (sem repetir este aviso).")
                break
        if dono in acordados:
            desligar(pc)

    vivos = {t["hash"] for t in ts}
    est = {h: v for h, v in est.items() if h in vivos}
    if not TESTE and json.dumps(est, sort_keys=True) != lido:  # sem mudança não grava (era 1 escrita no HD a cada 5 min)
        gravar_estado(est)


if __name__ == "__main__":
    main()
