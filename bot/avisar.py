"""Manda um aviso no canal, respondendo à mensagem original do torrent. Usado pelo worker:
  docker exec pedidos-torrent python avisar.py <hash> "<texto>" [--perguntar-tipo]
Só REST do Discord (não abre outra sessão de gateway)."""
import json, os, sys, urllib.request

TOKEN, CANAL = os.environ["DISCORD_TOKEN"], int(os.environ["CANAL_ID"])
args = [a for a in sys.argv[1:] if not a.startswith("--")]
hash_, texto = args[0], args[1]
try:
    e = json.load(open("/app/data/estado.json")).get(hash_, {})
except Exception:
    e = {}
corpo = {"content": texto[:1990], "allowed_mentions": {"parse": []}}
if e.get("mensagem"):
    corpo["message_reference"] = {"message_id": str(e["mensagem"]), "fail_if_not_exists": False}
if "--perguntar-tipo" in sys.argv:
    corpo["components"] = [{"type": 1, "components": [
        {"type": 2, "style": 2, "label": "Filme", "custom_id": f"tipo:{hash_}:filme"},
        {"type": 2, "style": 2, "label": "Série", "custom_id": f"tipo:{hash_}:serie"}]}]
req = urllib.request.Request(f"https://discord.com/api/v10/channels/{e.get('canal', CANAL)}/messages",
                             data=json.dumps(corpo).encode(),
                             headers={"Authorization": f"Bot {TOKEN}", "Content-Type": "application/json",
                                      "User-Agent": "DiscordBot (pedidos-torrent, 1.0)"})
urllib.request.urlopen(req, timeout=20).read()
print("ok")
