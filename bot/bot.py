"""Pedidos Torrent — bot de Discord.

Escuta UM canal. Cada link magnet ou anexo .torrent vai para o qBittorrent (etiqueta `discord`) e o bot
responde com botões para escolher o dono. A escolha vira etiqueta no qBit (`dono-<chave>`); quem leva o
arquivo para o destino é o worker (worker/torrent_destino.py), que avisa no canal por avisar.py.
"""
import base64, hashlib, json, logging, os, re

import aiohttp
import discord

TOKEN = os.environ["DISCORD_TOKEN"]
CANAL = int(os.environ["CANAL_ID"])
QBIT = os.environ.get("QBIT_URL", "http://localhost:8080/api/v2").rstrip("/")
ESTADO = os.environ.get("ESTADO", "/app/data/estado.json")
MAX_TORRENT = 10 * 1024 * 1024
MAGNET = re.compile(r"magnet:\?[^\s<>]+", re.I)
TIPOS = {"filme": "Filme", "serie": "Série"}


def ler_donos():
    """DONOS="ana:Ana:🖥️,bruno:Bruno:💻" → donos com PC. JELLYFIN=1 acrescenta o botão Jellyfin."""
    donos = {}
    for item in filter(None, (x.strip() for x in os.environ.get("DONOS", "").split(","))):
        chave, nome, *emoji = item.split(":")
        donos[chave.strip().lower()] = (nome.strip(), (emoji[0].strip() if emoji else "🖥️"))
    if os.environ.get("JELLYFIN", "1") == "1":
        donos["jellyfin"] = ("Jellyfin", "🎬")
    if not donos:
        raise SystemExit("Configure DONOS e/ou JELLYFIN=1")
    return donos


DONOS = ler_donos()

def ler_donos_discord():
    """DONOS_DISCORD="ana:123456789012345678,bruno:..." (chave do dono : id da conta no Discord). Vazio = qualquer
    pessoa do canal escolhe qualquer dono (como antes). Preenchido = cada um escolhe o próprio PC ou o Jellyfin; quem
    não está na lista, só o Jellyfin (o worker liga e copia para o PC escolhido). Chave `*` = dono do bot: escolhe
    qualquer PC ou o Jellyfin (ex.: DONOS_DISCORD="*:123456789012345678")."""
    mapa = {}
    for item in filter(None, (x.strip() for x in os.environ.get("DONOS_DISCORD", "").split(","))):
        chave, _, uid = item.partition(":")
        if uid.strip().isdigit():
            mapa[int(uid)] = chave.strip().lower()
    return mapa


DONOS_DISCORD = ler_donos_discord()


def pode_escolher(user_id, escolha):
    return not DONOS_DISCORD or escolha == "jellyfin" or DONOS_DISCORD.get(user_id) in (escolha, "*")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("pedidos-torrent")


# ---------- estado (hash → mensagem original, usado pelo avisar.py) ----------
def ler_estado():
    try:
        return json.load(open(ESTADO))
    except Exception:
        return {}


def gravar(hash_, **campos):
    e = ler_estado()
    e.setdefault(hash_, {}).update(campos)
    tmp = ESTADO + ".tmp"
    json.dump(e, open(tmp, "w"))
    os.replace(tmp, ESTADO)


# ---------- infohash ----------
def hash_magnet(link):
    m = re.search(r"xt=urn:btih:([a-z0-9]+)", link, re.I)
    if not m:
        return None
    h = m.group(1)
    if len(h) == 40:
        return h.lower()
    if len(h) == 32:
        return base64.b32decode(h.upper()).hex()
    return None


def hash_arquivo(dados):
    """SHA-1 do dicionário 'info' (bencode): o infohash v1 que o qBittorrent usa."""
    def pular(i):
        c = dados[i:i + 1]
        if c == b"i":
            return dados.index(b"e", i) + 1
        if c in (b"l", b"d"):
            i += 1
            while dados[i:i + 1] != b"e":
                i = pular(i)
            return i + 1
        dois = dados.index(b":", i)
        return dois + 1 + int(dados[i:dois])
    if dados[:1] != b"d":
        return None
    i = 1
    while dados[i:i + 1] != b"e":
        dois = dados.index(b":", i)
        chave = dados[dois + 1:dois + 1 + int(dados[i:dois])]
        i = dois + 1 + int(dados[i:dois])
        fim = pular(i)
        if chave == b"info":
            return hashlib.sha1(dados[i:fim]).hexdigest()
        i = fim
    return None


# ---------- qBittorrent ----------
async def qbit(sessao, caminho, dados=None):
    pedido = sessao.post(QBIT + caminho, data=dados) if dados is not None else sessao.get(QBIT + caminho)
    async with pedido as r:
        texto = await r.text()
        if r.status != 200:
            raise RuntimeError(f"qBit {caminho}: HTTP {r.status} {texto[:100]}")
        return texto


async def info(sessao, hash_):
    lista = json.loads(await qbit(sessao, f"/torrents/info?hashes={hash_}"))
    return lista[0] if lista else None


# ---------- botões ----------
def botoes_dono(hash_):
    v = discord.ui.View(timeout=None)
    for chave, (nome, emoji) in DONOS.items():
        v.add_item(discord.ui.Button(label=nome, emoji=emoji, style=discord.ButtonStyle.primary,
                                     custom_id=f"dono:{hash_}:{chave}"))
    return v


