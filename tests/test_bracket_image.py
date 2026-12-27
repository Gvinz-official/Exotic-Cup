import base64
import json

import pytest

import notify
from bracket_image import decode_png

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


def test_decode_png_accepts_data_url_and_plain_base64():
    assert decode_png("data:image/png;base64," + base64.b64encode(PNG).decode()) == PNG
    assert decode_png(base64.b64encode(PNG).decode()) == PNG


@pytest.mark.parametrize("bad", ["", "not base64!!", base64.b64encode(b"GIF89a....").decode()])
def test_decode_png_rejects_non_png(bad):
    with pytest.raises(ValueError):
        decode_png(bad)


def test_decode_png_rejects_too_big():
    with pytest.raises(ValueError):
        decode_png(base64.b64encode(PNG + b"\x00" * 2_000_000).decode())


def test_upload_photo_sends_multipart_and_returns_message_id(monkeypatch):
    seen = {}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"ok": True, "result": {"message_id": 55}}).encode()

    def fake_urlopen(req, timeout=0):
        seen["url"], seen["body"] = req.full_url, req.data
        return Resp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    assert notify.upload_photo("1:x", "@res", PNG, "Сетка") == 55
    assert seen["url"].endswith("/sendPhoto")
    assert b'name="photo"; filename="bracket.png"' in seen["body"] and PNG in seen["body"]
    assert b'name="chat_id"\r\n\r\n@res' in seen["body"]
