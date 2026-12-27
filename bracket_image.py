"""Картинка сетки: PNG рисует браузер админа, сервер только проверяет её и отправляет в канал."""
import base64
import binascii

MAX_PNG = 1_000_000  # байт; Telegram принимает до 10 МБ, но сетке столько не нужно
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def decode_png(data: str) -> bytes:
    raw = (data or "").strip()
    if raw.startswith("data:"):
        head, _, raw = raw.partition(",")
        if head != "data:image/png;base64":
            raise ValueError("Нужна картинка PNG")
    try:
        png = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Картинка повреждена") from None
    if not png.startswith(PNG_MAGIC):
        raise ValueError("Нужна картинка PNG")
    if len(png) > MAX_PNG:
        raise ValueError("Картинка больше 1 МБ")
    return png
