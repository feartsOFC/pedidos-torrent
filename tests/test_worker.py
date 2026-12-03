"""Testes do worker (worker/torrent_destino.py) — rodam sem rede, sem PC e sem qBit.

    python3 -m unittest discover -s tests -t .

Cobrem o que já deu problema ou daria: nome com apóstrofo no PowerShell, PC desligado com alguém usando,
estado truncado, destino com espaço, SHA-256 que não confere, feriados móveis e faixas bloqueadas.
"""
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def carregar_worker(cfg_extra=None):
    tmp = tempfile.mkdtemp(prefix="pedidos-teste-")
    cfg = {"qbit_url": "http://127.0.0.1:9/api/v2", "log": f"{tmp}/worker.log", "estado": f"{tmp}/estado.json",
           "pcs": {"bruno": {"nome": "PC Bruno", "ip": "127.0.0.1", "usuario": "x"}},
           "bloqueios": [{"inicio": "18:00", "fim": "21:00", "nome": "ponta", "so_dias_uteis": True},
                         {"inicio": "02:30", "fim": "04:00", "nome": "backup"}]}
    cfg.update(cfg_extra or {})
    with open(f"{tmp}/config.json", "w") as f:
        json.dump(cfg, f)
    with mock.patch.dict(os.environ, {"PEDIDOS_TORRENT_CONFIG": f"{tmp}/config.json"}):
        spec = importlib.util.spec_from_file_location("torrent_destino_teste", f"{RAIZ}/worker/torrent_destino.py")
        m = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "argv", ["teste"]):
            spec.loader.exec_module(m)
    m.MODO_COPIA = None  # nunca mexe no modo cópia de verdade
    m._tmp = tmp
    return m


W = carregar_worker()


def aspas_simples_fecham(trecho):
    """Simula o tokenizador do PowerShell para '...': True se a string começa e termina no mesmo literal
    (todo ' interno está dobrado), ou seja, o nome não consegue "sair" das aspas."""
    assert trecho.startswith("'")
    i, n = 1, len(trecho)
    while i < n:
        if trecho[i] == "'":
            if i + 1 < n and trecho[i + 1] == "'":
                i += 2
                continue
            return i == n - 1
        i += 1
    return False


class TestPowerShell(unittest.TestCase):
    def test_lit_dobra_apostrofo(self):
        self.assertEqual(W.lit("Assassin's Creed"), "Assassin''s Creed")

    def test_lit_nao_deixa_sair_das_aspas(self):
        for nome in ["Assassin's Creed", "x'; Remove-Item C:\\ -Recurse; '", "'''", "a'b'c", "normal", ""]:
            with self.subTest(nome=nome):
                self.assertTrue(aspas_simples_fecham(f"'{W.lit(nome)}'"))

    def test_remotos_monta_comando_com_lit(self):
        chamadas = []

        def ps(pc, script, timeout=300):
            chamadas.append(script)
            return subprocess.CompletedProcess([], 0, "jogo/a.bin|10\n", "")
        with mock.patch.object(W, "ps", ps):
            r = W.remotos(W.PCS["bruno"], "F:/torrents", "Assassin's Creed")
        self.assertEqual(r, {"jogo/a.bin": 10})
        self.assertIn("'F:/torrents/Assassin''s Creed'", chamadas[0])
        self.assertNotIn("Assassin's", chamadas[0])

    def test_ps_codifica_em_utf16(self):
        import base64
        visto = {}
        with mock.patch.object(W, "ssh", lambda pc, cmd, **kw: visto.setdefault("cmd", cmd)):
            W.ps(W.PCS["bruno"], "'olá'")
        enc = visto["cmd"].rsplit(" ", 1)[1]
        self.assertIn("'olá'", base64.b64decode(enc).decode("utf-16-le"))


