"""Тексты бота для капитанов на русском и узбекском (латиница). Узбекский стоит показать носителю перед турниром."""

TEXTS: dict[str, dict[str, str]] = {
    # --- /start, /rules, подсказки ---
    "start": {
        "ru": ("🏆 Добро пожаловать на Exotic Cup!\n\n"
               "Турнир по Mobile Legends в формате 5 на 5. Чтобы участвовать, капитан заполняет одну заявку:\n"
               "• название команды и контакт капитана;\n"
               "• пять игроков по линиям: Опыт, Лес, Мид, Золото, Роум;\n"
               "• у каждого ник, игровой ID и сервер, как в профиле MLBB;\n"
               "• до двух запасных — по желанию.\n\n"
               "Количество мест ограничено. Нажмите кнопку ниже 👇"),
        "uz": ("🏆 Exotic Cup turniriga xush kelibsiz!\n\n"
               "Mobile Legends bo‘yicha 5 ga 5 formatdagi turnir. Qatnashish uchun sardor bitta ariza to‘ldiradi:\n"
               "• jamoa nomi va sardor bilan bog‘lanish;\n"
               "• liniyalar bo‘yicha besh o‘yinchi: Exp, O‘rmon, Mid, Gold, Roam;\n"
               "• har birining nik, o‘yin ID va serveri — MLBB profilidagidek;\n"
               "• ikkitagacha zaxira o‘yinchi — ixtiyoriy.\n\n"
               "O‘rinlar soni cheklangan. Quyidagi tugmani bosing 👇"),
    },
    "rules_default": {
        "ru": ("📜 Правила регистрации Exotic Cup\n\n"
               "1. Один капитан регистрирует одну команду.\n"
               "2. В составе пять основных игроков и до двух запасных.\n"
               "3. Ник, игровой ID и сервер должны совпадать с профилем MLBB.\n"
               "4. Названия команд не повторяются.\n"
               "5. Замену игрока можно запросить в приложении турнира, отменить заявку — через организаторов.\n"
               "6. После матча отправьте боту скриншот результата.\n\n"
               "Подробный регламент организаторы опубликуют перед стартом."),
        "uz": ("📜 Exotic Cup ro‘yxatdan o‘tish qoidalari\n\n"
               "1. Bitta sardor bitta jamoani ro‘yxatdan o‘tkazadi.\n"
               "2. Tarkibda besh asosiy va ikkitagacha zaxira o‘yinchi bo‘ladi.\n"
               "3. Nik, o‘yin ID va server MLBB profili bilan mos bo‘lishi kerak.\n"
               "4. Jamoa nomlari takrorlanmaydi.\n"
               "5. O‘yinchini almashtirishni turnir ilovasida so‘rash mumkin, arizani bekor qilish — tashkilotchilar orqali.\n"
               "6. O‘yindan keyin natija skrinshotini botga yuboring.\n\n"
               "Batafsil reglamentni tashkilotchilar start oldidan e’lon qiladi."),
    },
    "rules_file_caption": {
        "ru": "📜 Официальный регламент Exotic Cup (редакция от {date}). Перед матчами ознакомьтесь сами и перешлите игрокам команды.",
        "uz": "📜 Exotic Cup rasmiy reglamenti ({date} tahriri). O‘yinlardan oldin tanishib chiqing va jamoa o‘yinchilariga yuboring.",
    },
    "hint": {
        "ru": "Чтобы зарегистрировать команду, нажмите /start или кнопку «🏆 Регистрация» в меню.",
        "uz": "Jamoani ro‘yxatdan o‘tkazish uchun /start ni yoki menyudagi «🏆 Ro‘yxatdan o‘tish» tugmasini bosing.",
    },
    "start_button": {"ru": "🏆 Зарегистрировать команду", "uz": "🏆 Jamoani ro‘yxatdan o‘tkazish"},

    # --- чек-ин ---
    "checkin_button": {"ru": "✅ Мы на месте", "uz": "✅ Joydamiz"},
    "checkin_prompt": {
        "ru": ("📋 Чек-ин Exotic Cup\n\nКоманда «{team}», подтвердите, что вы на месте и готовы играть. "
               "Нажмите кнопку «{button}» ниже или отправьте /checkin."),
        "uz": ("📋 Exotic Cup chek-ini\n\n«{team}» jamoasi, joyda ekaningiz va o‘ynashga tayyorligingizni tasdiqlang. "
               "Quyidagi «{button}» tugmasini bosing yoki /checkin yuboring."),
    },
    "checkin_ok": {
        "ru": "✅ Команда «{team}» отмечена. Ждите время матча и код лобби — бот пришлёт их сюда.",
        "uz": "✅ «{team}» jamoasi belgilandi. O‘yin vaqti va lobbi kodini kuting — bot ularni shu yerga yuboradi.",
    },
    "checkin_closed": {
        "ru": "Чек-ин сейчас закрыт. Бот пришлёт сообщение, когда организаторы его откроют.",
        "uz": "Chek-in hozir yopiq. Tashkilotchilar ochganda bot xabar yuboradi.",
    },
    "checkin_no_team": {
        "ru": "Отмечаться может только капитан зарегистрированной команды.",
        "uz": "Faqat ro‘yxatdan o‘tgan jamoa sardori belgilanishi mumkin.",
    },
    "retry_later": {
        "ru": "Не получилось, попробуйте ещё раз через минуту.",
        "uz": "Bo‘lmadi, bir daqiqadan keyin qayta urinib ko‘ring.",
    },

    # --- скрины результатов ---
    "photo_no_team": {
        "ru": "Скрины результатов принимаются только от капитанов зарегистрированных команд.",
        "uz": "Natija skrinshotlari faqat ro‘yxatdan o‘tgan jamoalar sardorlaridan qabul qilinadi.",
    },
    "photo_no_admin": {
        "ru": "Организаторы пока не настроили приём скринов. Отправьте скрин им напрямую.",
        "uz": "Tashkilotchilar hali skrinshot qabul qilishni sozlamagan. Skrinshotni ularning o‘ziga yuboring.",
    },
    "photo_too_many": {
        "ru": "Слишком много скринов подряд. Подождите несколько минут.",
        "uz": "Ketma-ket juda ko‘p skrinshot. Bir necha daqiqa kuting.",
    },
    "photo_failed": {
        "ru": "Не получилось переслать скрин. Отправьте его организаторам напрямую.",
        "uz": "Skrinshotni yuborib bo‘lmadi. Uni tashkilotchilarning o‘ziga yuboring.",
    },
    "photo_ok": {
        "ru": "📷 Скрин отправлен организаторам. Результат появится в сетке после проверки.",
        "uz": "📷 Skrinshot tashkilotchilarga yuborildi. Natija tekshiruvdan so‘ng jadvalda paydo bo‘ladi.",
    },

    # --- лист ожидания ---
    "waitlist_joined": {
        "ru": ("🕒 Все места заняты, команда «{team}» в листе ожидания: номер {pos}.\n"
               "Если место освободится, организаторы переведут вас в турнир, и я сразу напишу."),
        "uz": ("🕒 Barcha o‘rinlar band, «{team}» jamoasi kutish ro‘yxatida: {pos}-raqam.\n"
               "O‘rin bo‘shasa, tashkilotchilar sizni turnirga o‘tkazadi va men darhol xabar beraman."),
    },
    "waitlist_promoted": {
        "ru": ("🎉 Освободилось место! Команда «{team}» теперь в турнире Exotic Cup (место {place}).\n"
               "Когда назначат время матча, я пришлю сообщение."),
        "uz": ("🎉 O‘rin bo‘shadi! «{team}» jamoasi endi Exotic Cup turnirida ({place}-o‘rin).\n"
               "O‘yin vaqti belgilanganda xabar yuboraman."),
    },
    "waitlist_removed": {
        "ru": "Команда «{team}» убрана из листа ожидания Exotic Cup. Подробности — у организаторов.",
        "uz": "«{team}» jamoasi Exotic Cup kutish ro‘yxatidan olib tashlandi. Batafsil — tashkilotchilardan.",
    },

    "registered": {
        "ru": ("✅ Команда «{team}» зарегистрирована на Exotic Cup!\nМесто: {place} из {total}.\n\n"
               "Когда организаторы назначат время вашего матча, я пришлю сообщение. "
               "За час до игры напомню, а перед матчем пришлю код лобби."),
        "uz": ("✅ «{team}» jamoasi Exotic Cup turniriga ro‘yxatdan o‘tdi!\nO‘rin: {place} / {total}.\n\n"
               "Tashkilotchilar o‘yiningiz vaqtini belgilaganda xabar yuboraman. "
               "O‘yindan bir soat oldin eslataman, o‘yin oldidan esa lobbi kodini yuboraman."),
    },

    # --- составы и замены ---
    "roster_updated": {
        "ru": "✏️ Организаторы обновили состав «{team}».\n{changes}",
        "uz": "✏️ Tashkilotchilar «{team}» tarkibini yangiladi.\n{changes}",
    },
    "request_done": {
        "ru": "✅ Запрос замены «{team}» выполнен. Актуальный состав — в приложении турнира.",
        "uz": "✅ «{team}» almashtirish so‘rovi bajarildi. Joriy tarkib — turnir ilovasida.",
    },
    "request_rejected": {
        "ru": "❌ Запрос замены «{team}» отклонён. Подробности уточните у организаторов.",
        "uz": "❌ «{team}» almashtirish so‘rovi rad etildi. Batafsil ma’lumotni tashkilotchilardan so‘rang.",
    },

    # --- заявки капитанов: результат и апелляции ---
    "result_accepted": {
        "ru": "✅ Результат матча #{no} подтверждён: {team} {score}. Сетка обновлена.",
        "uz": "✅ #{no}-o‘yin natijasi tasdiqlandi: {team} {score}. Jadval yangilandi.",
    },
    "result_rejected": {
        "ru": "❌ Организаторы не подтвердили результат, который вы отправили.{reply}",
        "uz": "❌ Tashkilotchilar siz yuborgan natijani tasdiqlamadi.{reply}",
    },
    "appeal_done": {
        "ru": "⚖️ Ваша апелляция рассмотрена.{reply}",
        "uz": "⚖️ Apellyatsiyangiz ko‘rib chiqildi.{reply}",
    },
    "appeal_rejected": {
        "ru": "⚖️ Апелляция отклонена.{reply}",
        "uz": "⚖️ Apellyatsiya rad etildi.{reply}",
    },
    "reply_line": {"ru": "\n\nОтвет организаторов: {text}", "uz": "\n\nTashkilotchilar javobi: {text}"},
    "complaint_hint": {
        "ru": "⚖️ Апелляцию подают в приложении турнира: откройте /start → «Подать апелляцию», опишите проблему и приложите скриншоты. Срок — 30 минут после матча.",
        "uz": "⚖️ Apellyatsiya turnir ilovasida beriladi: /start → «Apellyatsiya berish», muammoni yozing va skrinshotlarni biriktiring. Muddat — o‘yindan keyin 30 daqiqa.",
    },

    # --- сообщения организаторов ---
    "match_message": {"ru": "📣 Матч #{no}: {a} vs {b}\n\n{text}", "uz": "📣 O‘yin #{no}: {a} vs {b}\n\n{text}"},

    # --- уведомления о матчах ---
    "head": {"ru": "Матч #{no} ({title})", "uz": "O‘yin #{no} ({title})"},
    "n_time": {
        "ru": "⏰ Время матча назначено!\n\n🏆 Exotic Cup — {head}\n{vs}\n📅 {when} (по Ташкенту)\n\nЗа час до игры я пришлю напоминание.",
        "uz": "⏰ O‘yin vaqti belgilandi!\n\n🏆 Exotic Cup — {head}\n{vs}\n📅 {when} (Toshkent vaqti)\n\nO‘yindan bir soat oldin eslatma yuboraman.",
    },
    "n_reminder": {
        "ru": "⏰ До матча остался час! {head}\n{vs} — в {when}\n\nПроверьте MLBB, интернет и заряд. Код лобби пришлю перед игрой.",
        "uz": "⏰ O‘yingacha bir soat qoldi! {head}\n{vs} — {when} da\n\nMLBB, internet va zaryadni tekshiring. Lobbi kodini o‘yin oldidan yuboraman.",
    },
    "n_referee": {"ru": "\n👮 Судья: {name}", "uz": "\n👮 Hakam: {name}"},
    "n_lobby": {
        "ru": "🔑 Лобби открыто! {head}\n{vs}\n\n🎮 Код лобби: {code}{referee}\n\nЗаходите вовремя и проверьте, что ваш игровой ID совпадает с заявкой.",
        "uz": "🔑 Lobbi ochildi! {head}\n{vs}\n\n🎮 Lobbi kodi: {code}{referee}\n\nO‘z vaqtida kiring va o‘yin ID’ingiz arizadagi bilan mos ekanini tekshiring.",
    },
    "n_technical": {
        "ru": "🏳️ {head} — техническое поражение\n{vs}\n\nТехническая победа: {winner}.\nРезультат отражён в сетке турнира.",
        "uz": "🏳️ {head} — texnik mag‘lubiyat\n{vs}\n\nTexnik g‘alaba: {winner}.\nNatija turnir jadvalida aks etdi.",
    },
    "n_final": {
        "ru": "🏆 Финал Exotic Cup завершён!\n{vs}\n\n{winner} — чемпион турнира! Поздравляем!",
        "uz": "🏆 Exotic Cup finali yakunlandi!\n{vs}\n\n{winner} — turnir chempioni! Tabriklaymiz!",
    },
    "n_third": {
        "ru": "🥉 Матч за 3-е место завершён!\n{vs}\n\n{winner} — бронзовый призёр Exotic Cup! Поздравляем!",
        "uz": "🥉 3-o‘rin uchun o‘yin yakunlandi!\n{vs}\n\n{winner} — Exotic Cup bronza sovrindori! Tabriklaymiz!",
    },
    "n_result": {
        "ru": "🏁 {head} — итог\n{vs}\n\nДальше проходит: {winner}.\nРезультат отражён в сетке турнира.",
        "uz": "🏁 {head} — natija\n{vs}\n\nKeyingi bosqichga chiqdi: {winner}.\nNatija turnir jadvalida aks etdi.",
    },
    "n_opponent": {
        "ru": "⚔️ Соперник определился! {head}\n{vs}\n\nВремя матча назначат организаторы — бот пришлёт его сюда.",
        "uz": "⚔️ Raqib aniqlandi! {head}\n{vs}\n\nO‘yin vaqtini tashkilotchilar belgilaydi — bot uni shu yerga yuboradi.",
    },
    "n_cancel": {
        "ru": "↩️ {head}: результат отменён организаторами.\n{vs}\n\nИтог будет объявлен заново.",
        "uz": "↩️ {head}: natija tashkilotchilar tomonidan bekor qilindi.\n{vs}\n\nNatija qayta e’lon qilinadi.",
    },
}


def norm(lang: str | None) -> str:
    return lang if lang in ("ru", "uz") else "ru"


def t(lang: str | None, key: str, **kw) -> str:
    return TEXTS[key][norm(lang)].format(**kw)


def lang_of_user(user: dict, team_lang: str | None = None) -> str:
    """Язык ответа: выбранный капитаном в приложении, иначе язык Telegram (uz → узбекский)."""
    if team_lang in ("ru", "uz"):
        return team_lang
    return "uz" if str(user.get("language_code") or "").lower().startswith("uz") else "ru"
