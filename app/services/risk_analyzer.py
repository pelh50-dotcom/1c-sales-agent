import re


class RiskAnalyzer:
    interception_patterns = [
        r"\bперехват",
        r"\bувод",
        r"\bзабираем клиент",
        r"получили ваши данные от другого",
        r"увидели.*у другого партнер",
        r"передали вашу карточку",
    ]
    claims_to_be_1c_patterns = [
        r"\bмы от 1с\b",
        r"официальная служба 1с",
        r"официальная поддержка 1с",
        r"\bмы фирма 1с\b",
        r"\bмы компания 1с\b",
    ]
    criticizes_patterns = [
        r"ваш франчайзи не справ",
        r"ваш партнер не справ",
        r"текущий партнер не справ",
        r"они не умеют",
        r"лучше переходите к нам",
    ]
    aggressive_patterns = [
        r"\bобязаны\b",
        r"только к нам",
        r"срочно переходите",
        r"лучше переходите к нам",
        r"иначе.*проблем",
        r"без нас.*не получится",
    ]
    free_support_patterns = [
        r"бесплатная поддержка",
        r"все сделаем бесплатно",
        r"всё сделаем бесплатно",
    ]
    source_disclosure_patterns = [
        r"от другого франчайзи",
        r"у другого партнера",
        r"у другого партнёра",
        r"нам передали",
        r"передали вашу карточку",
    ]
    personal_data_patterns = [
        r"регистрационный номер",
        r"пароль от 1с",
        r"пароль от личного кабинета",
        r"код из смс",
        r"паспорт",
    ]

    def analyze(self, body: str, message_type: str = "first_touch", require_opt_out: bool = True) -> list[str]:
        normalized = body.casefold().replace("ё", "е")
        flags: list[str] = []

        if self._matches_any(normalized, self.interception_patterns):
            flags.append("looks_like_client_interception")
        if self._matches_any(normalized, self.claims_to_be_1c_patterns):
            flags.append("claims_to_be_1c")
        if self._matches_any(normalized, self.criticizes_patterns):
            flags.append("criticizes_current_partner")
        if self._matches_any(normalized, self.aggressive_patterns):
            flags.append("aggressive_sales")
        if self._matches_any(normalized, self.free_support_patterns):
            flags.append("promises_free_support")
        if require_opt_out and message_type == "first_touch" and not self.has_opt_out(body):
            flags.append("no_opt_out")
        if body.count("?") > 2:
            flags.append("too_many_questions")
        if not self.has_clear_next_step(body):
            flags.append("no_clear_next_step")
        if body.count("!") > 2 or re.search(r"[А-ЯA-Z]{12,}", body):
            flags.append("spam_like")
        if "здравствуйте" not in normalized and "добрый" not in normalized and message_type == "first_touch":
            flags.append("no_personalization")
        if self._matches_any(normalized, self.source_disclosure_patterns):
            flags.append("source_disclosure_risk")
        if self._matches_any(normalized, self.personal_data_patterns):
            flags.append("personal_data_risk")

        return list(dict.fromkeys(flags))

    def rewrite_safe(self, body: str, message_type: str = "first_touch", require_opt_out: bool = True) -> str:
        safe = body
        replacements = {
            "мы от 1С": "мы занимаемся сопровождением 1С",
            "мы от 1с": "мы занимаемся сопровождением 1С",
            "мы перехватили вашу заявку": "пишу как сервисный контакт по вопросам 1С",
            "мы теперь ваш партнёр": "можем быть удобным контактом по вопросам 1С",
            "мы теперь ваш партнер": "можем быть удобным контактом по вопросам 1С",
            "лучше переходите к нам": "можем подсказать возможные варианты сопровождения",
            "обращайтесь только к нам": "можете писать напрямую мне, если удобно",
            "мы всё сделаем бесплатно": "подскажем дальнейшие шаги",
            "мы все сделаем бесплатно": "подскажем дальнейшие шаги",
        }
        for unsafe, replacement in replacements.items():
            safe = safe.replace(unsafe, replacement)

        safe = re.sub(
            r"(?i)\bмы от 1с\b,?",
            "мы занимаемся сопровождением 1С",
            safe,
        )
        safe = re.sub(
            r"(?i)мы увидели,? что вы зарегистрировались у другого партн[её]ра\.?",
            "Помогаем пользователям 1С спокойно пройти старт.",
            safe,
        )
        safe = re.sub(
            r"(?i)нам передали вашу карточку\.?",
            "Пишу как сервисный контакт по вопросам 1С.",
            safe,
        )
        safe = re.sub(
            r"(?i)ваш (франчайзи|партн[её]р) не справ[^\.\n]*\.?",
            "Можем разобрать конкретный вопрос по 1С.",
            safe,
        )
        safe = re.sub(
            r"(?i)текущий партн[её]р не справ[^\.\n]*\.?",
            "Можем разобрать конкретный вопрос по 1С.",
            safe,
        )
        safe = re.sub(
            r"(?i)срочно переходите[^\.\n]*\.?",
            "Если будет удобно, можем подсказать варианты сопровождения.",
            safe,
        )
        safe = re.sub(
            r"(?i)лучше переходите к нам[^\.\n]*\.?",
            "Если будет удобно, можем подсказать варианты сопровождения.",
            safe,
        )
        safe = re.sub(
            r"(?i)только к нам",
            "к удобному прямому контакту",
            safe,
        )
        safe = re.sub(
            r"(?i)бесплатная поддержка",
            "консультация по дальнейшим шагам",
            safe,
        )

        if require_opt_out and message_type == "first_touch" and not self.has_opt_out(safe):
            safe = safe.rstrip() + " Если вопрос неактуален, напишите - больше не буду отвлекать."
        return safe

    @staticmethod
    def has_opt_out(body: str) -> bool:
        normalized = body.casefold().replace("ё", "е")
        return any(
            marker in normalized
            for marker in [
                "неактуально",
                "не актуально",
                "больше не буду отвлекать",
                "не буду отвлекать",
                "не писать",
                "не нужно",
                "отказ",
            ]
        )

    @staticmethod
    def has_clear_next_step(body: str) -> bool:
        normalized = body.casefold().replace("ё", "е")
        return any(
            marker in normalized
            for marker in [
                "подскажите",
                "уточните",
                "напишите",
                "можете писать",
                "сориентирую",
                "звонок",
                "расчет",
                "рассчитать",
                "следующий шаг",
            ]
        )

    @staticmethod
    def _matches_any(text: str, patterns: list[str]) -> bool:
        return any(re.search(pattern, text) for pattern in patterns)
