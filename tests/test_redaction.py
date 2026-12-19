import unittest

from telemed.speech import Anonymizer, LABELS, SCHEMA, TYPES


def model(*entities):
    return Anonymizer(
        lambda text: {"entities": [{"type": kind, "text": value} for kind, value in entities]}
    )


class EntityValidationTests(unittest.TestCase):
    def test_acronyms_and_overbroad_email(self):
        text = "В МГУ. Пройти МРТ и ЭКГ. Почта test@example.ru."
        result = model(
            ("ORGANIZATION", "МГУ"),
            ("ORGANIZATION", "МРТ"),
            ("ORGANIZATION", "ЭКГ"),
            ("EMAIL", "Почта test@example.ru"),
        ).clean(text)
        self.assertEqual(result, "В [ОРГАНИЗАЦИЯ_1]. Пройти МРТ и ЭКГ. Почта [ПОЧТА_1].")

    def test_phone_removed_in_schema_and_rules(self):
        self.assertNotIn("PHONE", TYPES)
        self.assertNotIn("PHONE", str(SCHEMA))
        self.assertNotIn("ТЕЛЕФОН", LABELS.values())
        for phone in (
            "+7 (999) 123-45-67",
            "89991234567",
            "8 999 123 45 67",
            "9999 123456",
            "восемь девятьсот",
        ):
            text = "Мой телефон " + phone
            self.assertEqual(model(("DOCUMENT", phone)).clean(text), text)

    def test_stale_phone_label_does_not_hide_other_words_or_disable_masks(self):
        result = model(("PHONE", "амоксициллин 500 мг"), ("PERSON", "Иван Петров")).clean(
            "Иван Петров принимает амоксициллин 500 мг."
        )
        self.assertEqual(result, "[ИМЯ_1] принимает амоксициллин 500 мг.")

    def test_plain_words_incorrectly_tagged_by_model(self):
        for kind in TYPES:
            for word in (
                "Здравствуйте",
                "голова",
                "спасибо",
                "врач",
                "кашель",
                "давление",
                "я",
                "полис",
                "три дня",
                "пять",
                "500 мг",
                "32",
                "Как дела",
            ):
                with self.subTest(kind=kind, word=word):
                    self.assertEqual(model((kind, word)).clean(word), word)

    def test_medical_and_appointment_details(self):
        text = "Принимаю Амоксициллин 500 мг. Давление 120 на 80. Мне 32 года. Осмотр 15 марта."
        result = model(
            ("PERSON", "Амоксициллин"),
            ("DOCUMENT", "500"),
            ("BIRTHDATE", "15 марта"),
            ("ADDRESS", "32"),
            ("DOCUMENT", "120 на 80"),
        ).clean(text)
        self.assertEqual(result, text)

    def test_matching_name_does_not_destroy_another_word(self):
        self.assertEqual(
            model(("PERSON", "Иван")).clean("Иван чинит диван. Иван сидит на Диване."),
            "[ИМЯ_1] чинит диван. [ИМЯ_1] сидит на Диване.",
        )
        self.assertEqual(
            model(("PERSON", "Анна")).clean("Анна, ванна или душ?"), "[ИМЯ_1], ванна или душ?"
        )
        self.assertEqual(
            model(("PERSON", "Любовь")).clean("Меня зовут Любовь, любовь к спорту осталась."),
            "Меня зовут [ИМЯ_1], любовь к спорту осталась.",
        )

    def test_keep_true_entities_and_only_identifying_numbers(self):
        text = (
            "Меня зовут Анна Ивановна. Живу в Москве, улица Мира, дом 32. Мне 32 года. "
            "Работаю в ООО «Ромашка». Дата рождения 01.02.1991. Полис 1234567890123456."
        )
        result = model(
            ("PERSON", "Анна Ивановна"),
            ("ADDRESS", "Москве"),
            ("ADDRESS", "улица Мира"),
            ("ADDRESS", "32"),
            ("ORGANIZATION", "ООО «Ромашка»"),
            ("BIRTHDATE", "01.02.1991"),
        ).clean(text)
        self.assertEqual(
            result,
            "Меня зовут [ИМЯ_1]. Живу в [АДРЕС_1], [АДРЕС_2], дом [АДРЕС_3]. Мне 32 года. "
            "Работаю в [ОРГАНИЗАЦИЯ_1]. Дата рождения [ДАТА_РОЖДЕНИЯ_1]. Полис [ДОКУМЕНТ_1].",
        )

    def test_invalid_response_still_rejected(self):
        with self.assertRaises(ValueError):
            model(("UNKNOWN", "врач")).clean("врач")
