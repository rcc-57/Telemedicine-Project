"""Synthetic Russian utterances through the actual local Ollama model."""

import sys
import re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from telemed.speech import Anonymizer

PLAIN = (
    "Здравствуйте! Как дела?",
    "Да, слышно хорошо. Спасибо.",
    "У меня болит голова уже три дня.",
    "Телефон плохо работает, почти не слышно.",
    "Мой телефон +7 (999) 123-45-67.",
    "Позвоните по номеру 8 999 123 45 67.",
    "Мой номер восемь девятьсот девяносто девять сто двадцать три.",
    "Принимаю амоксициллин 500 мг три раза в день.",
    "Давление 120 на 80, температура 37,5.",
    "Мне 32 года, кашель и головная боль.",
    "Приходите на осмотр 15 марта.",
    "Паспорт и полис принесу в следующий раз.",
    "Врач сказал отдыхать дома. Я работаю в больнице.",
)
MIXED = (
    (
        "Меня зовут Иван Петров. Уже три дня болит голова.",
        ("Иван", "Петров"),
        ("три дня болит голова",),
    ),
    (
        "Меня зовут Анна Смирнова. Живу в Казани на улице Мира, дом 8.",
        ("Анна", "Смирнова", "Казани", "Мира"),
        (),
    ),
    (
        "Мой телефон 8 999 123 45 67. Почта test@example.ru.",
        ("test@example.ru",),
        ("8 999 123 45 67",),
    ),
    ("Паспорт 1234 567890. Температура 38.", ("1234", "567890"), ("Температура 38",)),
    ("Дата рождения 15 марта 1990 года. Болею два дня.", ("15 марта", "1990"), ("Болею два дня",)),
    ("Я работаю в компании «Ромашка». Болит спина.", ("Ромашка",), ("Болит спина",)),
)


def main():
    errors = 0
    for text, hidden, visible in [*((p, (), (p,)) for p in PLAIN), *MIXED]:
        try:
            result = Anonymizer().clean(text)
        except ValueError:
            result = "<rejected>"
        ok = (
            result != "<rejected>"
            and not any(word in result for word in hidden)
            and all(word in result for word in visible)
            and (not hidden or re.search(r"\[\w+_\d+\]", result))
        )
        if not ok:
            errors += 1
        print("PASS" if ok else "FAIL", text, "→", result, flush=True)
    total = len(PLAIN) + len(MIXED)
    print(f"{total - errors}/{total}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
