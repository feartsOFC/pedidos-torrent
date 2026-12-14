"""Testes do fluxo do worker (worker/torrent_destino.py): avisos, qBit, SSH, WoL, escolha do disco, Jellyfin e o
main() de ponta a ponta — sem rede, sem PC, sem qBit e sem Discord (subprocess, urlopen, socket e sleep falsos).

    python3 -m unittest discover -s tests -t .
"""
import datetime as dt
import json
import os
import subprocess
import tempfile
import time
import unittest
import warnings
from unittest import mock

from tests.test_worker import W, carregar_worker

HASH = "ab" * 20
PC = W.PCS["bruno"]


def cp(saida="", erro="", rc=0):
    return subprocess.CompletedProcess([], rc, saida, erro)


class ComLog(unittest.TestCase):
    """Troca o log do worker por uma lista (não imprime nem grava em arquivo)."""
    modulo = W

    def setUp(self):
        self.logs = []
        p = mock.patch.object(self.modulo, "log", self.logs.append)
        p.start()
        self.addCleanup(p.stop)


# ---------- log / avisar / qbit / ssh ----------
class TestLog(unittest.TestCase):
    def test_grava_no_arquivo_fora_do_teste(self):
        with mock.patch("builtins.print"):
            W.log("linha de teste")
        with open(W.LOG) as f:
            self.assertRegex(f.read().splitlines()[-1], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d pedidos-torrent: linha de teste$")

    def test_modo_teste_nao_grava(self):
        with mock.patch.object(W, "TESTE", True), mock.patch.object(W, "LOG", "/caminho/que/nao/existe.log"), \
                mock.patch("builtins.print") as pr:
            W.log("só na tela")
        self.assertIn("só na tela", pr.call_args.args[0])


class TestAvisar(ComLog):
    def test_chama_avisar_py_com_hash_e_texto(self):
        with mock.patch.dict(W.CFG, {"avisar": ["docker", "exec", "bot", "python3", "avisar.py"]}), \
                mock.patch.object(W.subprocess, "run", return_value=cp()) as run:
            W.avisar(HASH, "✅ pronto")
            W.avisar(HASH, "qual?", perguntar_tipo=True)
        self.assertEqual(run.call_args_list[0].args[0], ["docker", "exec", "bot", "python3", "avisar.py", HASH, "✅ pronto"])
        self.assertEqual(run.call_args_list[1].args[0][-1], "--perguntar-tipo")
        self.assertEqual(run.call_args_list[0].kwargs["timeout"], 60)
        self.assertEqual(self.logs, [])

    def test_falha_vai_pro_log(self):
        with mock.patch.dict(W.CFG, {"avisar": ["avisar"]}), \
                mock.patch.object(W.subprocess, "run", return_value=cp(erro="Traceback...\nHTTP 401 Unauthorized", rc=1)):
            W.avisar(HASH, "texto")
        self.assertEqual(self.logs, ["aviso não enviado (Traceback...\nHTTP 401 Unauthorized): texto"])

    def test_modo_teste_so_imprime(self):
        with mock.patch.object(W, "TESTE", True), mock.patch.object(W.subprocess, "run") as run, \
                mock.patch("builtins.print") as pr:
            W.avisar(HASH, "olá")
        run.assert_not_called()
        pr.assert_called_once_with("  [discord]", "olá")


class TestQbitWorker(unittest.TestCase):
    def test_get_e_post(self):
        pedidos = []

        def urlopen(req, timeout):
            pedidos.append((req.full_url, req.data, timeout))
            return mock.Mock(read=lambda: b"[]")
        with mock.patch.object(W.urllib.request, "urlopen", urlopen):
            self.assertEqual(W.qbit("/torrents/info?tag=discord"), b"[]")
            W.qbit("/torrents/delete", {"hashes": HASH, "deleteFiles": "true"})
        self.assertEqual(pedidos[0], ("http://127.0.0.1:9/api/v2/torrents/info?tag=discord", None, 30))
        self.assertEqual(pedidos[1][1], f"hashes={HASH}&deleteFiles=true".encode())

    def test_erro_http_sobe(self):
        import urllib.error
        erro = urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
        with mock.patch.object(W.urllib.request, "urlopen", side_effect=erro):
            with self.assertRaises(urllib.error.HTTPError):
                W.qbit("/torrents/info")


class TestSsh(unittest.TestCase):
    def test_comando_basico(self):
        with mock.patch.dict(W.CFG, {"ssh": {}}), mock.patch.object(W.subprocess, "run", return_value=cp()) as run:
            W.ssh(PC, "quser", timeout=60)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "ssh")
        self.assertIn("BatchMode=yes", cmd)
        self.assertEqual(cmd[-2:], ["x@127.0.0.1", "quser"])
        self.assertNotIn("-i", cmd)
        self.assertEqual(run.call_args.kwargs["timeout"], 60)

    def test_via_chave_e_known_hosts(self):
        s = {"via": ["lxc-attach", "-n", "201", "--"], "chave": "/chave/falsa", "known_hosts": "/kh/falso"}
        with mock.patch.dict(W.CFG, {"ssh": s}), mock.patch.object(W.subprocess, "run", return_value=cp()) as run:
            W.ssh(PC, "dir", entrada="ENTRADA")
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:5], ["lxc-attach", "-n", "201", "--", "ssh"])
        self.assertEqual(cmd[cmd.index("-i") + 1], "/chave/falsa")
        self.assertIn("UserKnownHostsFile=/kh/falso", cmd)
        self.assertEqual(run.call_args.kwargs["stdin"], "ENTRADA")


