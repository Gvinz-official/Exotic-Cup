"""Проверка ссылок на каналы из настроек админки."""
import re
from urllib.parse import urlparse

_CHANNEL = re.compile(r"^[A-Za-z0-9_]{5,32}$")
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}


def normalize_channel(value: str | None) -> str:
    """'@name', 'name', 't.me/name', 'https://t.me/name' → '@name'. Пусто → ''. Только публичные каналы."""
    v = (value or "").strip()
    if not v:
        return ""
    v = re.sub(r"^(https?://)?(www\.)?t(elegram)?\.me/", "", v).rstrip("/")
    v = v.lstrip("@")
    if not _CHANNEL.match(v):
        raise ValueError("Канал: публичный @username (5–32 латинских букв, цифр, _) или ссылка t.me/username")
    return "@" + v


def normalize_youtube(value: str | None) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    u = urlparse(v)
    if (u.scheme != "https" or u.hostname not in _YOUTUBE_HOSTS or len(v) > 200
            or "\\" in v or u.username is not None or u.password is not None):
        raise ValueError("YouTube: ссылка вида https://youtube.com/@канал")
    return v


def requirements_from(st: dict) -> dict:
    """Условия перед регистрацией для Mini App: пустая настройка — шаг не показывается."""
    channel = st.get("tg_channel") or None
    return {"telegram": channel, "telegram_url": f"https://t.me/{channel[1:]}" if channel else None,
            "youtube": st.get("youtube_url") or None,
            "youtube_sponsor": st.get("youtube_sponsor") or None}
