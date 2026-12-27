"""Пост с результатом матча для Telegram-канала турнира."""


def result_post(team_a: str, team_b: str, score_a: int, score_b: int, winner: str) -> str:
    return (
        "⚔️ EXOTIC CUP — РЕЗУЛЬТАТ МАТЧА\n"
        "🏆 Матч завершён!\n"
        f"🔥 {team_a} {score_a} : {score_b} {team_b}\n"
        f"Поздравляем {winner} с заслуженной победой! 👏\n"
        "Спасибо обеим командам за игру и достойное противостояние!\n"
        "Следим за дальнейшим развитием турнира. Впереди ещё больше жарких матчей! 🔥\n"
        "#EXOTIC #EXOTICCUP #MLBB #RESULT"
    )


def post_ref(chat: str, message_id: int) -> str:
    """Где лежит пост — чтобы удалить его, если результат отменят."""
    return f"{chat}:{message_id}"


def parse_post_ref(ref: str | None) -> tuple[str, int] | None:
    if not ref or ":" not in ref:
        return None
    chat, _, mid = ref.rpartition(":")
    return (chat, int(mid)) if chat and mid.isdigit() else None


def channel_summary(history: list[dict], members_now: int | None, today) -> dict:
    """Подписчики сейчас и прирост: за день — к вчерашней записи, за неделю — к самой ранней за 7 дней."""
    from datetime import timedelta
    past = [h for h in history if h["day"] < today]
    yesterday = next((h["members"] for h in reversed(past) if h["day"] == today - timedelta(days=1)), None)
    week_ago = next((h["members"] for h in past if h["day"] >= today - timedelta(days=7)), None)
    return {"members": members_now,
            "day": members_now - yesterday if members_now is not None and yesterday is not None else None,
            "week": members_now - week_ago if members_now is not None and week_ago is not None else None,
            "history": [{"day": h["day"].strftime("%d.%m"), "members": h["members"]} for h in history]}


DEFAULT_PRIZES = ("5 000 💎", "3 000 💎", "2 000 💎")


def podium_post(podium: dict, prizes: list[str], champion_nicks: list[str]) -> str:
    """Итоговый пост турнира: тройка призёров с призами и состав чемпиона."""
    if not podium.get("first"):
        raise ValueError("Чемпион ещё не определён")
    places = [("🥇", 1, podium.get("first")), ("🥈", 2, podium.get("second")), ("🥉", 3, podium.get("third"))]
    lines = ["🏆 EXOTIC CUP — ИТОГИ ТУРНИРА", "Турнир завершён! Вот наши призёры:", ""]
    for (medal, place, team), prize, default in zip(places, prizes, DEFAULT_PRIZES):
        if team:
            lines.append(f"{medal} {place} место — {team} · {(prize or '').strip() or default}")
    if champion_nicks:
        lines += ["", "Состав чемпиона: " + ", ".join(champion_nicks)]
    lines += ["", f"Поздравляем {podium['first']} с победой в EXOTIC CUP! 👑",
              "Спасибо всем командам за игру — до встречи на следующем турнире! 🔥",
              "#EXOTIC #EXOTICCUP #MLBB #RESULT"]
    return "\n".join(lines)