class TestLeitorTar(unittest.TestCase):
    def test_sem_modo_copia_so_nice(self):
        self.assertEqual(W.leitor_tar(["tar", "-cf", "-"], "x"), ["nice", "-n", "10", "tar", "-cf", "-"])

    def test_com_modo_copia(self):
        mc = mock.Mock()
        mc.comando.side_effect = lambda c: ["limitado"] + c
        with mock.patch.object(W, "MODO_COPIA", mc):
            self.assertEqual(W.leitor_tar(["tar"], "torrentbot"), ["limitado", "nice", "-n", "10", "tar"])
        mc.inicio.assert_called_once_with("torrentbot")

    def test_modo_copia_ignorado_no_teste(self):
        mc = mock.Mock()
        with mock.patch.object(W, "MODO_COPIA", mc), mock.patch.object(W, "TESTE", True):
            self.assertEqual(W.leitor_tar(["tar"], "x"), ["nice", "-n", "10", "tar"])
        mc.inicio.assert_not_called()


# ---------- PC: online, WoL, disco ----------
class TestOnlineEAcordar(unittest.TestCase):
    def test_online(self):
        with mock.patch.object(W, "ps", return_value=cp("aviso qualquer\nok\r\n")):
            self.assertTrue(W.online(PC))
        with mock.patch.object(W, "ps", return_value=cp("", "ssh: connect timed out", 255)):
            self.assertFalse(W.online(PC))
        with mock.patch.object(W, "ps", side_effect=subprocess.TimeoutExpired("ssh", 300)):
            self.assertFalse(W.online(PC))

    def _socket(self):
        enviados = []
        sock = mock.Mock()
        sock.sendto.side_effect = lambda pacote, destino: enviados.append((pacote, destino))
        return enviados, mock.patch.object(W.socket, "socket", return_value=sock), sock

    def test_pacote_magico_e_espera(self):
        enviados, p_sock, sock = self._socket()
        pc = dict(PC, mac=":".join("AA BB CC DD EE 01".split()))  # MAC fictício (montado: o checar-segredos barra MAC literal)
        with p_sock, mock.patch.dict(W.CFG, {"broadcast": "192.168.1.255"}), \
                mock.patch.object(W.time, "sleep") as dorme, mock.patch.object(W, "online", side_effect=[False, True]):
            self.assertTrue(W.acordar(pc))
        self.assertEqual(len(enviados), 3)
        pacote, destino = enviados[0]
        self.assertEqual(destino, ("192.168.1.255", 9))
        self.assertEqual(pacote, b"\xff" * 6 + bytes.fromhex("AABBCCDDEE01") * 16)
        self.assertEqual(len(pacote), 102)
        sock.setsockopt.assert_called_once_with(W.socket.SOL_SOCKET, W.socket.SO_BROADCAST, 1)
        self.assertEqual([c.args[0] for c in dorme.call_args_list], [8, 8, 30])

    def test_mac_com_hifen_e_broadcast_padrao(self):
        enviados, p_sock, _ = self._socket()
        with p_sock, mock.patch.object(W.time, "sleep"), mock.patch.object(W, "online", return_value=True):
            W.acordar(dict(PC, mac="aa-bb-cc-dd-ee-02"))
        self.assertEqual(enviados[0][1], ("255.255.255.255", 9))
        self.assertEqual(enviados[0][0][6:12], bytes.fromhex("aabbccddee02"))

    def test_nao_ligou(self):
        _, p_sock, _ = self._socket()
        with p_sock, mock.patch.object(W.time, "sleep") as dorme, mock.patch.object(W, "online", return_value=False) as on:
            self.assertFalse(W.acordar(dict(PC, mac="aa-bb-cc-dd-ee-03")))
        self.assertEqual(on.call_count, 40)
        self.assertEqual(dorme.call_count, 40)


