"""Один раз после деплоя: оформляет бота Exotic Cup.

Ставит имя, описания, команды, кнопку меню «🏆 Регистрация» и вебхук для ответов на /start.
Запуск:  WEBAPP_URL=https://ваш-сервис.onrender.com BOT_TOKEN=... python setup_bot.py
"""
import json
import os
import urllib.error
import urllib.request

from dotenv import load_dotenv

import bot

load_dotenv()
TOKEN = os.environ["BOT_TOKEN"]
URL = os.environ["WEBAPP_URL"].rstrip("/")


def call(method: str, **params) -> None:
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}",
                                 json.dumps(params).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ok = json.load(resp).get("ok")
        print(f"{'✅' if ok else '⚠️'} {method}")
    except urllib.error.HTTPError as exc:
        print(f"❌ {method}: {exc.read().decode(errors='replace')}")


if not URL.startswith("https://"):
    raise SystemExit("WEBAPP_URL должен начинаться с https://")

call("setMyName", name=bot.NAME)
call("setMyShortDescription", short_description=bot.SHORT_DESCRIPTION)
call("setMyDescription", description=bot.DESCRIPTION)
call("setMyCommands", commands=bot.BOT_COMMANDS)
call("setChatMenuButton", menu_button={"type": "web_app", "text": "🏆 Регистрация",
                                       "web_app": {"url": URL}})
call("setWebhook", url=f"{URL}/tg/webhook", secret_token=bot.webhook_secret(TOKEN),
     allowed_updates=["message", "callback_query"], drop_pending_updates=True)
print("Готово. Аватарку загрузите вручную: @BotFather → /setuserpic → bot-avatar.png")