QUSER_EN = """ USERNAME              SESSIONNAME        ID  STATE   IDLE TIME  LOGON TIME
>bruno                 console             1  Active      none   02/12/2026 08:00"""
QUSER_PT_OCIOSO = """ NOME DE USUÁRIO       NOME DA SESSÃO     ID  ESTADO  TEMPO OCIOSO  TEMPO DE LOGON
>bruno                 console             1  Ativo        1:05  02/12/2026 08:00"""
QUSER_DESCONECTADO = """ USERNAME              SESSIONNAME        ID  STATE   IDLE TIME  LOGON TIME
 bruno                                     2  Disc          3:00  02/12/2026 08:00"""


class TestEmUso(unittest.TestCase):
    def test_ocioso_min(self):
        casos = {"none": 0, "nenhum": 0, ".": 0, "5": 5, "1:05": 65, "2+03:00": 2 * 1440 + 180, "xx": None}
        for t, esperado in casos.items():
            with self.subTest(t=t):
                self.assertEqual(W.ocioso_min(t), esperado)

    def test_em_uso(self):
        self.assertTrue(W.em_uso(QUSER_EN))
        self.assertFalse(W.em_uso(QUSER_PT_OCIOSO))           # 65 min parado
        self.assertTrue(W.em_uso(QUSER_PT_OCIOSO, limite_min=90))
        self.assertFalse(W.em_uso(QUSER_DESCONECTADO))
        self.assertFalse(W.em_uso(""))

    def _ssh(self, quser, falhar=False):
        feitos = []

        def ssh(pc, comando, **kw):
            if falhar:
                raise subprocess.TimeoutExpired(comando, 60)
            feitos.append(comando)
            return subprocess.CompletedProcess([], 0, quser if comando == "quser" else "", "")
        return feitos, ssh

    def test_desligar_respeita_quem_usa(self):
        feitos, ssh = self._ssh(QUSER_EN)
        with mock.patch.object(W, "ssh", ssh):
            self.assertFalse(W.desligar(W.PCS["bruno"]))
        self.assertEqual(feitos, ["quser"])

    def test_desligar_pc_parado(self):
        feitos, ssh = self._ssh(QUSER_PT_OCIOSO)
        with mock.patch.object(W, "ssh", ssh):
            self.assertTrue(W.desligar(W.PCS["bruno"]))
        self.assertTrue(any(c.startswith("shutdown.exe /s") for c in feitos))

    def test_desligar_nunca_levanta(self):
        _, ssh = self._ssh("", falhar=True)
        with mock.patch.object(W, "ssh", ssh):
            self.assertFalse(W.desligar(W.PCS["bruno"]))


class TestEstado(unittest.TestCase):
    def test_gravar_estado_atomico(self):
        W.gravar_estado({"abc": {"pc": "bruno"}})
        self.assertEqual(json.load(open(W.ESTADO)), {"abc": {"pc": "bruno"}})
        self.assertFalse(os.path.exists(W.ESTADO + ".tmp"))

    def test_sem_json_dump_direto_no_estado(self):
        fonte = open(f"{RAIZ}/worker/torrent_destino.py").read()
        self.assertNotRegex(fonte, r"json\.dump\([^)]*open\(ESTADO")


class FakePopen:
    def __init__(self, *a, **kw):
        self.stdout = mock.Mock()
        self.returncode = 0

    def wait(self):
        return 0