VOLUMES = "C|50000000000\r\nD|900000000000\r\nlixo\r\nE|20000000000\r\n"


class TestEscolherDestino(unittest.TestCase):
    def test_disco_com_mais_espaco(self):
        with mock.patch.object(W, "ps", return_value=cp(VOLUMES)):
            self.assertEqual(W.escolher_destino(PC, 5e9), "D:/torrents")

    def test_destino_fixo(self):
        with mock.patch.object(W, "ps", return_value=cp(VOLUMES)):
            self.assertEqual(W.escolher_destino(dict(PC, destino="C:/Meus Downloads"), 5e9), "C:/Meus Downloads")

    def test_destino_fixo_em_disco_que_nao_existe(self):
        with mock.patch.object(W, "ps", return_value=cp(VOLUMES)):
            with self.assertRaisesRegex(RuntimeError, "disco F: não encontrado no PC Bruno"):
                W.escolher_destino(dict(PC, destino="F:/x"), 1)

    def test_sem_espaco_respeita_folga(self):
        with mock.patch.object(W, "ps", return_value=cp(VOLUMES)):
            with self.assertRaisesRegex(RuntimeError, r"sem espaço no D: do PC Bruno \(900 GB livres, precisa 895.0 GB"):
                W.escolher_destino(PC, 895e9)   # sobraria 5 GB < folga de 10 GB
            with self.assertRaisesRegex(RuntimeError, "sem espaço no E:"):
                W.escolher_destino(dict(PC, destino="E:/t"), 15e9)

    def test_sem_volumes(self):
        with mock.patch.object(W, "ps", return_value=cp("", "Acesso negado", 1)):
            with self.assertRaisesRegex(RuntimeError, "não consegui listar os discos do PC Bruno: Acesso negado"):
                W.escolher_destino(PC, 1)


