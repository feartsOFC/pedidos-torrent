"""Testes dos handlers do bot (bot/bot.py) sem o discord.py, sem aiohttp e sem rede.

    python3 -m unittest discover -s tests -t .

O módulo é importado de verdade com stubs mínimos de `discord` e `aiohttp` em sys.modules (só durante o import);
mensagens, anexos, interações e a sessão HTTP do qBit são objetos falsos. IDs e token são fictícios.
"""
import asyncio
import base64
import hashlib
import importlib.util
import json
import logging
import os
import sys
import tempfile
import types
import unittest
import warnings
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANAL = 100000000000000001
BRUNO = 111111111111111111
LUCAS = 222222222222222222
DONO_BOT = 999999999999999999
HASH = "ab" * 20


# ---------- stubs de discord e aiohttp ----------
def stub_discord():
    d = types.ModuleType("discord")

    class Client:
        def __init__(self, *a, **kw):
            self.user = "bot-teste"

        async def close(self):
            self.fechado = True

    class View:
        def __init__(self, timeout=180):
            self.timeout = timeout
            self.children = []

        def add_item(self, item):
            self.children.append(item)

    class Button:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    d.Client = Client
    d.ui = types.SimpleNamespace(View=View, Button=Button)
    d.ButtonStyle = types.SimpleNamespace(primary="primary")
    d.InteractionType = types.SimpleNamespace(component="component", application_command="application_command")
    d.Intents = types.SimpleNamespace(none=lambda: types.SimpleNamespace())
    return d


def stub_aiohttp():
    a = types.ModuleType("aiohttp")

    class FormData:
        def __init__(self):
            self.campos = []

        def add_field(self, nome, valor, **kw):
            self.campos.append((nome, valor, kw))

        def nomes(self):
            return [c[0] for c in self.campos]

    class ClientSession:
        def __init__(self, **kw):
            self.kw = kw

        async def close(self):
            self.fechada = True

    a.FormData = FormData
    a.ClientSession = ClientSession
    a.ClientTimeout = lambda **kw: kw
    return a


