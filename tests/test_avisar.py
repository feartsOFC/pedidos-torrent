"""Testes do bot/avisar.py (o aviso que o worker manda no canal pelo bot) sem rede e sem Discord:
o script roda de verdade, com o urlopen trocado por uma função que só guarda o pedido.

    python3 -m unittest discover -s tests -t .

IDs e token são fictícios.
"""
import builtins
import json
import os
import runpy
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = f"{RAIZ}/bot/avisar.py"
CANAL_PADRAO = "100000000000000001"
HASH = "a" * 40


class TestAvisar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="avisar-teste-")
        self.estado = os.path.join(self.tmp, "estado.json")

    def rodar(self, *args, estado=None, estado_bruto=None):
        """Roda o avisar.py e devolve (url, corpo JSON, cabeçalhos) do pedido que iria ao Discord."""
        if estado is not None:
            with open(self.estado, "w") as f:
                json.dump(estado, f)
        elif estado_bruto is not None:
            with open(self.estado, "w") as f:
                f.write(estado_bruto)
        abrir = builtins.open

        def open_falso(caminho, *a, **k):   # o script lê /app/data/estado.json (caminho do container)
            return abrir(self.estado if caminho == "/app/data/estado.json" else caminho, *a, **k)

        pedidos = []

        def urlopen_falso(req, timeout=None):
            pedidos.append(req)
            return mock.Mock(read=lambda: b"{}")

        env = {"DISCORD_TOKEN": "token-falso", "CANAL_ID": CANAL_PADRAO}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", ["avisar.py", *args]), \
                mock.patch("builtins.open", open_falso), mock.patch("urllib.request.urlopen", urlopen_falso), \
                mock.patch("builtins.print"):
            runpy.run_path(SCRIPT, run_name="__main__")
        self.assertEqual(len(pedidos), 1, "tem que mandar exatamente um pedido")
        req = pedidos[0]
        return req.full_url, json.loads(req.data), {k.lower(): v for k, v in req.header_items()}

    def test_responde_a_mensagem_original_no_canal_dela(self):
        url, corpo, _ = self.rodar(HASH, "✅ Download concluído",
                                   estado={HASH: {"canal": 200000000000000002, "mensagem": 300000000000000003}})
        self.assertEqual(url, "https://discord.com/api/v10/channels/200000000000000002/messages")
        self.assertEqual(corpo["content"], "✅ Download concluído")
        self.assertEqual(corpo["message_reference"], {"message_id": "300000000000000003", "fail_if_not_exists": False})

    def test_torrent_sem_estado_vai_ao_canal_padrao_sem_resposta(self):
        url, corpo, _ = self.rodar(HASH, "oi", estado={"outro": {"mensagem": 1}})
        self.assertTrue(url.endswith(f"/channels/{CANAL_PADRAO}/messages"))
        self.assertNotIn("message_reference", corpo)

    def test_estado_ausente_ou_corrompido_nao_quebra(self):
        url, corpo, _ = self.rodar(HASH, "oi")                     # arquivo não existe
        self.assertTrue(url.endswith(f"/channels/{CANAL_PADRAO}/messages"))
        url, corpo, _ = self.rodar(HASH, "oi", estado_bruto="{quebrado")
        self.assertTrue(url.endswith(f"/channels/{CANAL_PADRAO}/messages"))
        self.assertNotIn("message_reference", corpo)

    def test_nao_marca_ninguem(self):
        # um nome de torrent com @everyone não pode notificar o servidor inteiro
        _, corpo, _ = self.rodar(HASH, "✅ @everyone.Filme.2026.1080p")
        self.assertEqual(corpo["allowed_mentions"], {"parse": []})

    def test_texto_longo_cabe_no_limite_do_discord(self):
        _, corpo, _ = self.rodar(HASH, "x" * 5000)
        self.assertEqual(len(corpo["content"]), 1990)             # o Discord recusa mais de 2000

    def test_perguntar_tipo_tem_botoes_que_o_bot_entende(self):
        _, corpo, _ = self.rodar(HASH, "🎬 filme ou série?", "--perguntar-tipo")
        botoes = corpo["components"][0]["components"]
        self.assertEqual([b["label"] for b in botoes], ["Filme", "Série"])
        self.assertEqual([b["custom_id"] for b in botoes], [f"tipo:{HASH}:filme", f"tipo:{HASH}:serie"])
        # o bot (on_interaction) aceita "tipo:" e separa com split(":", 2) em ação, hash e escolha
        for b in botoes:
            acao, h, escolha = b["custom_id"].split(":", 2)
            self.assertEqual((acao, h), ("tipo", HASH))
            self.assertIn(escolha, ("filme", "serie"))
            self.assertLessEqual(len(b["custom_id"]), 100)        # limite do Discord para custom_id

    def test_sem_perguntar_tipo_nao_tem_botoes(self):
        _, corpo, _ = self.rodar(HASH, "oi")
        self.assertNotIn("components", corpo)

    def test_flag_nao_vira_texto(self):
        # a ordem não importa: "--perguntar-tipo" antes do hash não pode virar o hash nem o texto
        url, corpo, _ = self.rodar("--perguntar-tipo", HASH, "oi")
        self.assertEqual(corpo["content"], "oi")
        self.assertIn("components", corpo)

    def test_cabecalhos_do_bot(self):
        _, _, cab = self.rodar(HASH, "oi")
        self.assertEqual(cab["authorization"], "Bot token-falso")
        self.assertEqual(cab["content-type"], "application/json")
        self.assertTrue(cab["user-agent"].startswith("DiscordBot "))   # o Discord exige esse formato


class TestBotUsaOMesmoFormato(unittest.TestCase):
    def test_bot_aceita_o_prefixo_dos_botoes(self):
        fonte = open(f"{RAIZ}/bot/bot.py", encoding="utf-8").read()
        self.assertIn('cid.startswith(("dono:", "tipo:"))', fonte)
        self.assertIn('cid.split(":", 2)', fonte)


if __name__ == "__main__":
    unittest.main()
