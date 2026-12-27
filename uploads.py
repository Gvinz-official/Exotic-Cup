"""Вложения: файлы от админов (в канал и капитанам) и скриншоты от капитанов (результат, апелляция)."""
import base64
import binascii
import re

MAX_FILE = 8 * 1024 * 1024      # файл от админа; Telegram через бота принимает до 50 МБ, нам столько не нужно
MAX_SHOT = 3 * 1024 * 1024      # один скриншот капитана (приложение сжимает их до ~300 КБ)
MAX_SHOTS = 3
PHOTO_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF")  # PNG, JPEG, WEBP (RIFF....WEBP)


def _b64(data_url: str) -> tuple[str, bytes]:
    head, sep, raw = (data_url or "").partition(",")
    if not sep or not head.startswith("data:") or not head.endswith(";base64"):
        raise ValueError("Файл повреждён")
    try:
        return head[5:-7].lower(), base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Файл повреждён") from None


def _is_photo(data: bytes) -> bool:
    return data.startswith(PHOTO_MAGIC[:2]) or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")


def safe_name(name: str) -> str:
    base = re.split(r"[\\/]", str(name or ""))[-1]
    base = re.sub(r"[^\w.\-]+", "_", base).strip("._")[:80]
    return base or "file"


def decode_file(obj) -> dict | None:
    """{"name", "data": dataURL} от панели → {"data", "name", "photo"}; photo — если это настоящая картинка."""
    if not obj:
        return None
    mime, data = _b64(obj.get("data", ""))
    if not data:
        raise ValueError("Файл пустой")
    if len(data) > MAX_FILE:
        raise ValueError("Файл больше 8 МБ")
    return {"data": data, "name": safe_name(obj.get("name")), "photo": mime.startswith("image/") and _is_photo(data)
            and not mime.endswith("gif")}


def decode_shots(items: list) -> list[bytes]:
    if len(items or []) > MAX_SHOTS:
        raise ValueError(f"Не больше {MAX_SHOTS} скриншотов")
    out = []
    for item in items or []:
        _, data = _b64(item)
        if not _is_photo(data):
            raise ValueError("Скриншот должен быть картинкой")
        if len(data) > MAX_SHOT:
            raise ValueError("Скриншот больше 3 МБ")
        out.append(data)
    return out


def report_caption(kind: str, team: str, username: str | None, match: dict | None,
                   my: int | None = None, op: int | None = None, note: str = "") -> str:
    who = f"«{team}»" + (f" (@{username})" if username else "")
    where = f"Матч #{match['no']} · {match['round']}" if match else "Матч не указан"
    if kind == "result":
        comment = f"\nКомментарий: {note}" if note else ""
        return (f"📝 Результат от капитана {who}\n{where}: {team} {my} : {op} {match['opponent'] if match else '—'}"
                f"{comment}\nПодтвердите в панели: Сетка → «Заявки капитанов».")
    vs = f" против «{match['opponent']}»" if match and match.get("opponent") else ""
    return f"⚖️ Апелляция от {who}\n{where}{vs}\n\n{note}\n\nРешение — в панели: Сетка → «Заявки капитанов»."