# ---------- cópia: ramos que faltavam ----------
class TestCopiaRamos(ComLog):
    def setUp(self):
        super().setUp()
        self.base = tempfile.mkdtemp(prefix="pedidos-base-")
        with open(f"{self.base}/filme.mkv", "wb") as f:
            f.write(b"y" * 7)

    def test_arquivo_unico_ja_no_pc_nao_copia(self):
        t = {"content_path": "/qbit/filme.mkv", "save_path": "/qbit"}
        hashes = []
        with mock.patch.object(W, "remotos", return_value={"filme.mkv": 7}), \
                mock.patch.object(W.subprocess, "Popen") as popen, \
                mock.patch.object(W, "conferir_hash", side_effect=lambda *a: hashes.append(a)):
            self.assertEqual(W.copiar(PC, t, self.base, "D:/torrents"), 1)
        popen.assert_not_called()
        self.assertEqual(hashes, [])  # já estava lá: retorna antes da conferência

    def test_tres_rodadas_com_erro_e_desiste(self):
        t = {"content_path": "/qbit/filme.mkv", "save_path": "/qbit"}

        class Leitor:
            def __init__(self, *a, **kw):
                self.stdout = mock.Mock()
                self.returncode = 2

            def wait(self):
                return 2
        with mock.patch.object(W, "remotos", return_value={"filme.mkv": 3}), \
                mock.patch.object(W.subprocess, "Popen", Leitor), \
                mock.patch.object(W, "ssh", return_value=cp(erro="disco cheio", rc=1)), \
                mock.patch.object(W.time, "sleep") as dorme:
            with self.assertRaisesRegex(RuntimeError, r"1 arquivo\(s\) não conferem no PC \(ex.: filme.mkv\)"):
                W.copiar(PC, t, self.base, "D:/torrents")
        self.assertEqual(dorme.call_count, 3)
        self.assertEqual(self.logs[0], "erro copiando filme.mkv: tar 2, ssh 1 disco cheio")

    def test_chega_certo_so_depois_da_ultima_rodada(self):
        t = {"content_path": "/qbit/filme.mkv", "save_path": "/qbit"}
        respostas = iter([{}, {}, {}, {"filme.mkv": 7}])   # 3 rodadas "faltando", confere certo no fim
        hashes = []

        class Leitor:
            def __init__(self, *a, **kw):
                self.stdout, self.returncode = mock.Mock(), 0

            def wait(self):
                return 0
        with mock.patch.object(W, "remotos", lambda *a: next(respostas)), \
                mock.patch.object(W.subprocess, "Popen", Leitor), mock.patch.object(W, "ssh", return_value=cp()), \
                mock.patch.object(W, "conferir_hash", side_effect=lambda *a: hashes.append(a[3])):
            self.assertEqual(W.copiar(PC, t, self.base, "D:/torrents"), 1)
        self.assertEqual(hashes, [[("filme.mkv", 7)]])      # SHA-256 conferido mesmo no caminho das 3 rodadas
        self.assertEqual(self.logs, [])

    def test_conferir_hash_servidor_falha(self):
        with mock.patch.object(W.subprocess, "run", return_value=cp(erro="sha256sum: Permission denied", rc=1)):
            with self.assertRaisesRegex(RuntimeError, "sha256 no servidor falhou: sha256sum: Permission denied"):
                W.conferir_hash(PC, self.base, "D:/t", [("filme.mkv", 7)])

    def test_conferir_hash_pc_sem_resposta(self):
        sha = "a" * 64
        scripts = []

        def ps(pc, s, timeout=300):
            scripts.append((s, timeout))
            return cp("")
        with mock.patch.object(W.subprocess, "run", return_value=cp(f"{sha}  /x\n")), mock.patch.object(W, "ps", ps):
            with self.assertRaisesRegex(RuntimeError, "SHA-256 não confere"):
                W.conferir_hash(PC, self.base, "D:/t", [("filme.mkv", 30e9)])
        self.assertEqual(scripts[0][1], 1500)  # 30 GB / 20 MB/s
        self.assertTrue(scripts[1][0].startswith("Remove-Item"))

    def test_remotos_erro(self):
        with mock.patch.object(W, "ps", return_value=cp(erro="Acesso negado ao caminho", rc=1)):
            with self.assertRaisesRegex(RuntimeError, "Acesso negado ao caminho"):
                W.remotos(PC, "D:/torrents", "Filme")


class TestFeriadoDesligado(unittest.TestCase):
    def test_config_sem_feriados(self):
        with mock.patch.dict(W.CFG, {"feriados_brasil": False}):
            self.assertFalse(W.feriado(dt.date(2026, 12, 25)))


# ---------- mídia (Jellyfin) ----------
class TestMidia(unittest.TestCase):
    def test_local(self):
        with mock.patch.object(W, "MIDIA", {}):
            self.assertEqual(W.executar_midia(["python3"]), ["python3"])
            self.assertEqual(W.raiz_midia(), "")

    def test_em_ct(self):
        with mock.patch.object(W, "MIDIA", {"ct": 206}), \
                mock.patch.object(W.subprocess, "check_output", return_value="12345\n") as co:
            self.assertEqual(W.executar_midia(["python3", "-c", "x"]), ["lxc-attach", "-n", "206", "--clear-env", "--", "python3", "-c", "x"])
            self.assertEqual(W.raiz_midia(), "/proc/12345/root")
        self.assertEqual(co.call_args.args[0], ["lxc-info", "-n", "206", "-p", "-H"])

    def test_script_jelly_compila(self):
        compile(W.JELLY, "JELLY", "exec")


