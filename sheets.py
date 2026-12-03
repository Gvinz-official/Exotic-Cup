"""Копия заявок в Google Таблице с оформлением. Любая ошибка Google только пишется в лог."""
import json
import logging
import threading
import time

from roster import format_player

log = logging.getLogger("exotic.sheets")

HEADERS = ["№", "Дата", "Команда", "Капитан", "Контакт", "Опыт", "Лес", "Мид", "Золото", "Роум",
           "Запасной 1", "Запасной 2", "Telegram ID", "Username"]
WIDTHS = [44, 130, 170, 150, 150, 190, 190, 190, 190, 190, 190, 190, 120, 130]
STYLED_ROWS = 1000


def _rgb(hex_color: str) -> dict:
    h = hex_color.lstrip("#")
    return {k: int(h[i:i + 2], 16) / 255 for k, i in (("red", 0), ("green", 2), ("blue", 4))}


def explain_google_error(exc: BaseException) -> str:
    """Понятная админу причина ошибки Google (без секретов)."""
    name = type(exc).__name__
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if name == "SpreadsheetNotFound" or status == 404:
        return ("Таблица не найдена: проверьте SHEET_ID и что таблица открыта "
                "сервисному аккаунту (Поделиться → Редактор)")
    if status == 403:
        return ("Нет доступа: дайте сервисному аккаунту права «Редактор» в таблице "
                "и проверьте, что в Google Cloud включён Google Sheets API")
    if status == 429:
        return "Google временно ограничил запросы (лимит), попробуйте через минуту"
    if name in ("RefreshError", "TransportError") or "invalid_grant" in str(exc):
        return "Ключ Google не принят: возможно, его удалили — создайте новый и обновите GOOGLE_CREDS_JSON"
    if isinstance(exc, (ValueError, KeyError)):
        return "Ключ в GOOGLE_CREDS_JSON повреждён: вставьте JSON-файл ключа целиком, от { до }"
    return f"Google вернул ошибку ({name}), подробности в логах Render"


def _open_sheet(creds_file: str | None, creds_json: str | None, sheet_id: str):
    import gspread
    if creds_json:
        client = gspread.service_account_from_dict(json.loads(creds_json))
    else:
        client = gspread.service_account(filename=creds_file)
    return client.open_by_key(sheet_id).sheet1


def team_to_row(team: dict) -> list:
    players = team.get("players") or {}
    main = [format_player(p) for p in players.get("main", [])]
    subs = [format_player(p) for p in players.get("subs", [])]
    main += [""] * (5 - len(main))
    subs += [""] * (2 - len(subs))
    username = team.get("tg_username") or ""
    return [team["place"], team["created"], team["team_name"], team["captain"], team["contact"],
            *main[:5], *subs[:2], str(team["tg_id"]), f"@{username}" if username else ""]


class Sheets:
    def __init__(self, creds_file: str | None, creds_json: str | None, sheet_id: str | None,
                 connect=None, retry_after: float = 60):
        self._ws = None
        self._lock = threading.Lock()
        self._retry_after = retry_after
        self._next_try = 0.0
        self._connect = connect
        self.last_error = ""
        if connect is None and sheet_id and (creds_file or creds_json):
            self._connect = lambda: _open_sheet(creds_file, creds_json, sheet_id)
        if self._connect is None:
            log.warning("Google Таблица не настроена: копия заявок отключена")

    @property
    def enabled(self) -> bool:
        return self._ws is not None or self._connect is not None

    def _sheet(self):
        """Подключается при первом обращении; после сбоя пробует снова через retry_after с."""
        if self._ws is None and self._connect is not None and time.monotonic() >= self._next_try:
            try:
                self._ws = self._connect()
                self.last_error = ""
            except Exception as exc:
                self._next_try = time.monotonic() + self._retry_after
                self.last_error = explain_google_error(exc)
                log.exception("Не удалось подключиться к Google Таблице, повторю позже")
        return self._ws

    def append(self, team: dict) -> None:
        with self._lock:
            ws = self._sheet()
            if ws is None:
                return
            try:
                first = ws.acell("A1").value
                fresh = first != HEADERS[0]
                if fresh and not first:
                    ws.update(values=[HEADERS], range_name="A1", value_input_option="RAW")
                elif fresh:
                    # В таблице чужие данные: ничего не стираем, шапку вставляем сверху
                    ws.insert_row(HEADERS, index=1, value_input_option="RAW")
                ws.append_row(team_to_row(team), value_input_option="RAW", table_range="A1")
            except Exception as exc:
                self.last_error = explain_google_error(exc)
                log.exception("Google: не удалось добавить команду")
                return
            if fresh:
                self._style_safely()

    def resync(self, teams: list[dict]) -> bool:
        with self._lock:
            ws = self._sheet()
            if ws is None:
                return False
            try:
                ws.clear()
                ws.update(values=[HEADERS] + [team_to_row(t) for t in teams], range_name="A1",
                          value_input_option="RAW")
            except Exception as exc:
                self.last_error = explain_google_error(exc)
                log.exception("Google: не удалось пересобрать таблицу")
                return False
            self._style_safely()
            return True

    def _style_safely(self) -> None:
        try:
            ws = self._ws
            meta = ws.spreadsheet.fetch_sheet_metadata()
            bands = [b["bandedRangeId"] for sh in meta.get("sheets", [])
                     if sh["properties"]["sheetId"] == ws.id for b in sh.get("bandedRanges", [])]
            rows = min(STYLED_ROWS, int(getattr(ws, "row_count", STYLED_ROWS)))
            ws.spreadsheet.batch_update({"requests": style_requests(ws.id, bands, rows)})
        except Exception:
            log.exception("Google: не удалось оформить таблицу (данные записаны)")


