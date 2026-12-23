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