class TestJellyfin(unittest.TestCase):
    ARR = {"radarr": {"url": "http://192.168.1.60:7878", "config_xml": "/x.xml", "perfil": 1, "raiz": "/filmes"},
           "sonarr": {"url": "http://192.168.1.60:8989", "config_xml": "/y.xml", "perfil": 1, "raiz": "/series"}}

    def setUp(self):
        for alvo, valor in ((W, "ARR"), (W, "MIDIA")):
            p = mock.patch.object(alvo, valor, self.ARR if valor == "ARR" else {"ct": 206, "qbit_url_local": "http://127.0.0.1:8080/api/v2"})
            p.start()
            self.addCleanup(p.stop)

    def test_ok(self):
        saida = 'log qualquer\n{"ok": true, "tipo": "filme", "titulo": "Filme X (2024)"}\n'
        with mock.patch.object(W.subprocess, "run", return_value=cp(saida)) as run:
            r = W.jellyfin({"hash": HASH}, "auto")
        self.assertEqual(r, {"ok": True, "tipo": "filme", "titulo": "Filme X (2024)"})
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:6], ["lxc-attach", "-n", "206", "--clear-env", "--", "python3"])
        self.assertEqual(cmd[6], "-c")
        self.assertEqual(cmd[8:10], [HASH, "auto"])
        cfg = json.loads(cmd[10])
        self.assertEqual(cfg["qbit_url"], "http://127.0.0.1:8080/api/v2")
        self.assertEqual(cfg["grupo"], "media")
        self.assertEqual(run.call_args.kwargs["timeout"], 900)

    def test_timeout(self):
        with mock.patch.object(W.subprocess, "run", side_effect=subprocess.TimeoutExpired("pct", 900)):
            self.assertEqual(W.jellyfin({"hash": HASH}, "filme"), {"erro": "Radarr/Sonarr não terminaram a importação em 15 min"})

    def test_saida_invalida_vira_erro(self):
        with mock.patch.object(W.subprocess, "run", return_value=cp("", "Traceback: KeyError 'radarr'", 1)):
            self.assertEqual(W.jellyfin({"hash": HASH}, "serie"), {"erro": "Traceback: KeyError 'radarr'"})
        with mock.patch.object(W.subprocess, "run", return_value=cp("não é json")):
            self.assertEqual(W.jellyfin({"hash": HASH}, "serie"), {"erro": "não é json"})


# ---------- main() de ponta a ponta ----------
def torrent(nome, dono=None, extra_tags=(), progresso=1, estado="uploading", h=None, concluido=None, tamanho=4e9):
    tags = ["discord"] + ([f"dono-{dono}"] if dono else []) + list(extra_tags)
    return {"hash": h or (nome.encode().hex() * 40)[:40], "name": nome, "tags": ", ".join(tags), "progress": progresso,
            "state": estado, "size": tamanho, "save_path": "/data/torrents/", "content_path": f"/data/torrents/{nome}",
            "completion_on": concluido if concluido is not None else time.time()}


class Rodada:
    """Roda o main() com qBit, avisos, Jellyfin e PCs falsos. Devolve avisos, pedidos ao qBit e o estado gravado."""

    def __init__(self, w, torrents, estado=None, jellyfin=None, online=True, acordar=True, copiar=None,
                 bloqueado=None, escolher=None):
        self.w, self.torrents = w, torrents
        self.avisos, self.qbit, self.desligados, self.copias, self.jelly = [], [], [], [], []
        if estado is not None:
            w.gravar_estado(estado)
        elif os.path.exists(w.ESTADO):
            os.remove(w.ESTADO)
        self.p = [
            mock.patch.object(w, "qbit", self._qbit),
            mock.patch.object(w, "avisar", lambda h, t, perguntar_tipo=False: self.avisos.append((h, t, perguntar_tipo))),
            mock.patch.object(w, "jellyfin", lambda t, tipo: (self.jelly.append(tipo), (jellyfin or {}).get(t["hash"], {"erro": "x"}))[1]),
            mock.patch.object(w, "online", lambda pc: online),
            mock.patch.object(w, "acordar", lambda pc: acordar),
            mock.patch.object(w, "desligar", lambda pc: self.desligados.append(pc["nome"])),
            mock.patch.object(w, "escolher_destino", escolher or (lambda pc, tam: "D:/torrents")),
            mock.patch.object(w, "copiar", copiar or (lambda pc, t, base, dest: (self.copias.append((t["name"], base, dest)), 2)[1])),
            mock.patch.object(w, "bloqueado", lambda d: bloqueado),
            mock.patch.object(w, "raiz_midia", lambda: "/proc/1/root"),
            mock.patch.object(w, "log", lambda m: None),
        ]

    def _qbit(self, caminho, dados=None):
        self.qbit.append((caminho, dados))
        if caminho.startswith("/torrents/info"):
            return json.dumps(self.torrents).encode()
        return b""

    def rodar(self):
        for p in self.p:
            p.start()
        try:
            self.w.main()
        finally:
            for p in reversed(self.p):
                p.stop()
        return self

    def estado(self):
        with open(self.w.ESTADO) as f:
            return json.load(f)

    def textos(self):
        return [a[1] for a in self.avisos]

    def apagados(self):
        return [d["hashes"] for c, d in self.qbit if c == "/torrents/delete"]