def style_requests(sid: int, band_ids: list[int], rows: int) -> list[dict]:
    """Запросы оформления; все диапазоны внутри первых rows строк листа."""
    whole = {"sheetId": sid, "startRowIndex": 0, "endRowIndex": rows,
             "startColumnIndex": 0, "endColumnIndex": len(HEADERS)}
    header = {**whole, "endRowIndex": 1}
    body = {**whole, "startRowIndex": 1}
    border = {"style": "SOLID", "color": _rgb("#D9CFAE")}
    requests = [{"deleteBanding": {"bandedRangeId": b}} for b in band_ids]
    requests += [
        {"updateSheetProperties": {
            "properties": {"sheetId": sid, "title": "Команды",
                           "gridProperties": {"frozenRowCount": 1, "frozenColumnCount": 3}},
            "fields": "title,gridProperties.frozenRowCount,gridProperties.frozenColumnCount"}},
        {"repeatCell": {"range": header, "cell": {"userEnteredFormat": {
            "backgroundColor": _rgb("#0B1430"),
            "horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE",
            "textFormat": {"foregroundColor": _rgb("#F5C451"), "bold": True, "fontSize": 11}}},
            "fields": "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,textFormat)"}},
        {"repeatCell": {"range": body, "cell": {"userEnteredFormat": {
            "verticalAlignment": "MIDDLE", "wrapStrategy": "WRAP",
            "textFormat": {"fontSize": 10}}},
            "fields": "userEnteredFormat(verticalAlignment,wrapStrategy,textFormat)"}},
        {"repeatCell": {"range": {**body, "endColumnIndex": 1}, "cell": {"userEnteredFormat": {
            "horizontalAlignment": "CENTER", "textFormat": {"bold": True}}},
            "fields": "userEnteredFormat(horizontalAlignment,textFormat)"}},
        {"repeatCell": {"range": {**body, "startColumnIndex": 2, "endColumnIndex": 3},
                        "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                        "fields": "userEnteredFormat.textFormat.bold"}},
        {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                 "startIndex": 0, "endIndex": 1},
                                       "properties": {"pixelSize": 38}, "fields": "pixelSize"}},
        {"addBanding": {"bandedRange": {"range": whole, "rowProperties": {
            "headerColor": _rgb("#0B1430"),
            "firstBandColor": _rgb("#FFFFFF"), "secondBandColor": _rgb("#F7F3E6")}}}},
        {"updateBorders": {"range": {**whole, "endRowIndex": 1}, "bottom": {
            "style": "SOLID_THICK", "color": _rgb("#C9A13B")}}},
        {"updateBorders": {"range": body, "innerHorizontal": border, "innerVertical": border,
                           "left": border, "right": border, "bottom": border}},
    ]
    requests += [
        {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS",
                                                 "startIndex": i, "endIndex": i + 1},
                                       "properties": {"pixelSize": w}, "fields": "pixelSize"}}
        for i, w in enumerate(WIDTHS)
    ]
    return requests
