import base64
import json

import pytest

import notify
from uploads import MAX_FILE, decode_file, decode_shots, report_caption

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 50
url = lambda mime, data: f"data:{mime};base64," + base64.b64encode(data).decode()


def test_decode_file_photo_and_document():
    f = decode_file({"name": "plan.png", "data": url("image/png", PNG)})
    assert f == {"data": PNG, "name": "plan.png", "photo": True}
    d = decode_file({"name": "../../Регламент v2.pdf", "data": url("application/pdf", b"%PDF-1.4 x")})
    assert d["photo"] is False and d["name"] == "Регламент_v2.pdf" and d["data"].startswith(b"%PDF")
    assert decode_file(None) is None


def test_decode_file_rejects_bad_and_big():
    with pytest.raises(ValueError):
        decode_file({"name": "a.png", "data": "data:image/png;base64,@@@"})
    with pytest.raises(ValueError):
        decode_file({"name": "a.bin", "data": url("application/octet-stream", b"\x00" * (MAX_FILE + 1))})
    with pytest.raises(ValueError):
        decode_file({"name": "", "data": url("text/plain", b"")})


def test_image_with_wrong_magic_goes_as_document():
    f = decode_file({"name": "fake.jpg", "data": url("image/jpeg", b"<html>")})
    assert f["photo"] is False


def test_decode_shots_only_real_images_up_to_three():
    shots = decode_shots([url("image/jpeg", JPG), url("image/png", PNG)])
    assert shots == [JPG, PNG]
    assert decode_shots([]) == []
    with pytest.raises(ValueError):
        decode_shots([url("image/jpeg", JPG)] * 4)
    with pytest.raises(ValueError):
        decode_shots([url("image/png", b"GIF89a")])


def test_report_captions():
    m = {"no": 3, "round": "Полуфинал", "opponent": "Beta"}
    r = report_caption("result", "Alpha", "cap", m, my=2, op=1)
    assert r.splitlines()[0] == "📝 Результат от капитана «Alpha» (@cap)" and "Alpha 2 : 1 Beta" in r and "Матч #3 · Полуфинал" in r
    a = report_caption("appeal", "Alpha", None, m, note="Соперник играл с чужого аккаунта")
    assert a.startswith("⚖️ Апелляция от «Alpha»") and "чужого аккаунта" in a and "@" not in a.splitlines()[0]


def test_send_file_uses_photo_or_document_and_reuses_file_id(monkeypatch):
    seen = []

    class Resp:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self.body).encode()

    def fake(req, timeout=0):
        seen.append((req.full_url, req.data, req.headers.get("Content-type", "")))
        if req.full_url.endswith("/sendPhoto"):
            return Resp({"ok": True, "result": {"message_id": 5, "photo": [{"file_id": "s"}, {"file_id": "BIG"}]}})
        return Resp({"ok": True, "result": {"message_id": 6, "document": {"file_id": "DOC"}}})

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake)
    assert notify.send_file("1:x", "@ch", {"data": PNG, "name": "a.png", "photo": True}, "Подпись") == {"message_id": 5, "file_id": "BIG"}
    assert b'name="photo"; filename="a.png"' in seen[-1][1] and "Подпись".encode() in seen[-1][1]
    assert notify.send_file("1:x", 7, {"data": b"%PDF", "name": "r.pdf", "photo": False}, "") == {"message_id": 6, "file_id": "DOC"}
    assert b'name="document"; filename="r.pdf"' in seen[-1][1]
    notify.send_file("1:x", 8, {"file_id": "DOC", "photo": False}, "x")
    assert seen[-1][0].endswith("/sendDocument") and json.loads(seen[-1][1])["document"] == "DOC"


def test_api_helpers_return_telegram_envelope(monkeypatch):
    """Регрессия: вторая функция _api подменяла основную, и getMe/getChatMember «ломались»."""
    class Resp:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self.body).encode()

    def fake(req, timeout=0):
        if req.full_url.endswith("/getMe"):
            return Resp({"ok": True, "result": {"id": 77}})
        if req.full_url.endswith("/getChatMember"):
            return Resp({"ok": True, "result": {"status": "administrator", "can_post_messages": True}})
        if req.full_url.endswith("/sendMessage"):
            return Resp({"ok": True, "result": {"message_id": 9}})
        return Resp({"ok": True, "result": True})

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake)
    import inspect
    assert len([n for n, _ in inspect.getmembers(notify) if n == "_api"]) == 1
    assert notify.bot_post_problem("1:x", "@ch") is None
    assert notify.post_message("1:x", "@ch", "hi") == 9
    assert notify.edit_text("1:x", -1, 5, "done") is True