class SemAvisoDeArquivo(unittest.TestCase):
    """O worker lê config/estado com json.load(open(...)) sem with: o CPython fecha na hora, mas o unittest mostra
    ResourceWarning. Silenciado só nestes testes (não muda o comportamento)."""

    def setUp(self):
        self.enterContext(warnings.catch_warnings())
        warnings.simplefilter("ignore", ResourceWarning)


class TestMain(SemAvisoDeArquivo):
    def test_incompleto_e_checando_sao_ignorados(self):
        ts = [torrent("A", "bruno", progresso=0.5), torrent("B", "bruno", estado="checkingUP"),
              torrent("C", "bruno", estado="missingFiles")]
        r = Rodada(W, ts).rodar()
        self.assertEqual(r.avisos, [])
        self.assertEqual(r.copias, [])
        self.assertEqual(r.qbit, [("/torrents/info?tag=discord", None)])

    def test_concluido_sem_dono_avisa_uma_vez(self):
        velho = torrent("Velho", concluido=time.time() - 7 * 3600)
        novo = torrent("Novo")
        r = Rodada(W, [velho, novo]).rodar()
        self.assertEqual(len(r.avisos), 3)
        self.assertIn("✅ Download concluído: **Velho** (4.0 GB).", r.textos())
        self.assertIn("⏳ **Velho** terminou há mais de 6 h e ninguém escolheu o dono — continua no servidor.", r.textos())
        est = r.estado()
        self.assertEqual(set(est), {velho["hash"], novo["hash"]})
        r2 = Rodada(W, [velho, novo], estado=est).rodar()   # 5 min depois: nada repetido
        self.assertEqual(r2.avisos, [])

    def test_copia_para_pc_desligado(self):
        t = torrent("Jogo", "bruno")
        r = Rodada(W, [t], online=False).rodar()
        self.assertEqual(r.copias, [("Jogo", "/proc/1/root/data/torrents", "D:/torrents")])
        self.assertEqual(r.apagados(), [t["hash"]])
        self.assertEqual(r.desligados, ["PC Bruno"])        # foi o worker que ligou → desliga
        self.assertTrue(any(x.startswith("📤 Copiando **Jogo** para o PC Bruno em `D:\\torrents`") for x in r.textos()))
        self.assertTrue(any("💾 **Jogo** está no PC Bruno" in x and "2 arquivo(s)" in x for x in r.textos()))
        self.assertEqual(r.estado(), {})                    # terminou: esquece o hash

    def test_pc_ja_ligado_nao_desliga(self):
        r = Rodada(W, [torrent("Jogo", "bruno")], online=True).rodar()
        self.assertEqual(len(r.copias), 1)
        self.assertEqual(r.desligados, [])

    def test_wol_falha(self):
        t = torrent("Jogo", "bruno")
        r = Rodada(W, [t], online=False, acordar=False).rodar()
        self.assertEqual(r.copias, [])
        self.assertEqual(r.apagados(), [])
        self.assertTrue(any("❌ Não consegui copiar **Jogo** para o PC Bruno: o PC Bruno não ligou pelo WoL em 6 min" in x
                            for x in r.textos()))
        self.assertIn("erro_pc", r.estado()[t["hash"]])

    def test_erro_na_copia_para_a_fila_do_pc_e_desliga(self):
        a, b = torrent("A", "bruno"), torrent("B", "bruno")

        def copiar(pc, t, base, dest):
            raise RuntimeError("1 arquivo(s) não conferem")
        r = Rodada(W, [a, b], online=False, copiar=copiar).rodar()
        erros = [x for x in r.textos() if x.startswith("❌")]
        self.assertEqual(len(erros), 1)                     # o B nem é tentado (break)
        self.assertIn("**A**", erros[0])
        self.assertEqual(r.desligados, ["PC Bruno"])
        r2 = Rodada(W, [a, b], estado=r.estado(), online=False, copiar=copiar).rodar()
        self.assertFalse(any(x.startswith("❌") for x in r2.textos()))   # não repete o aviso

    def test_faixa_bloqueada_espera(self):
        t = torrent("Jogo", "bruno")
        r = Rodada(W, [t], bloqueado="ponta (18:00–21:00)").rodar()
        self.assertEqual(r.copias, [])
        self.assertIn("🕔 **Jogo** vai para o PC Bruno depois do ponta (18:00–21:00).", r.textos())
        r2 = Rodada(W, [t], estado=r.estado(), bloqueado="ponta (18:00–21:00)").rodar()
        self.assertEqual(r2.avisos, [])

    def test_dono_sem_pc_configurado_fica(self):
        r = Rodada(W, [torrent("X", "lucas")]).rodar()
        self.assertEqual(r.copias, [])
        self.assertEqual(r.apagados(), [])

    def test_estado_esquece_torrents_que_sumiram(self):
        t = torrent("Fica")
        r = Rodada(W, [t], estado={"c" * 40: {"concluido": 1}, t["hash"]: {"concluido": 1}}).rodar()
        self.assertEqual(set(r.estado()), {t["hash"]})

    def test_estado_corrompido_recomeca(self):
        r = Rodada(W, [torrent("Z")])
        with open(W.ESTADO, "w") as f:
            f.write('{"pela met')
        r.rodar()
        self.assertEqual(len(r.avisos), 1)                  # avisa o concluído de novo, mas não quebra
        self.assertIn(torrent("Z")["hash"], r.estado())

    def test_modo_teste_nao_mexe_em_nada(self):
        with mock.patch.object(W, "TESTE", True):
            r = Rodada(W, [torrent("Jogo", "bruno")], estado={"x": {}}, online=False).rodar()
        self.assertEqual(r.copias, [])
        self.assertEqual(r.desligados, [])
        self.assertEqual(r.estado(), {"x": {}})            # não gravou


