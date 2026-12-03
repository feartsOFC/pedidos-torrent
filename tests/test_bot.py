"""Testes das regras do bot (bot/bot.py) sem o discord.py: as funções puras são extraídas do código-fonte.

    python3 -m unittest discover -s tests -t .
"""
import ast
import os
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def funcoes(arquivo, nomes, ns):
    arvore = ast.parse(open(arquivo, encoding="utf-8").read())
    corpo = [n for n in arvore.body if isinstance(n, ast.FunctionDef) and n.name in nomes]
    assert {n.name for n in corpo} == set(nomes), f"funções sumiram de {arquivo}: {set(nomes) - {n.name for n in corpo}}"
    exec(compile(ast.Module(body=corpo, type_ignores=[]), arquivo, "exec"), ns)
    return ns


class TestDonosDiscord(unittest.TestCase):
    def carregar(self, valor):
        ns = {"os": os}
        with mock.patch.dict(os.environ, {"DONOS_DISCORD": valor}):
            funcoes(f"{RAIZ}/bot/bot.py", ["ler_donos_discord", "pode_escolher"], ns)
            ns["DONOS_DISCORD"] = ns["ler_donos_discord"]()
        return ns

    def test_vazio_libera_todos(self):
        ns = self.carregar("")
        self.assertEqual(ns["DONOS_DISCORD"], {})
        self.assertTrue(ns["pode_escolher"](1, "bruno"))

    def test_cada_um_no_seu_pc(self):
        ns = self.carregar("bruno:111111111111111111, Lucas : 222222222222222222 ,lixo,sem-id:abc")
        self.assertEqual(ns["DONOS_DISCORD"], {111111111111111111: "bruno", 222222222222222222: "lucas"})
        pode = ns["pode_escolher"]
        self.assertTrue(pode(111111111111111111, "bruno"))
        self.assertFalse(pode(111111111111111111, "lucas"))
        self.assertTrue(pode(222222222222222222, "lucas"))
        self.assertFalse(pode(333, "bruno"))       # desconhecido não escolhe PC de ninguém
        self.assertTrue(pode(333, "jellyfin"))     # mas pode mandar para o Jellyfin

    def test_dono_do_bot_escolhe_tudo(self):
        ns = self.carregar("*:999999999999999999")
        pode = ns["pode_escolher"]
        for escolha in ("bruno", "lucas", "jellyfin"):
            self.assertTrue(pode(999999999999999999, escolha))
        self.assertFalse(pode(111, "bruno"))       # os outros: só o Jellyfin
        self.assertTrue(pode(111, "jellyfin"))


class TestFonte(unittest.TestCase):
    def test_interacao_confere_dono(self):
        """A regra só vale se o on_interaction chama pode_escolher antes de gravar a escolha."""
        fonte = open(f"{RAIZ}/bot/bot.py", encoding="utf-8").read()
        self.assertIn("pode_escolher(", fonte.split("async def on_interaction", 1)[-1])


if __name__ == "__main__":
    unittest.main()