def destino(chave):
    if chave == "jellyfin":
        return "vai para a biblioteca do Jellyfin"
    return f"vai para o PC de {DONOS[chave][0]}"


class Bot(discord.Client):
    async def setup_hook(self):
        self.sessao = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))

    async def close(self):
        await self.sessao.close()
        await super().close()

    async def on_ready(self):
        log.info("conectado como %s; ouvindo o canal %s; donos: %s", self.user, CANAL, ", ".join(DONOS))

    async def on_message(self, msg):
        if msg.author.bot or msg.channel.id != CANAL:
            return
        itens = [("magnet", m) for m in MAGNET.findall(msg.content)]
        itens += [("arquivo", a) for a in msg.attachments if a.filename.lower().endswith(".torrent")]
        for tipo, item in itens:
            try:
                await self.adicionar(msg, tipo, item)
            except Exception as e:
                log.exception("falha ao adicionar")
                await msg.reply(f"❌ Não consegui adicionar no qBittorrent: `{str(e)[:300]}`", mention_author=False)

    async def adicionar(self, msg, tipo, item):
        s = self.sessao
        form = aiohttp.FormData()
        if tipo == "magnet":
            hash_ = hash_magnet(item)
            form.add_field("urls", item)
            nome_padrao = "aguardando metadados"
        else:
            if item.size > MAX_TORRENT:
                raise RuntimeError(".torrent maior que 10 MB")
            dados = await item.read()
            hash_ = hash_arquivo(dados)
            form.add_field("torrents", dados, filename=item.filename, content_type="application/x-bittorrent")
            nome_padrao = item.filename
        if not hash_:
            raise RuntimeError("não consegui ler o hash do torrent")
        existente = await info(s, hash_)
        if not existente:
            form.add_field("tags", "discord")
            if "Fails" in await qbit(s, "/torrents/add", form):
                raise RuntimeError("o qBittorrent recusou o torrent")
        await qbit(s, "/torrents/addTags", {"hashes": hash_, "tags": "discord"})
        t = await info(s, hash_)
        nome = (t or {}).get("name") or nome_padrao
        tamanho = f" · {t['size'] / 1e9:.1f} GB" if t and t.get("size", 0) > 0 else ""
        aviso = "\n⚠️ Já estava no qBittorrent." if existente else ""
        resp = await msg.reply(f"📥 **{nome}**{tamanho}{aviso}\nQuem é o dono?", view=botoes_dono(hash_),
                               mention_author=False)
        gravar(hash_, canal=msg.channel.id, mensagem=msg.id, resposta=resp.id, autor=msg.author.id, nome=str(nome))
        log.info("adicionado %s (%s) por %s", hash_, nome, msg.author)

    async def on_interaction(self, inter):
        cid = (inter.data or {}).get("custom_id", "")
        if inter.type != discord.InteractionType.component or not cid.startswith(("dono:", "tipo:")):
            return
        acao, hash_, escolha = cid.split(":", 2)
        s = self.sessao
        try:
            t = await info(s, hash_)
            if not t:
                await inter.response.edit_message(content=inter.message.content + "\n❌ Esse torrent não está mais no qBittorrent.", view=None)
                return
            if acao == "dono" and not pode_escolher(inter.user.id, escolha):
                meu = DONOS_DISCORD.get(inter.user.id)
                await inter.response.send_message(
                    "❌ Você só pode escolher " + (f"o seu PC ({DONOS[meu][0]}) ou " if meu in DONOS else "") + "o Jellyfin.",
                    ephemeral=True)
                return
            if acao == "dono":
                if escolha not in DONOS:
                    raise RuntimeError(f"dono desconhecido: {escolha}")
                velhas = ",".join(f"dono-{d}" for d in DONOS) + ",jellyfin-filme,jellyfin-serie"
                await qbit(s, "/torrents/removeTags", {"hashes": hash_, "tags": velhas})
                await qbit(s, "/torrents/addTags", {"hashes": hash_, "tags": f"dono-{escolha}"})
                gravar(hash_, dono=escolha)
                nome, emoji = DONOS[escolha]
                texto = (f"📥 **{t['name']}** · {t['size'] / 1e9:.1f} GB\n"
                         f"{emoji} Dono: **{nome}** ({inter.user.display_name}) — {destino(escolha)} quando terminar.")
            else:
                await qbit(s, "/torrents/removeTags", {"hashes": hash_, "tags": "jellyfin-filme,jellyfin-serie"})
                await qbit(s, "/torrents/addTags", {"hashes": hash_, "tags": f"jellyfin-{escolha}"})
                texto = inter.message.content + f"\n✅ Tipo: **{TIPOS[escolha]}** ({inter.user.display_name})."
            await inter.response.edit_message(content=texto, view=None)
            log.info("%s %s = %s por %s", acao, hash_, escolha, inter.user)
        except Exception as e:
            log.exception("falha no botão")
            if not inter.response.is_done():
                await inter.response.send_message(f"❌ Erro: `{str(e)[:300]}`", ephemeral=True)


if __name__ == "__main__":
    intents = discord.Intents.none()
    intents.guilds = True
    intents.guild_messages = True
    intents.message_content = True
    Bot(intents=intents).run(TOKEN, log_handler=None)
