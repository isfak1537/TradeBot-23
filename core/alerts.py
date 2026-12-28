import json
import os
import urllib.request

from core.config import path

TOKEN_KEYS = {"TG_TOKEN", "TOKEN", "BOT_TOKEN", "TELEGRAM_TOKEN"}
CHAT_KEYS = {"TG_CHAT", "TG_CHAT_ID", "CHAT_ID", "CHAT"}


def _creds():
    token, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_CHAT")
    for f in (path(".tg"), path("..", ".tg")):
        if (token and chat) or not os.path.exists(f):
            continue
        with open(f) as fh:
            for line in fh:
                line = line.strip().removeprefix("export ").strip()
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if k.strip() in TOKEN_KEYS and not token:
                    token = v
                if k.strip() in CHAT_KEYS and not chat:
                    chat = v
    return token, chat


def send(text):
    print(text)
    token, chat = _creds()
    if not (token and chat):
        print("(Telegram not configured: message printed only)")
        return False
    data = json.dumps({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20)
        return True
    except Exception as e:
        print(f"(Telegram send failed: {type(e).__name__})")
        return False