class TestCopia(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="pedidos-base-")
        os.makedirs(f"{self.base}/Meu Jogo")
        with open(f"{self.base}/Meu Jogo/a.bin", "wb") as f:
            f.write(b"x" * 10)

    def test_destino_com_espaco_vai_entre_aspas(self):
        comandos, rodada = [], {"n": 0}

        def remotos(pc, destino, topo):
            rodada["n"] += 1
            return {} if rodada["n"] == 1 else {"Meu Jogo/a.bin": 10}

        def ssh(pc, comando, **kw):
            comandos.append(comando)
            return subprocess.CompletedProcess([], 0, "", "")
        t = {"content_path": "/qbit/Meu Jogo", "save_path": "/qbit"}
        with mock.patch.object(W, "remotos", remotos), mock.patch.object(W, "ssh", ssh), \
                mock.patch.object(W.subprocess, "Popen", FakePopen), mock.patch.object(W, "conferir_hash", lambda *a: None):
            n = W.copiar(W.PCS["bruno"], t, self.base, "D:/Meus Downloads")
        self.assertEqual(n, 1)
        self.assertIn('tar -xf - -C "D:/Meus Downloads"', comandos)

    def test_sha256_diferente_apaga_e_falha(self):
        scripts = []

        def ps(pc, script, timeout=300):
            scripts.append(script)
            return subprocess.CompletedProcess([], 0, "DEADBEEF\n" if "Get-FileHash" in script else "", "")
        with mock.patch.object(W, "ps", ps):
            with self.assertRaisesRegex(RuntimeError, "SHA-256 não confere"):
                W.conferir_hash(W.PCS["bruno"], self.base, "F:/torrents", [("Meu Jogo/a.bin", 10)])
        self.assertTrue(any(s.startswith("Remove-Item -LiteralPath 'F:/torrents/Meu Jogo/a.bin'") for s in scripts))

    def test_sha256_igual_passa(self):
        import hashlib
        h = hashlib.sha256(b"x" * 10).hexdigest().upper()
        with mock.patch.object(W, "ps", lambda pc, s, timeout=300: subprocess.CompletedProcess([], 0, h + "\r\n", "")):
            W.conferir_hash(W.PCS["bruno"], self.base, "F:/torrents", [("Meu Jogo/a.bin", 10)])


class TestFeriadosEFaixas(unittest.TestCase):
    def test_pascoa(self):
        for ano, dia in {2025: dt.date(2025, 4, 20), 2026: dt.date(2026, 4, 5), 2027: dt.date(2027, 3, 28),
                         2028: dt.date(2028, 4, 16)}.items():
            with self.subTest(ano=ano):
                self.assertEqual(W.pascoa(ano), dia)

    def test_feriados_moveis_e_fixos(self):
        for d in (dt.date(2026, 2, 17), dt.date(2026, 4, 3), dt.date(2026, 6, 4), dt.date(2026, 11, 20),
                  dt.date(2026, 12, 25)):
            with self.subTest(d=d):
                self.assertTrue(W.feriado(d))
        self.assertFalse(W.feriado(dt.date(2026, 12, 3)))

    def _agora(self, quando):
        class FakeDT(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return quando
        return mock.patch.object(W.dt, "datetime", FakeDT)

    def test_bloqueado_ponta_em_dia_util(self):
        with self._agora(dt.datetime(2026, 12, 3, 17, 30)):  # quinta
            self.assertIn("ponta", W.bloqueado(3600) or "")
            self.assertIsNone(W.bloqueado(600))

    def test_ponta_livre_em_feriado_e_fim_de_semana(self):
        for quando in (dt.datetime(2026, 12, 25, 18, 30), dt.datetime(2026, 12, 5, 18, 30)):
            with self.subTest(quando=quando), self._agora(quando):
                self.assertIsNone(W.bloqueado(600))

    def test_backup_todo_dia_e_virada_de_dia(self):
        with self._agora(dt.datetime(2026, 12, 5, 23, 0)):  # sábado: cópia de 4 h cruza o backup de domingo 02:30
            self.assertIn("backup", W.bloqueado(4 * 3600) or "")


class TestCron(unittest.TestCase):
    def test_worker_executavel_no_repositorio(self):
        """O cp -p do repo para /usr/local/bin já tirou o +x (02/12/2026) e o cron falhou em silêncio."""
        self.assertTrue(os.access(f"{RAIZ}/worker/torrent_destino.py", os.X_OK))


if __name__ == "__main__":
    unittest.main()