def carregar_bot(env=None):
    tmp = tempfile.mkdtemp(prefix="bot-teste-")
    base = {"DISCORD_TOKEN": "token-falso", "CANAL_ID": str(CANAL), "QBIT_URL": "http://192.168.1.50:8080/api/v2/",
            "ESTADO": f"{tmp}/estado.json", "DONOS": "bruno:Bruno:💻,lucas:Lucas", "JELLYFIN": "1", "DONOS_DISCORD": ""}
    base.update(env or {})
    with mock.patch.dict(os.environ, base), \
            mock.patch.dict(sys.modules, {"discord": stub_discord(), "aiohttp": stub_aiohttp()}), \
            mock.patch.object(logging, "basicConfig"):
        spec = importlib.util.spec_from_file_location("bot_teste", f"{RAIZ}/bot/bot.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    m.log.propagate = False
    m.log.addHandler(logging.NullHandler())
    m._tmp = tmp
    return m


B = carregar_bot()


def rodar(coro):
    return asyncio.run(coro)


# ---------- falsos da API do qBit ----------
class Resposta:
    def __init__(self, status, texto):
        self.status, self._texto = status, texto

    async def text(self):
        return self._texto

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class SessaoQbit:
    """Responde por caminho (sem a query string). `torrents` é a lista devolvida por /torrents/info."""

    def __init__(self, torrents=None, add="Ok.", erros=None):
        self.torrents = list(torrents or [])
        self.add = add
        self.erros = erros or {}
        self.pedidos = []

    def _responder(self, metodo, url, dados):
        caminho = url[len(B.QBIT):].split("?", 1)[0]
        self.pedidos.append((metodo, caminho, dados))
        if caminho in self.erros:
            return Resposta(*self.erros[caminho])
        if caminho == "/torrents/info":
            return Resposta(200, json.dumps(self.torrents))
        if caminho == "/torrents/add":
            return Resposta(200, self.add)
        return Resposta(200, "")

    def get(self, url):
        return self._responder("GET", url, None)

    def post(self, url, data=None):
        return self._responder("POST", url, data)

    def caminhos(self):
        return [p[1] for p in self.pedidos]

    def dados(self, caminho):
        return [p[2] for p in self.pedidos if p[1] == caminho]


# ---------- falsos do Discord ----------
class Msg:
    def __init__(self, conteudo="", anexos=(), autor_bot=False, canal=CANAL, autor=BRUNO, id_=500):
        self.content = conteudo
        self.attachments = list(anexos)
        self.author = types.SimpleNamespace(bot=autor_bot, id=autor)
        self.channel = types.SimpleNamespace(id=canal)
        self.id = id_
        self.respostas = []

    async def reply(self, texto, **kw):
        self.respostas.append((texto, kw))
        return types.SimpleNamespace(id=900)


class Anexo:
    def __init__(self, nome, dados=b"", tamanho=None):
        self.filename, self._dados = nome, dados
        self.size = len(dados) if tamanho is None else tamanho

    async def read(self):
        return self._dados


class RespostaInter:
    def __init__(self, feita=False):
        self.editadas, self.enviadas, self._feita = [], [], feita

    async def edit_message(self, **kw):
        self.editadas.append(kw)
        self._feita = True

    async def send_message(self, texto, **kw):
        self.enviadas.append((texto, kw))
        self._feita = True

    def is_done(self):
        return self._feita


def inter(custom_id, user=BRUNO, tipo="component", feita=False):
    return types.SimpleNamespace(data={"custom_id": custom_id}, type=tipo, response=RespostaInter(feita),
                                 user=types.SimpleNamespace(id=user, display_name="Bruno"),
                                 message=types.SimpleNamespace(content="📥 **Filme X** · 2.0 GB\nQuem é o dono?"))


def bencode(x):
    if isinstance(x, int):
        return b"i%de" % x
    if isinstance(x, bytes):
        return b"%d:%s" % (len(x), x)
    if isinstance(x, list):
        return b"l" + b"".join(bencode(i) for i in x) + b"e"
    return b"d" + b"".join(bencode(k) + bencode(v) for k, v in sorted(x.items())) + b"e"


def ler_json(caminho):
    with open(caminho) as f:
        return json.load(f)


class SemAvisoDeArquivo(unittest.TestCase):
    """O bot grava/lê o estado com json.dump(e, open(...)) sem with: o CPython fecha na hora, mas o unittest mostra
    ResourceWarning. Silenciado aqui para não poluir a saída (não muda o comportamento)."""

    def setUp(self):
        self.enterContext(warnings.catch_warnings())
        warnings.simplefilter("ignore", ResourceWarning)


def novo_bot(sessao):
    b = B.Bot()
    b.sessao = sessao
    return b


TORRENT = {"hash": HASH, "name": "Filme X", "size": 2_000_000_000}


# ---------- funções puras ----------
class TestHashes(unittest.TestCase):
    def test_magnet_hex_40(self):
        self.assertEqual(B.hash_magnet(f"magnet:?xt=urn:btih:{HASH.upper()}&dn=x"), HASH)

    def test_magnet_base32_vira_hex(self):
        bruto = bytes(range(20))
        b32 = base64.b32encode(bruto).decode()
        self.assertEqual(B.hash_magnet(f"magnet:?xt=urn:btih:{b32}"), bruto.hex())
        self.assertEqual(B.hash_magnet(f"magnet:?xt=urn:btih:{b32.lower()}"), bruto.hex())

    def test_magnet_invalido(self):
        for link in ("magnet:?dn=sem-hash", "magnet:?xt=urn:btih:abc", f"magnet:?xt=urn:btih:{'a' * 41}", ""):
            with self.subTest(link=link):
                self.assertIsNone(B.hash_magnet(link))

    def test_hash_arquivo_e_o_sha1_do_info(self):
        info = {b"name": b"Filme X", b"piece length": 16384, b"pieces": b"x" * 20,
                b"files": [{b"length": 10, b"path": [b"a.mkv"]}]}
        dados = bencode({b"announce": b"http://tracker.exemplo/announce", b"info": info, b"z": [1, 2]})
        self.assertEqual(B.hash_arquivo(dados), hashlib.sha1(bencode(info)).hexdigest())

    def test_hash_arquivo_sem_info_ou_invalido(self):
        self.assertIsNone(B.hash_arquivo(bencode({b"announce": b"x"})))
        self.assertIsNone(B.hash_arquivo(b"<html>nao e torrent</html>"))
        self.assertIsNone(B.hash_arquivo(b""))


class TestConfig(unittest.TestCase):
    def test_ler_donos(self):
        self.assertEqual(B.DONOS, {"bruno": ("Bruno", "💻"), "lucas": ("Lucas", "🖥️"), "jellyfin": ("Jellyfin", "🎬")})

    def test_sem_jellyfin(self):
        with mock.patch.dict(os.environ, {"DONOS": " Bruno:Bruno ", "JELLYFIN": "0"}):
            self.assertEqual(B.ler_donos(), {"bruno": ("Bruno", "🖥️")})

    def test_sem_nenhum_dono_para(self):
        with mock.patch.dict(os.environ, {"DONOS": "", "JELLYFIN": "0"}):
            with self.assertRaises(SystemExit):
                B.ler_donos()

    def test_qbit_url_sem_barra_final(self):
        self.assertEqual(B.QBIT, "http://192.168.1.50:8080/api/v2")

    def test_destino(self):
        self.assertEqual(B.destino("jellyfin"), "vai para a biblioteca do Jellyfin")
        self.assertEqual(B.destino("bruno"), "vai para o PC de Bruno")

    def test_botoes_dono(self):
        v = B.botoes_dono(HASH)
        self.assertIsNone(v.timeout)  # botões não expiram
        self.assertEqual([b.custom_id for b in v.children],
                         [f"dono:{HASH}:bruno", f"dono:{HASH}:lucas", f"dono:{HASH}:jellyfin"])
        self.assertEqual([b.label for b in v.children], ["Bruno", "Lucas", "Jellyfin"])


class TestEstado(SemAvisoDeArquivo):
    def setUp(self):
        super().setUp()
        self.estado = tempfile.mktemp(prefix="estado-", suffix=".json", dir=B._tmp)
        self.p = mock.patch.object(B, "ESTADO", self.estado)
        self.p.start()
        self.addCleanup(self.p.stop)

    def test_sem_arquivo_e_vazio(self):
        self.assertEqual(B.ler_estado(), {})

    def test_corrompido_e_vazio(self):
        with open(self.estado, "w") as f:
            f.write("{meio json")
        self.assertEqual(B.ler_estado(), {})

    def test_gravar_junta_campos(self):
        B.gravar(HASH, canal=1, mensagem=2)
        B.gravar(HASH, dono="bruno")
        B.gravar("cd" * 20, nome="Outro")
        e = ler_json(self.estado)
        self.assertEqual(e[HASH], {"canal": 1, "mensagem": 2, "dono": "bruno"})
        self.assertEqual(e["cd" * 20], {"nome": "Outro"})
        self.assertFalse(os.path.exists(self.estado + ".tmp"))


class TestQbit(unittest.TestCase):
    def test_get_e_post(self):
        s = SessaoQbit(torrents=[TORRENT])
        self.assertEqual(rodar(B.info(s, HASH)), TORRENT)
        rodar(B.qbit(s, "/torrents/addTags", {"hashes": HASH, "tags": "discord"}))
        self.assertEqual(s.pedidos[0][:2], ("GET", "/torrents/info"))
        self.assertEqual(s.pedidos[1], ("POST", "/torrents/addTags", {"hashes": HASH, "tags": "discord"}))

    def test_info_vazio_e_none(self):
        self.assertIsNone(rodar(B.info(SessaoQbit(), HASH)))

    def test_http_erro_levanta(self):
        for status in (403, 500):
            with self.subTest(status=status):
                s = SessaoQbit(erros={"/torrents/info": (status, "Forbidden")})
                with self.assertRaisesRegex(RuntimeError, f"HTTP {status}"):
                    rodar(B.info(s, HASH))

    def test_json_invalido_levanta(self):
        s = SessaoQbit(erros={"/torrents/info": (200, "<html>")})
        with self.assertRaises(ValueError):
            rodar(B.info(s, HASH))


# ---------- on_message / adicionar ----------
class TestMensagem(SemAvisoDeArquivo):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(B, "ESTADO", os.path.join(tempfile.mkdtemp(dir=B._tmp), "estado.json"))
        p.start()
        self.addCleanup(p.stop)

    def test_ignora_bot_e_outro_canal(self):
        b = novo_bot(SessaoQbit())
        b.adicionar = mock.AsyncMock()
        rodar(b.on_message(Msg(f"magnet:?xt=urn:btih:{HASH}", autor_bot=True)))
        rodar(b.on_message(Msg(f"magnet:?xt=urn:btih:{HASH}", canal=123)))
        b.adicionar.assert_not_called()

    def test_separa_magnets_e_torrents(self):
        b = novo_bot(SessaoQbit())
        b.adicionar = mock.AsyncMock()
        anexos = [Anexo("filme.TORRENT", b"d4:infod1:xi1eee"), Anexo("foto.png", b"png")]
        msg = Msg(f"olha <magnet:?xt=urn:btih:{HASH}&dn=a> e magnet:?xt=urn:btih:{'cd' * 20} fim", anexos)
        rodar(b.on_message(msg))
        chamados = [(c.args[1], c.args[2]) for c in b.adicionar.await_args_list]
        self.assertEqual(chamados[0], ("magnet", f"magnet:?xt=urn:btih:{HASH}&dn=a"))  # o > não entra no link
        self.assertEqual(chamados[1], ("magnet", f"magnet:?xt=urn:btih:{'cd' * 20}"))
        self.assertEqual(chamados[2], ("arquivo", anexos[0]))
        self.assertEqual(len(chamados), 3)

    def test_texto_sem_link_nao_faz_nada(self):
        b = novo_bot(SessaoQbit())
        b.adicionar = mock.AsyncMock()
        rodar(b.on_message(Msg("bom dia, alguém tem o link?")))
        b.adicionar.assert_not_called()

    def test_falha_responde_com_erro(self):
        b = novo_bot(SessaoQbit())
        b.adicionar = mock.AsyncMock(side_effect=RuntimeError("qBit fora do ar"))
        msg = Msg(f"magnet:?xt=urn:btih:{HASH}")
        rodar(b.on_message(msg))
        texto, kw = msg.respostas[0]
        self.assertIn("❌ Não consegui adicionar no qBittorrent", texto)
        self.assertIn("qBit fora do ar", texto)
        self.assertFalse(kw["mention_author"])

    def test_magnet_novo(self):
        s = SessaoQbit()
        b = novo_bot(s)
        msg = Msg(f"magnet:?xt=urn:btih:{HASH}")

        async def add_e_aparece():  # depois do add o torrent passa a existir
            orig = s._responder

            def resp(metodo, url, dados):
                r = orig(metodo, url, dados)
                if url.endswith("/torrents/add"):
                    s.torrents = [TORRENT]
                return r
            s._responder = resp
            await b.adicionar(msg, "magnet", f"magnet:?xt=urn:btih:{HASH}")
        rodar(add_e_aparece())
        self.assertEqual(s.caminhos(), ["/torrents/info", "/torrents/add", "/torrents/addTags", "/torrents/info"])
        form = s.dados("/torrents/add")[0]
        self.assertEqual(form.nomes(), ["urls", "tags"])
        self.assertIn(("tags", "discord", {}), form.campos)
        texto, kw = msg.respostas[0]
        self.assertIn("📥 **Filme X** · 2.0 GB", texto)
        self.assertNotIn("Já estava", texto)
        self.assertEqual([x.custom_id for x in kw["view"].children][0], f"dono:{HASH}:bruno")
        e = ler_json(B.ESTADO)[HASH]
        self.assertEqual(e, {"canal": CANAL, "mensagem": 500, "resposta": 900, "autor": BRUNO, "nome": "Filme X"})

    def test_magnet_sem_metadados_ainda(self):
        s = SessaoQbit()
        msg = Msg()
        rodar(novo_bot(s).adicionar(msg, "magnet", f"magnet:?xt=urn:btih:{HASH}"))
        self.assertIn("**aguardando metadados**\nQuem é o dono?", msg.respostas[0][0])

    def test_ja_estava_no_qbit_nao_adiciona_de_novo(self):
        s = SessaoQbit(torrents=[TORRENT])
        msg = Msg()
        rodar(novo_bot(s).adicionar(msg, "magnet", f"magnet:?xt=urn:btih:{HASH}"))
        self.assertNotIn("/torrents/add", s.caminhos())
        self.assertIn("/torrents/addTags", s.caminhos())
        self.assertIn("⚠️ Já estava no qBittorrent.", msg.respostas[0][0])

    def test_qbit_recusa(self):
        s = SessaoQbit(add="Fails.")
        with self.assertRaisesRegex(RuntimeError, "recusou"):
            rodar(novo_bot(s).adicionar(Msg(), "magnet", f"magnet:?xt=urn:btih:{HASH}"))

    def test_magnet_sem_hash(self):
        s = SessaoQbit()
        with self.assertRaisesRegex(RuntimeError, "hash"):
            rodar(novo_bot(s).adicionar(Msg(), "magnet", "magnet:?dn=sem-hash"))
        self.assertEqual(s.pedidos, [])

    def test_arquivo_torrent(self):
        info = {b"name": b"Serie Y", b"pieces": b"y" * 20}
        dados = bencode({b"info": info})
        h = hashlib.sha1(bencode(info)).hexdigest()
        s = SessaoQbit()
        msg = Msg()
        rodar(novo_bot(s).adicionar(msg, "arquivo", Anexo("serie.torrent", dados)))
        form = s.dados("/torrents/add")[0]
        nome, valor, kw = form.campos[0]
        self.assertEqual((nome, valor), ("torrents", dados))
        self.assertEqual(kw, {"filename": "serie.torrent", "content_type": "application/x-bittorrent"})
        self.assertEqual(s.dados("/torrents/addTags")[0]["hashes"], h)
        self.assertIn("**serie.torrent**", msg.respostas[0][0])   # sem nome no qBit, usa o do arquivo

    def test_arquivo_grande_demais(self):
        s = SessaoQbit()
        with self.assertRaisesRegex(RuntimeError, "maior que 10 MB"):
            rodar(novo_bot(s).adicionar(Msg(), "arquivo", Anexo("x.torrent", b"d", tamanho=B.MAX_TORRENT + 1)))
        self.assertEqual(s.pedidos, [])

    def test_arquivo_que_nao_e_torrent(self):
        with self.assertRaisesRegex(RuntimeError, "hash"):
            rodar(novo_bot(SessaoQbit()).adicionar(Msg(), "arquivo", Anexo("x.torrent", b"<html>")))


# ---------- on_interaction (botões) ----------
class TestBotoes(SemAvisoDeArquivo):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(B, "ESTADO", os.path.join(tempfile.mkdtemp(dir=B._tmp), "estado.json"))
        p.start()
        self.addCleanup(p.stop)

    def test_ignora_outros_tipos_e_ids(self):
        s = SessaoQbit(torrents=[TORRENT])
        for i in (inter(f"dono:{HASH}:bruno", tipo="application_command"), inter("outro:1:2"),
                  types.SimpleNamespace(data=None, type="component")):
            rodar(novo_bot(s).on_interaction(i))
        self.assertEqual(s.pedidos, [])

    def test_torrent_sumiu(self):
        i = inter(f"dono:{HASH}:bruno")
        rodar(novo_bot(SessaoQbit()).on_interaction(i))
        ed = i.response.editadas[0]
        self.assertIn("❌ Esse torrent não está mais no qBittorrent.", ed["content"])
        self.assertTrue(ed["content"].startswith("📥 **Filme X**"))
        self.assertIsNone(ed["view"])

    def test_escolhe_dono_livre(self):
        s = SessaoQbit(torrents=[TORRENT])
        i = inter(f"dono:{HASH}:lucas")
        rodar(novo_bot(s).on_interaction(i))
        tirar = s.dados("/torrents/removeTags")[0]
        self.assertEqual(tirar["tags"], "dono-bruno,dono-lucas,dono-jellyfin,jellyfin-filme,jellyfin-serie")
        self.assertEqual(s.dados("/torrents/addTags")[0], {"hashes": HASH, "tags": "dono-lucas"})
        texto = i.response.editadas[0]["content"]
        self.assertIn("🖥️ Dono: **Lucas** (Bruno) — vai para o PC de Lucas quando terminar.", texto)
        self.assertIn("2.0 GB", texto)
        self.assertEqual(ler_json(B.ESTADO)[HASH], {"dono": "lucas"})

    def test_jellyfin(self):
        s = SessaoQbit(torrents=[TORRENT])
        i = inter(f"dono:{HASH}:jellyfin")
        rodar(novo_bot(s).on_interaction(i))
        self.assertIn("vai para a biblioteca do Jellyfin", i.response.editadas[0]["content"])

    def test_tipo_filme_e_serie(self):
        for escolha, rotulo in (("filme", "Filme"), ("serie", "Série")):
            with self.subTest(escolha=escolha):
                s = SessaoQbit(torrents=[TORRENT])
                i = inter(f"tipo:{HASH}:{escolha}")
                rodar(novo_bot(s).on_interaction(i))
                self.assertEqual(s.dados("/torrents/removeTags")[0]["tags"], "jellyfin-filme,jellyfin-serie")
                self.assertEqual(s.dados("/torrents/addTags")[0]["tags"], f"jellyfin-{escolha}")
                self.assertTrue(i.response.editadas[0]["content"].endswith(f"\n✅ Tipo: **{rotulo}** (Bruno)."))

    def test_permissao_com_donos_discord(self):
        mapa = {BRUNO: "bruno", DONO_BOT: "*"}
        casos = [  # (usuário, escolha, pode?)
            (BRUNO, "bruno", True), (BRUNO, "lucas", False), (BRUNO, "jellyfin", True),
            (LUCAS, "bruno", False), (LUCAS, "jellyfin", True), (DONO_BOT, "lucas", True),
        ]
        with mock.patch.object(B, "DONOS_DISCORD", mapa):
            for user, escolha, pode in casos:
                with self.subTest(user=user, escolha=escolha):
                    s = SessaoQbit(torrents=[TORRENT])
                    i = inter(f"dono:{HASH}:{escolha}", user=user)
                    rodar(novo_bot(s).on_interaction(i))
                    if pode:
                        self.assertEqual(i.response.enviadas, [])
                        self.assertIn("/torrents/addTags", s.caminhos())
                    else:
                        self.assertNotIn("/torrents/addTags", s.caminhos())
                        texto, kw = i.response.enviadas[0]
                        self.assertTrue(kw["ephemeral"])
                        if user == BRUNO:
                            self.assertEqual(texto, "❌ Você só pode escolher o seu PC (Bruno) ou o Jellyfin.")
                        else:
                            self.assertEqual(texto, "❌ Você só pode escolher o Jellyfin.")

    def test_dono_desconhecido(self):
        s = SessaoQbit(torrents=[TORRENT])
        i = inter(f"dono:{HASH}:carlos")
        with self.assertLogs("pedidos-torrent", "ERROR"):
            rodar(novo_bot(s).on_interaction(i))
        texto, kw = i.response.enviadas[0]
        self.assertIn("dono desconhecido: carlos", texto)
        self.assertTrue(kw["ephemeral"])
        self.assertNotIn("/torrents/addTags", s.caminhos())

    def test_erro_do_qbit_vira_mensagem_so_para_quem_clicou(self):
        s = SessaoQbit(torrents=[TORRENT], erros={"/torrents/addTags": (500, "erro interno")})
        i = inter(f"dono:{HASH}:bruno")
        with self.assertLogs("pedidos-torrent", "ERROR"):
            rodar(novo_bot(s).on_interaction(i))
        texto, kw = i.response.enviadas[0]
        self.assertIn("HTTP 500", texto)
        self.assertTrue(kw["ephemeral"])

    def test_erro_depois_de_responder_nao_responde_de_novo(self):
        s = SessaoQbit(erros={"/torrents/info": (502, "Bad Gateway")})
        i = inter(f"dono:{HASH}:bruno", feita=True)
        with self.assertLogs("pedidos-torrent", "ERROR"):
            rodar(novo_bot(s).on_interaction(i))
        self.assertEqual(i.response.enviadas, [])


class TestCicloDeVida(unittest.TestCase):
    def test_setup_e_close(self):
        b = B.Bot()
        rodar(b.setup_hook())
        self.assertEqual(b.sessao.kw["timeout"], {"total": 30})
        rodar(b.close())
        self.assertTrue(b.sessao.fechada)
        self.assertTrue(b.fechado)

    def test_on_ready_loga(self):
        with self.assertLogs("pedidos-torrent", "INFO") as cm:
            rodar(B.Bot().on_ready())
        self.assertIn(str(CANAL), cm.output[0])


if __name__ == "__main__":
    unittest.main()