class TestMainJellyfin(SemAvisoDeArquivo):
    @classmethod
    def setUpClass(cls):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            cls.W = carregar_worker({"arr": TestJellyfin.ARR, "midia": {"ct": 206}})

    def test_ok_importa_e_apaga(self):
        t = torrent("Serie.S01", "jellyfin", ["jellyfin-serie"])
        r = Rodada(self.W, [t], jellyfin={t["hash"]: {"ok": True, "tipo": "serie", "titulo": "Série Y", "importados": 8}}).rodar()
        self.assertEqual(r.jelly, ["serie"])
        self.assertEqual(r.apagados(), [t["hash"]])
        self.assertIn("🍿 **Série Y** já está no Jellyfin (8 episódio(s)). Pode assistir (o Jellyfin atualiza em ~1 min).",
                      r.textos())
        self.assertEqual(r.estado(), {})

    def test_filme_sem_contagem_de_episodios(self):
        t = torrent("Filme.2024", "jellyfin", ["jellyfin-filme"])
        r = Rodada(self.W, [t], jellyfin={t["hash"]: {"ok": True, "tipo": "filme", "titulo": "Filme (2024)"}}).rodar()
        self.assertEqual(r.jelly, ["filme"])
        self.assertIn("🍿 **Filme (2024)** já está no Jellyfin. Pode assistir (o Jellyfin atualiza em ~1 min).", r.textos())

    def test_duvida_pergunta_uma_vez(self):
        t = torrent("Coisa", "jellyfin")
        r = Rodada(self.W, [t], jellyfin={t["hash"]: {"duvida": True}}).rodar()
        self.assertEqual(r.jelly, ["auto"])
        pergunta = [a for a in r.avisos if a[2]]
        self.assertEqual(len(pergunta), 1)
        self.assertIn("filme ou série", pergunta[0][1])
        self.assertIn("perguntou", r.estado()[t["hash"]])
        r2 = Rodada(self.W, [t], estado=r.estado(), jellyfin={t["hash"]: {"duvida": True}}).rodar()
        self.assertEqual(r2.jelly, [])                      # espera a resposta (botão) sem chamar o Radarr/Sonarr

    def test_resposta_do_botao_destrava(self):
        t = torrent("Coisa", "jellyfin", ["jellyfin-filme"])
        r = Rodada(self.W, [t], estado={t["hash"]: {"concluido": 1, "perguntou": 1}},
                   jellyfin={t["hash"]: {"ok": True, "tipo": "filme", "titulo": "Coisa (2020)"}}).rodar()
        self.assertEqual(r.jelly, ["filme"])

    def test_erro_avisa_uma_vez_e_mantem(self):
        t = torrent("Ruim", "jellyfin", ["jellyfin-filme"])
        r = Rodada(self.W, [t], jellyfin={t["hash"]: {"erro": "nenhum arquivo de vídeo importável"}}).rodar()
        erros = [x for x in r.textos() if x.startswith("❌")]
        self.assertEqual(len(erros), 1)
        self.assertIn('"erro": "nenhum arquivo de vídeo importável"', erros[0])
        self.assertEqual(r.apagados(), [])
        r2 = Rodada(self.W, [t], estado=r.estado(), jellyfin={t["hash"]: {"erro": "de novo"}}).rodar()
        self.assertEqual(r2.jelly, ["filme"])               # tenta de novo...
        self.assertEqual(r2.avisos, [])                     # ...sem avisar de novo

    def test_modo_teste_nao_importa(self):
        with mock.patch.object(self.W, "TESTE", True):
            r = Rodada(self.W, [torrent("F", "jellyfin", ["jellyfin-filme"])]).rodar()
        self.assertEqual(r.jelly, [])

    def test_modo_copia_limpa_no_inicio(self):
        mc = mock.Mock()
        with mock.patch.object(self.W, "MODO_COPIA", mc):
            Rodada(self.W, []).rodar()
        mc.limpar.assert_called_once_with()


class TestMainQbitForaEEstado(SemAvisoDeArquivo):
    """v1.2.4: qBit fora do ar vira uma linha no log (sem traceback); estado sem mudança não é regravado."""

    def test_qbit_fora_do_ar_sai_sem_traceback(self):
        import urllib.error
        logs = []
        def fora(caminho, dados=None):
            raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))
        with mock.patch.object(W, "qbit", fora), mock.patch.object(W, "log", logs.append), \
                mock.patch.object(W, "gravar_estado") as grava:
            W.main()
        self.assertEqual(len(logs), 1)
        self.assertIn("qBittorrent fora do ar", logs[0])
        grava.assert_not_called()

    def test_qbit_com_json_invalido_sai_sem_traceback(self):
        logs = []
        with mock.patch.object(W, "qbit", lambda c, d=None: b"<html>"), mock.patch.object(W, "log", logs.append):
            W.main()
        self.assertIn("qBittorrent fora do ar", logs[0])

    def test_estado_sem_mudanca_nao_regrava(self):
        Rodada(W, []).rodar()                                # arquivo nao existia -> grava {}
        self.assertEqual(json.load(open(W.ESTADO)), {})
        r = Rodada(W, [], estado={})                         # mesma coisa de novo -> nao grava
        with mock.patch.object(W, "gravar_estado") as grava:
            r.rodar()
        grava.assert_not_called()

    def test_estado_que_muda_e_gravado(self):
        t = torrent("Novo")
        r = Rodada(W, [t], estado={})
        with mock.patch.object(W, "gravar_estado", wraps=W.gravar_estado) as grava:
            r.rodar()
        grava.assert_called_once()
        self.assertIn("concluido", r.estado()[t["hash"]])

    def test_torrent_que_sumiu_limpa_o_estado(self):
        r = Rodada(W, [], estado={"sumiu": {"concluido": 1}})
        r.rodar()
        self.assertEqual(r.estado(), {})


if __name__ == "__main__":
    unittest.main()
